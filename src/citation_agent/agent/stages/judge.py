"""Stage 3 判定：接引用点返回证据。

接口：(source, target, point, document) → EvidenceItem
修掉缺陷 3：身份核验单次调用，不再连续调两次。
"""

from __future__ import annotations

import re
from typing import Any, Callable

from ...fulltext.anchor import _looks_like_table
from ...fulltext.context import build_context
from ...ingestion.budget import BudgetExceeded
from ...judgment.classifier import POSITIVE_CATEGORIES, classify, demote_cited_work_description
from ...judgment.identity import (
    ExternalAuthor,
    IdentityResult,
    verify_identity,
)
from ...judgment.identity import _norm as _norm_name
from ...judgment.review import apply_review
from ...schemas import CitationPoint, CitationSource, EvidenceItem, PaperRecord, new_evidence_id
from ...utils.text import (
    ends_sentence,
    extend_quote_to_sentence,
    snap_to_sentence,
    trim_to_verbatim,
    verify_quote,
)
from ..prompts import PROMPT_VERSION

_RELATION_RANK = {
    "individual_positive": 3,
    "team_work": 2,
    "team_member": 1,
    "coauthor_only": 1,
    "unverified": 0,
}

# 同一类接口失败只记一次决策，避免几十个作者各记一条把 decisions 刷满
_LIMIT_NOTED: set[str] = set()


def _note_once(record_fn: Any, key: str, **kwargs: Any) -> None:
    if record_fn is None or key in _LIMIT_NOTED:
        return
    _LIMIT_NOTED.add(key)
    record_fn(**kwargs)


def _note_benchmark_demotion(
    judgment: Any, source: Any, point: Any, record_fn: Any
) -> None:
    """把"目标只当基准"的改判写进决策流水，报告里能看出改判触发点。"""
    if record_fn is None or "只作为基准" not in str(getattr(judgment, "reason", "")):
        return
    record_fn(
        trigger="目标论文只作为基准出现",
        observation=f"{source.source_id}：{(point.sentence or '')[:70]}",
        action="不把第三方系统的成绩记成对目标论文的正面评价，改判 data_reuse",
        before="result_positive",
        after="data_reuse",
        phase="judge",
    )


def _target_hint(target: Any) -> str:
    """目标论文身份：判定必须知道"这句话在说哪篇"。"""
    title = str(getattr(target, "title", "") or "").strip()
    if not title:
        return ""
    authors = getattr(target, "authors", None) or []
    names = [str(a).strip() for a in authors[:3] if str(a).strip()]
    year = getattr(target, "year", None) or ""
    venue = str(getattr(target, "venue", "") or "").strip()
    parts = [f"《{title}》"]
    if names:
        parts.append("作者 " + "、".join(n for n in names if n))
    if year:
        parts.append(str(year))
    if venue:
        parts.append(venue)
    return "，".join(parts)


def _target_terms(target: Any) -> list[str]:
    """短引里可能出现的目标论文指称：完整标题，以及标题里的专名片段。"""
    title = str(getattr(target, "title", "") or "").strip()
    if not title:
        return []
    terms = [title]
    for chunk in re.split(r"[：:—–\-–,;()\[\]]", title):
        chunk = chunk.strip()
        if len(chunk) >= 4 and chunk.lower() != title.lower():
            terms.append(chunk)
    return terms[:4]


# 同一批施引文献里作者名重复率很高（尤其通讯作者与常见姓名）。
# 名字级缓存（含"查不到"的空结果）避免同一姓名被 S2 + OpenAlex 反复重查，
# 一次 404 后面还要接 429 退避，没缓存时会把整轮预算耗在身份核验上。
_ONLINE_CACHE: dict[str, list[ExternalAuthor]] = {}


def reset_online_cache() -> None:
    """每轮运行开始时清空，避免跨运行复用旧档案。"""
    _ONLINE_CACHE.clear()


def _online_externals(
    name: str,
    s2: Any,
    openalex: Any,
    record_fn: Any = None,
) -> list[ExternalAuthor]:
    """在线作者档案：S2 优先（ORCID 覆盖更高），缺 ORCID/机构时再问 OpenAlex。

    BudgetExceeded 必须向上抛，不能被当作“查询失败”吞掉。
    429/配额耗尽属于技术限制：降级为未核验，并把原因写进决策记录。
    """
    cache_key = " ".join(name.lower().split())
    if cache_key in _ONLINE_CACHE:
        return list(_ONLINE_CACHE[cache_key])
    externals: list[ExternalAuthor] = []
    if s2 is not None:
        try:
            record = s2.lookup_author(name)
            externals.append(
                ExternalAuthor(
                    source="s2",
                    display_name=record.get("display_name", name),
                    affiliation=record.get("affiliation", ""),
                    orcid=record.get("orcid", ""),
                    paper_count=int(record.get("paper_count", 0)),
                    h_index=int(record.get("h_index", 0) or 0),
                    citation_count=int(record.get("citation_count", 0) or 0),
                )
            )
        except BudgetExceeded:
            raise
        except Exception as exc:
            _note_once(
                record_fn,
                f"s2:{getattr(exc, 'status', type(exc).__name__)}",
                trigger="S2 作者档案查询失败",
                observation=f"首次失败样例 {name}: {exc}",
                action="转为未核验，继续判定引用语境",
                before="等待 S2 锚点",
                after="未核验（技术限制）",
                phase="identity",
            )
    if openalex is not None and not any(ext.orcid or ext.affiliation for ext in externals):
        try:
            record = openalex.lookup_author(name)
            externals.append(
                ExternalAuthor(
                    source="openalex",
                    display_name=record.get("display_name", name),
                    affiliation=record.get("affiliation", ""),
                    orcid=record.get("orcid", ""),
                    paper_count=int(record.get("paper_count", 0)),
                    h_index=int(record.get("h_index", 0) or 0),
                    citation_count=int(record.get("citation_count", 0) or 0),
                )
            )
        except BudgetExceeded:
            raise
        except Exception as exc:
            status = getattr(exc, "status", None)
            _note_once(
                record_fn,
                f"openalex:{status or type(exc).__name__}",
                trigger="OpenAlex 作者接口不可用",
                observation=(
                    f"HTTP {status}（当日配额耗尽），样例 {name}: {str(exc)[:120]}"
                    if status == 429
                    else f"样例 {name}: {str(exc)[:120]}"
                ),
                action="本次不采用 OpenAlex 锚点，身份降级为未核验，报告按技术限制说明",
                before="OpenAlex 兜底",
                after="未核验",
                phase="identity",
            )
    _ONLINE_CACHE[cache_key] = list(externals)
    return externals


def _verify_identity_cached(
    source: CitationSource,
    *,
    offline: bool,
    openalex: Any,
    s2: Any = None,
    target_scholar: str = "",
    target_names: list[str] | None = None,
    target_authors: list[str] | None = None,
    target_affiliation: str = "",
    external_lookup: Callable[[str], list[ExternalAuthor]] | None = None,
    registry: dict[str, list[dict[str, str]]] | None = None,
    registry_by_orcid: dict[str, list[dict[str, str]]] | None = None,
    orcid_title_lookup: Callable[[str], tuple[str, list[dict[str, Any]]]] | None = None,
    title_vocabulary: set[str] | None = None,
    record_fn: Any = None,
    first_page_text: str = "",
    affiliation_overrides: dict[str, dict[str, str]] | None = None,
) -> IdentityResult:
    """身份核验：第一作者 + 末位作者都查，取锚点最强的一条。

    末位作者通常是 PI/院士，只看 authors[0] 会直接漏掉。
    """
    if not source.authors:
        return verify_identity("", [], target_scholar=target_scholar, target_names=target_names)

    # 目标学者本身就是这篇引用文献的作者：这是她/他自己团队的成果，不是第三方评价。
    # 判定落在"文献级"而非"作者级"，否则同一篇里每个普通作者都会被标成共同署名。
    target_keys = {_norm_name(n) for n in [target_scholar, *(target_names or [])] if n}
    shared = next((a for a in source.authors if _norm_name(a) in target_keys), "")
    if shared:
        return IdentityResult(
            name=shared,
            relation="coauthor_only",
            sources=[f"coauthor:{shared}"],
            evidence_quote=f"{shared} 是该引用文献的作者之一，本文属其本人团队工作，记为参与",
            confidence="high",
            anchor="coauthor",
        )

    # 逐个作者查头衔（本地名单匹配，不走网络）：一篇文章里知名学者可能既不是
    # 第一作者也不是末位作者，只看两端会漏；但中间作者的结论只能是“仅参与”。
    candidates: list[str] = []
    for name in source.authors[:30]:
        if name and name not in candidates:
            candidates.append(name)

    # 作者名单若来自引用文献自身的书目元数据，"谁写了这篇论文"已经确定，
    # 再按姓名去 S2/OpenAlex 搜人只会引入同名混淆（S2 无 key 时返回 "Cao Rui-sheng"
    # 这类缩写实体），因此不再做姓名检索，直接用作者表锚点 + 静态头衔名单。
    metadata_anchor = bool(getattr(source, "authors_from", ""))
    # 在线查人只查"值得查"的：名单里能对上静态头衔的名字（确认头衔/机构），
    # 加上第一/末位作者（补 h-index 等计量）。一篇文章最多 4 次，
    # 否则 30 个作者 × 每篇 2 个接口，预算瞬间见底且大量同名噪声。
    online_targets: list[str] = []
    if not offline:
        if metadata_anchor:
            registry_hits = [n for n in candidates if _norm_name(n) in (registry or {})]
            leads = [candidates[0], candidates[-1]] if candidates else []
            online_targets = list(dict.fromkeys([*registry_hits, *leads]))[:4]
        else:
            online_targets = candidates
    confidence_rank = {"high": 3, "medium": 2, "low": 1, "none": 0}

    best: IdentityResult | None = None
    best_key = (-1, -1, -1)
    # 书目署名里带 ORCID 的作者：这是“这篇论文作者是这个人”的硬记录，
    # 比按姓名去 S2/OpenAlex 搜人可靠，直接作为外部锚点喂进核验。
    authorship_orcids: dict[str, dict[str, str]] = {}
    for detail in getattr(source, "author_details", None) or []:
        orcid = str((detail or {}).get("orcid") or "").strip()
        label = str((detail or {}).get("name") or "").strip()
        if orcid and label and _norm_name(label) not in authorship_orcids:
            authorship_orcids[_norm_name(label)] = {
                "orcid": orcid,
                "affiliation": str((detail or {}).get("institution") or ""),
            }
    for name in candidates:
        externals = list(external_lookup(name)) if external_lookup else []
        if not externals and name in online_targets:
            externals = _online_externals(name, s2, openalex, record_fn=record_fn)
        record_orcid = authorship_orcids.get(_norm_name(name))
        if record_orcid and not any(ext.orcid == record_orcid["orcid"] for ext in externals):
            externals = [
                *externals,
                ExternalAuthor(
                    source="oa_authorship",
                    display_name=name,
                    affiliation=record_orcid["affiliation"],
                    orcid=record_orcid["orcid"],
                ),
            ]
        result = verify_identity(
            name=name,
            citer_authors=source.authors,
            target_scholar=target_scholar,
            target_names=target_names,
            target_authors=target_authors,
            target_affiliation=target_affiliation,
            externals=externals,
            registry=registry,
            authors_from_metadata=metadata_anchor,
            authors_source_label=f"bib:{source.doi or source.title}" if metadata_anchor else "",
            citer_page_text=first_page_text,
            affiliation_overrides=affiliation_overrides,
            registry_by_orcid=registry_by_orcid,
            orcid_title_lookup=orcid_title_lookup,
            title_vocabulary=title_vocabulary,
        )
        # 先看有没有头衔命中，再看关系强弱：有头衔的中间作者也比无名的第一作者有用
        key = (
            1 if result.titles else 0,
            _RELATION_RANK.get(result.relation, 0),
            confidence_rank.get(result.confidence, 0),
        )
        if key > best_key:
            best, best_key = result, key
    return best or verify_identity("", [], target_scholar=target_scholar)


def _quote_touches_trigger(quote: str, point: Any, target: Any) -> bool:
    """短引是否落在这条引用语境的触发句内，或至少带目标论文的可识别标记。

    触发句来自定位阶段（`point.sentence`）；模型复盘时可能扩窗抄到相邻句，
    因此两个方向都看：短引有多少词落在触发句里，以及触发句有多少词被短引覆盖。
    取较大者 >= 0.5 即视为同一语境。这里按"空白分词 + 小写"比较，
    不能用 `normalize_title`（它会把空格全去掉，词级比较失效）。
    """
    import re

    def tokens(text: str) -> list[str]:
        return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(w) > 2]

    sentence = " ".join((getattr(point, "sentence", "") or "").lower().split())
    body = " ".join((quote or "").lower().split())
    if not sentence or not body:
        return True
    if body in sentence or sentence in body:
        return True
    quote_words = tokens(body)
    sentence_words = tokens(sentence)
    if quote_words and sentence_words:
        sentence_set = set(sentence_words)
        quote_set = set(quote_words)
        quote_hit = sum(1 for w in quote_words if w in sentence_set) / len(quote_words)
        sentence_hit = sum(1 for w in sentence_words if w in quote_set) / len(sentence_words)
        if max(quote_hit, sentence_hit) >= 0.5:
            return True
    # 标题常带 "AbcNet:" 这样的系统名前缀，正文引用时未必重复，
    # 因此按实词覆盖率判断，而不是要求标题前缀整体出现
    title_words = [
        w
        for w in tokens(getattr(target, "title", "") or "")
        if len(w) > 3 and w not in {"with", "from", "using", "over", "into", "model"}
    ]
    if title_words:
        quote_set = set(tokens(body))
        covered = sum(1 for w in title_words if w in quote_set) / len(title_words)
        if covered >= 0.6:
            return True
    year = str(getattr(target, "year", "") or "")
    authors = getattr(target, "authors", []) or []
    surname = (authors[0] or "").split()[-1].lower() if authors else ""
    return bool(surname and year and surname in body and year in body)


def _target_markers(point: Any, document: Any) -> list[str]:
    """这条引用点上指向目标的 callout 原文（如 `(Cao et al., 2021)`、`[69]`）。"""
    for sentence in getattr(document, "sentences", []) or []:
        if getattr(sentence, "sentence_id", None) != getattr(point, "sentence_id", None):
            continue
        return [
            str(ref.marker)
            for ref in getattr(sentence, "refs", []) or []
            if getattr(ref, "target_ref_id", "") == getattr(point, "target_ref_id", "")
        ]
    return []


def _table_numbers(text: str) -> int:
    """句子里"不像年份的数值"个数。表格行会带一串 48.9 / 29.7 / 45.9 这样的分数。"""
    import re

    numbers = re.findall(r"(?<![\w.])[-+]?\d+(?:\.\d+)?(?![\w.])", text or "")
    return sum(1 for n in numbers if not re.fullmatch(r"(?:19|20)\d{2}", n))


def _quote_names_target(quote: str, point: Any, target: Any, document: Any) -> bool:
    """短引里有没有能指回目标论文的线索：引用标记、标题实词、或"作者+年份"。"""
    import re

    def flat(text: str) -> str:
        return re.sub(r"[^a-z0-9]+", "", (text or "").lower())

    body = flat(quote)
    if not body:
        return False
    for marker in _target_markers(point, document):
        if flat(marker) and flat(marker) in body:
            return True
    title_words = [
        w
        for w in re.findall(r"[a-z0-9]+", (getattr(target, "title", "") or "").lower())
        if len(w) > 3 and w not in {"with", "from", "using", "over", "into", "model"}
    ]
    if title_words and sum(1 for w in title_words if w in body) / len(title_words) >= 0.6:
        return True
    authors = getattr(target, "authors", []) or []
    surname = (authors[0] or "").split()[-1].lower() if authors else ""
    year = str(getattr(target, "year", "") or "")
    return bool(surname and year and surname in body and year in body)


def stage_judge_point(
    source: CitationSource,
    target: PaperRecord,
    point: CitationPoint,
    document: Any,
    document_text: str,
    *,
    evidence_index: int,
    llm: Any,
    policy: Any,
    config: Any,
    offline: bool = False,
    openalex: Any = None,
    s2: Any = None,
    target_scholar: str = "",
    target_names: list[str] | None = None,
    target_authors: list[str] | None = None,
    target_affiliation: str = "",
    external_lookup: Callable[[str], list[ExternalAuthor]] | None = None,
    registry: dict[str, list[dict[str, str]]] | None = None,
    registry_by_orcid: dict[str, list[dict[str, str]]] | None = None,
    orcid_title_lookup: Callable[[str], tuple[str, list[dict[str, Any]]]] | None = None,
    title_vocabulary: set[str] | None = None,
    identity_result: Any = None,
    record_fn: Any = None,
    affiliation_overrides: dict[str, dict[str, str]] | None = None,
) -> EvidenceItem:
    """对单个引用语境做三维判定，带 unclear 扩窗回退与四类证据复核。

    identity_result：由调用方按 source 缓存的身份核验结果，避免每条证据两次 HTTP。
    """
    vote_samples = int(config.get("judgment.vote_samples", 1)) if config else 1
    positive_vote_samples = (
        int(config.get("judgment.positive_vote_samples", vote_samples) or vote_samples)
        if config
        else vote_samples
    )
    require_quote_complete = bool(config.get("judgment.require_quote_complete", True)) if config else True
    level: int | str = config.get("judgment.default_window", 1) if config else 1
    hint = _target_hint(target)
    terms = _target_terms(target)
    bundle = build_context(document, point, level)
    bundle.target_hint = hint
    judgment = classify(
        bundle,
        llm,
        verify_text=document_text,
        vote_samples=vote_samples,
        positive_vote_samples=positive_vote_samples,
        target_terms=terms,
    )
    _note_benchmark_demotion(judgment, source, point, record_fn)

    while judgment.category == "unclear":
        next_level = policy.next_window(level) if policy else None
        if next_level is None:
            break
        if record_fn:
            record_fn(
                trigger="判定为 unclear",
                observation=f"{source.source_id} 在窗口 {level} 下证据不足（{judgment.reason}）",
                action=f"扩展上下文窗口到 {next_level}",
                before="unclear",
                after="重新判定",
                phase="judge",
            )
        level = next_level
        bundle = build_context(document, point, level)
        bundle.target_hint = hint
        judgment = classify(
            bundle,
            llm,
            verify_text=document_text,
            vote_samples=vote_samples,
            positive_vote_samples=positive_vote_samples,
            target_terms=terms,
        )
        _note_benchmark_demotion(judgment, source, point, record_fn)

    judgment = apply_review(
        judgment,
        bundle,
        llm,
        source_id=source.source_id,
        record_fn=record_fn,
    )

    # 触发句之外的短引（P1-1）：模型偶尔会从上下文里抄一句跟目标论文无关的句子，
    # 这类短引虽然能在原文里逐字回查，却不属于这条引用语境。要求短引与触发句有
    # 字符重叠，或至少带目标论文的标题/作者-年份标记，否则判 unclear 并留痕。
    if judgment.quote and not _quote_touches_trigger(judgment.quote, point, target):
        judgment.category = "unclear"
        judgment.reason = f"{judgment.reason}（短引与触发句无重叠，判为上下文噪声）"
        if record_fn is not None:
            record_fn(
                trigger="短引与触发句无关",
                observation=f"{source.source_id} 的短引不落在触发句内：{judgment.quote[:60]}",
                action="判为 unclear，不计入任何支持单元",
                before="按原类别计入",
                after="unclear（保留在证据表备查）",
                phase="judge",
            )

    # 短引回查兜底：整句抄下来但回查不过（多见于参考文献条目整行），
    # 就裁到能回查的最长前缀——仍是原文连续片段，不改成模糊匹配。
    if not judgment.quote_verified:
        trimmed = trim_to_verbatim(judgment.quote, document_text)
        if trimmed:
            judgment.quote = trimmed
            judgment.quote_verified = True
            judgment.reason = f"{judgment.reason}（短引裁到可回查前缀）"

    # 短引句界对齐：模型只摘"支撑它的半句"时，证据表里就是从句中开始、
    # 在引用标记处断掉的片段（主语被切掉）。落在触发句里就还原成整句，
    # 仍是逐字原文，只是不再缺头少尾。
    quote_complete_flag = bool(judgment.extra.get("quote_complete", True))
    if judgment.quote and not ends_sentence(judgment.quote):
        snapped = snap_to_sentence(judgment.quote, point.sentence)
        if snapped:
            judgment.quote = snapped
            judgment.reason = f"{judgment.reason}（短引按句界补全）"
            quote_complete_flag = True
        elif document_text:
            # 触发句本身可能被页边界/表格切断（E090）：在全文里向后补到句末
            extended = extend_quote_to_sentence(judgment.quote, document_text, max_extra=200)
            if extended:
                judgment.quote = extended
                judgment.quote_verified = verify_quote(extended, document_text) or judgment.quote_verified
                judgment.reason = f"{judgment.reason}（短引按全文句末补全）"
                quote_complete_flag = True

    # 正向短引必须点名目标：同一句里常并排引两三篇（"… (Cao et al., 2021), we employ
    # RAT-SQL (Wang et al., 2020) …"），模型只摘后半句时，证据表里就出现一条
    # "讲 RAT-SQL 的 LGESQL 正面证据"——位置对、引文不对，回查时读者没法确认
    # 这句话到底在夸谁。这类短引扩回触发整句（触发句里带着指向目标的 callout），
    # 整句本身就是逐字原文，不引入任何新内容。
    # 但触发句本身是表格行时不能扩：PDF 的表格会和正文粘在一段里
    # （"GAZP + BERT (Zhong et al., 2020) 48.9 29.7 45.9  (Cao et al., 2021), we employ
    # RAT-SQL …"），扩出来的是"表格数值 + 半句话"，反而更容易被读成对目标的评价。
    if judgment.quote and judgment.category in POSITIVE_CATEGORIES:
        if _looks_like_table(point.sentence or "") or _table_numbers(point.sentence or "") >= 3:
            before = judgment.category
            judgment.labels = {"object": "none", "function": "background", "stance": "unclear"}
            judgment.category = "unclear"
            judgment.reason = f"{judgment.reason}；触发句混入表格数值，正向类别 {before} 降级为 unclear"
            if record_fn is not None:
                record_fn(
                    trigger="触发句混入表格数值",
                    observation=f"{source.source_id}：{(point.sentence or '')[:70]}",
                    action="不把表格行当引用语境，正向判定降级为 unclear",
                    before=before,
                    after="unclear（保留在证据表备查）",
                    phase="judge",
                )
        elif not _quote_names_target(judgment.quote, point, target, document):
            sentence = (point.sentence or "").strip()
            if sentence and sentence != judgment.quote and verify_quote(sentence, document_text):
                before_quote = judgment.quote
                judgment.quote = sentence
                judgment.quote_verified = True
                judgment.reason = f"{judgment.reason}（短引未点名目标，扩回触发整句）"
                if record_fn is not None:
                    record_fn(
                        trigger="正向短引未点名目标",
                        observation=f"{source.source_id}：{before_quote[:70]}",
                        action="短引扩回触发整句（含指向目标论文的引用标记），整句逐字回查通过",
                        before="只摘支撑半句",
                        after="引用语境的完整原句",
                        phase="judge",
                    )

    quote_complete = bool(
        quote_complete_flag
        and judgment.quote
        and ends_sentence(judgment.quote)
        and "..." not in judgment.quote
        and "…" not in judgment.quote
    )
    if not quote_complete:
        judgment.reason = f"{judgment.reason}（短引未覆盖完整句）"
        if require_quote_complete and judgment.category in POSITIVE_CATEGORIES:
            before = judgment.category
            judgment.labels = {"object": "none", "function": "background", "stance": "unclear"}
            judgment.category = "unclear"
            judgment.reason = f"{judgment.reason}；短引不完整，正向类别 {before} 降级为 unclear"
            if record_fn is not None:
                record_fn(
                    trigger="短引不完整",
                    observation=f"{source.source_id} 的 {before} 证据短引未到句末或含省略号：{judgment.quote[:80]}",
                    action="正向证据降级为 unclear，避免拿半句支撑强势结论",
                    before=before,
                    after="unclear",
                    phase="judge",
                )

    # 主语规则：描述被引论文自身的句子不算"本文采用/扩展"。
    # 放在短引补全之后，规则看到的是完整原句；只改类别，短引与标签原样留档。
    if demote_cited_work_description(judgment) and record_fn is not None:
        record_fn(
            trigger="正向类别主语是被引论文",
            observation=f"{source.source_id}：{judgment.quote[:80]}",
            action="改判 background：该句在介绍被引论文自己的工作，不是本文的采用或扩展",
            before=str(judgment.extra.get("subject_rule_from", "method_*")),
            after="background（保留在证据表与复核表）",
            phase="judge",
        )

    # 身份核验：单次调用（缺陷 3 修复）
    if identity_result is None:
        identity_result = _verify_identity_cached(
            source,
            offline=offline,
            openalex=openalex,
            s2=s2,
            target_scholar=target_scholar,
            target_names=target_names,
            target_authors=target_authors,
            target_affiliation=target_affiliation,
            external_lookup=external_lookup,
            registry=registry,
            registry_by_orcid=registry_by_orcid,
            orcid_title_lookup=orcid_title_lookup,
            title_vocabulary=title_vocabulary,
            record_fn=record_fn,
            affiliation_overrides=affiliation_overrides,
        )

    review_status = str(judgment.extra.get("review_status", "not_run"))
    classify_cached = bool(judgment.extra.get("classify_cached", False))
    judge_cached = classify_cached
    if review_status in {"passed", "rejected"}:
        judge_cached = classify_cached and bool(judgment.extra.get("review_cached", False))
    low_confidence = bool(
        judgment.extra.get("low_confidence", False)
        or judgment.extra.get("review_quote_complete") is False
    )

    return EvidenceItem(
        evidence_id=new_evidence_id(evidence_index),
        source_id=source.source_id,
        target_paper_id=target.paper_id,
        read_version=source.read_version,
        location={
            "page": point.page,
            "paragraph": point.paragraph,
            "char_start": point.char_start,
            "char_end": point.char_end,
            "section_title": point.section_title,
            "is_approx": point.is_approx,
            "match_method": point.match_method,
        },
        quote=judgment.quote,
        # 语境高亮用：存判定时读到的 ±1 句窗口（没有就退回本次实际窗口），
        # 报告里把短引在原语境中高亮，读者不必自己回 PDF 找位置。
        context=(bundle.windows.get("±1") or bundle.text or "")[:1200],
        labels=judgment.labels,
        category=judgment.category,
        identity=identity_result.to_dict(),
        verification_source=";".join(identity_result.sources),
        link=source.url,
        status="judged",
        quote_verified=judgment.quote_verified,
        note=f"{judgment.source}: {judgment.reason}",
        judge_method=judgment.source,
        review_status=review_status,
        # 把 S2 的意图标签随证据带走：聚合阶段据此算“与第三方标签的一致性”，
        # 不用再回头请求网络。
        s2_intents=list(source.s2_intents),
        quote_complete=quote_complete,
        low_confidence=low_confidence,
        judge_cached=judge_cached,
        judge_model=str(getattr(llm, "model", "") or ""),
        prompt_version=PROMPT_VERSION,
        judge_extra=dict(judgment.extra),
    )
