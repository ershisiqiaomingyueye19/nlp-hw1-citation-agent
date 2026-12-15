"""Stage 3 判定：接引用点返回证据。

接口：(source, target, point, document) → EvidenceItem
修掉缺陷 3：身份核验单次调用，不再连续调两次。
"""

from __future__ import annotations

from typing import Any, Callable

from ...fulltext.context import build_context
from ...ingestion.budget import BudgetExceeded
from ...judgment.classifier import classify
from ...judgment.identity import (
    ExternalAuthor,
    IdentityResult,
    _norm as _norm_name,
    verify_identity,
)
from ...judgment.review import apply_review
from ...schemas import EvidenceItem, CitationPoint, CitationSource, PaperRecord, new_evidence_id
from ...utils.text import trim_to_verbatim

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
    confidence_rank = {"high": 3, "medium": 2, "low": 1, "none": 0}

    best: IdentityResult | None = None
    best_key = (-1, -1, -1)
    for name in candidates:
        externals = list(external_lookup(name)) if external_lookup else []
        if not externals and not offline and not metadata_anchor:
            externals = _online_externals(name, s2, openalex, record_fn=record_fn)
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
    identity_result: Any = None,
    record_fn: Any = None,
    affiliation_overrides: dict[str, dict[str, str]] | None = None,
) -> EvidenceItem:
    """对单个引用语境做三维判定，带 unclear 扩窗回退与四类证据复核。

    identity_result：由调用方按 source 缓存的身份核验结果，避免每条证据两次 HTTP。
    """
    vote_samples = int(config.get("judgment.vote_samples", 1)) if config else 1
    level: int | str = config.get("judgment.default_window", 1) if config else 1
    bundle = build_context(document, point, level)
    judgment = classify(bundle, llm, verify_text=document_text, vote_samples=vote_samples)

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
        judgment = classify(bundle, llm, verify_text=document_text, vote_samples=vote_samples)

    judgment = apply_review(
        judgment,
        bundle,
        llm,
        source_id=source.source_id,
        record_fn=record_fn,
    )

    # 短引回查兜底：整句抄下来但回查不过（多见于参考文献条目整行），
    # 就裁到能回查的最长前缀——仍是原文连续片段，不改成模糊匹配。
    if not judgment.quote_verified:
        trimmed = trim_to_verbatim(judgment.quote, document_text)
        if trimmed:
            judgment.quote = trimmed
            judgment.quote_verified = True
            judgment.reason = f"{judgment.reason}（短引裁到可回查前缀）"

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
            record_fn=record_fn,
            affiliation_overrides=affiliation_overrides,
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
        review_status=str(judgment.extra.get("review_status", "not_run")),
    )
