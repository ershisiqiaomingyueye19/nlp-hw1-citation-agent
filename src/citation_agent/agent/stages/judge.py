"""Stage 3 判定：接引用点返回证据。

接口：(source, target, point, document) → EvidenceItem
修掉缺陷 3：身份核验单次调用，不再连续调两次。
"""

from __future__ import annotations

import copy
import re
import threading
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
from ...judgment.prefetch import point_key as prefetch_point_key
from ...judgment.prefetch import request_batch as prefetch_request_batch
from ...judgment.prefilter import should_skip as prefilter_should_skip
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


def _mark_prefiltered(judgment: Any, reason: str) -> None:
    """预筛选命中的条目：强制记 unclear，并在 reason 里写明"没调模型"。

    不保留 heuristic 给出的三维标签——那只是关键词撞出来的，不是对这篇论文的判读，
    留着会被下游当成真实支持单元统计进去。
    """
    judgment.labels = {"object": "none", "function": "background", "stance": "unclear"}
    judgment.category = "unclear"
    judgment.source = "prefilter"
    judgment.reason = f"{reason}（本地预筛选，未调用模型）"
    judgment.extra = {**judgment.extra, "prefiltered": True}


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
# 2026-12-20：缓存单位从“按篇”改成“按人”。key 依次取 OpenAlex 作者 id、
# ORCID，最后才退化到归一化姓名；830 篇施引去重后作者数远小于篇数，
# 同一个人出现在多少篇里都只发一次请求。并发（judgment.max_workers）下按 key
# 加锁 double-check，否则多个线程会把同一个人各查一遍。
_ONLINE_CACHE: dict[str, list[ExternalAuthor]] = {}
_AUTHOR_ID_CACHE: dict[str, ExternalAuthor | None] = {}
_PERSON_BY_ORCID: dict[str, str] = {}
_PERSON_LOCKS: dict[str, threading.Lock] = {}
_LOCK_GUARD = threading.Lock()
_PERSON_STATS: dict[str, int] = {"hits": 0, "misses": 0}


def reset_online_cache() -> None:
    """每轮运行开始时清空，避免跨运行复用旧档案。"""
    _ONLINE_CACHE.clear()
    _AUTHOR_ID_CACHE.clear()
    _PERSON_BY_ORCID.clear()
    _PERSON_LOCKS.clear()
    _PERSON_STATS["hits"] = 0
    _PERSON_STATS["misses"] = 0


def person_cache_stats() -> dict[str, int]:
    """按人缓存的命中/未命中，写进 coverage 以便核对“一轮每人只查一次”。"""
    return {
        "identity_person_cache_hits": _PERSON_STATS["hits"],
        "identity_person_cache_misses": _PERSON_STATS["misses"],
        "identity_person_cache_size": len(_AUTHOR_ID_CACHE) + len(_ONLINE_CACHE),
    }


def _person_lock(key: str) -> threading.Lock:
    with _LOCK_GUARD:
        lock = _PERSON_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _PERSON_LOCKS[key] = lock
        return lock


def _same_affiliation(a: str, b: str) -> bool:
    """两个机构名是否指同一家：去掉标点与常见后缀后做包含比较。"""

    def norm(text: str) -> str:
        text = re.sub(r"[^a-z0-9 ]+", " ", str(text or "").lower())
        text = re.sub(r"\b(university|univ|of|the|college|institute|department|dept)\b", " ", text)
        return re.sub(r"\s+", " ", text).strip()

    left, right = norm(a), norm(b)
    if not left or not right:
        return True
    return left in right or right in left


def _copy_author(author: ExternalAuthor | None) -> ExternalAuthor | None:
    """按人缓存里的档案会被调用方改写（机构、机构冲突说明），
    所以每次取出都给副本，避免前一篇的改写串到后一篇。"""
    return None if author is None else copy.deepcopy(author)


def _cached_author_by_orcid(orcid: str) -> ExternalAuthor | None:
    """同一人先按 OpenAlex id 查过、后面某篇只带 ORCID 时直接复用。"""
    key = _PERSON_BY_ORCID.get(str(orcid or "").strip().lower())
    if not key or key not in _AUTHOR_ID_CACHE:
        return None
    _PERSON_STATS["hits"] += 1
    return _copy_author(_AUTHOR_ID_CACHE[key])


def _author_by_id(
    openalex: Any,
    author_id: str,
    name: str,
    record_fn: Any = None,
) -> ExternalAuthor | None:
    """按 OpenAlex 作者 id 取档案与计量（缓存单位是“人”，不是“篇”）。

    id 来自引用文献自己的署名记录，因此"是不是同一个人"不靠姓名猜：
    这条路既能把覆盖率做上去，也不会把同名者的 h-index 安到别人头上。
    """
    bare = str(author_id or "").rsplit("/", 1)[-1].strip()
    if not bare:
        return None
    key = f"oa:{bare}"
    if key in _AUTHOR_ID_CACHE:
        _PERSON_STATS["hits"] += 1
        return _copy_author(_AUTHOR_ID_CACHE[key])
    with _person_lock(key):
        if key in _AUTHOR_ID_CACHE:  # 并发下另一个线程刚查完
            _PERSON_STATS["hits"] += 1
            return _copy_author(_AUTHOR_ID_CACHE[key])
        _PERSON_STATS["misses"] += 1
        external = _fetch_author_by_id(openalex, bare, name, record_fn)
        _AUTHOR_ID_CACHE[key] = external
        orcid = str(getattr(external, "orcid", "") or "").strip().lower()
        if orcid:
            _PERSON_BY_ORCID[orcid] = key
        return _copy_author(external)


def _fetch_author_by_id(
    openalex: Any,
    bare: str,
    name: str,
    record_fn: Any = None,
) -> ExternalAuthor | None:
    try:
        record = openalex.lookup_author_by_id(bare)
    except BudgetExceeded:
        raise
    except Exception as exc:  # noqa: BLE001 - 查不到就退回姓名档，不阻塞判定
        _note_once(
            record_fn,
            f"oa_author_id:{getattr(exc, 'status', type(exc).__name__)}",
            trigger="OpenAlex 作者 id 查询失败",
            observation=f"首次失败样例 {name}（{bare}）: {exc}",
            action="退回姓名档案或记为身份未核验，继续判定引用语境",
            before="按作者 id 取档案",
            after="姓名档案 / 未核验",
            phase="identity",
        )
        return None
    external = ExternalAuthor(
        source="openalex_id",
        display_name=str(record.get("display_name") or name),
        affiliation=str(record.get("affiliation") or ""),
        orcid=str(record.get("orcid") or ""),
        paper_count=int(record.get("paper_count") or 0),
        h_index=int(record.get("h_index") or 0),
        citation_count=int(record.get("citation_count") or 0),
        url=f"https://openalex.org/{bare}",
    )
    # 档案里可能记着多段任职机构：全部带上，供"机构是否对得上"的比较使用
    external.affiliations = [str(x) for x in (record.get("affiliations") or []) if str(x).strip()]
    return external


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
    cache_key = f"name:{' '.join(name.lower().split())}"
    if cache_key in _ONLINE_CACHE:
        _PERSON_STATS["hits"] += 1
        return [_copy_author(a) for a in _ONLINE_CACHE[cache_key]]
    with _person_lock(cache_key):
        if cache_key in _ONLINE_CACHE:  # 并发下另一个线程刚查完
            _PERSON_STATS["hits"] += 1
            return [_copy_author(a) for a in _ONLINE_CACHE[cache_key]]
        _PERSON_STATS["misses"] += 1
        externals = _fetch_online_externals(name, s2, openalex, record_fn)
        _ONLINE_CACHE[cache_key] = list(externals)
        for ext in externals:
            orcid = str(getattr(ext, "orcid", "") or "").strip().lower()
            if orcid:
                _PERSON_BY_ORCID.setdefault(orcid, cache_key)
        return [_copy_author(a) for a in externals]


def _fetch_online_externals(
    name: str,
    s2: Any,
    openalex: Any,
    record_fn: Any = None,
) -> list[ExternalAuthor]:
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
    return externals


def _verify_identity_cached(
    source: CitationSource,
    *,
    offline: bool,
    identity_online: bool | None = None,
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
    # 按署名 id 取作者档案可以单独放行：cache-only 轮里其它链路照旧不联网，
    # 只允许"作者 id → OpenAlex 档案"这一路补查（结果落共享快照，下轮直接复用）。
    id_online = (not offline) if identity_online is None else bool(identity_online)
    # 在线查人只查"值得查"的：名单里能对上静态头衔的名字（确认头衔/机构），
    # 加上第一/末位作者（补 h-index 等计量）。一篇文章最多 4 次，
    # 否则 30 个作者 × 每篇 2 个接口，预算瞬间见底且大量同名噪声。
    online_targets: list[str] = []
    lead_targets: list[str] = []
    # 姓名检索只在真正联网时做；"首/末位作者"名单独立计算，因为按署名 id 取档案
    # 这条路即使 cache-only 也可能被单独放行（id 锚定，不存在同名风险）。
    if metadata_anchor:
        registry_hits = [n for n in candidates if _norm_name(n) in (registry or {})]
        leads = [candidates[0], candidates[-1]] if candidates else []
        lead_targets = list(dict.fromkeys(leads))[:2]
        if not offline:
            online_targets = list(dict.fromkeys([*registry_hits, *leads]))[:4]
    else:
        lead_targets = candidates[:1] + candidates[-1:] if len(candidates) > 1 else candidates[:1]
        if not offline:
            online_targets = candidates
    confidence_rank = {"high": 3, "medium": 2, "low": 1, "none": 0}

    best: IdentityResult | None = None
    best_key = (-1, -1, -1)
    # 书目署名里带 ORCID / OpenAlex 作者 id 的作者：这是“这篇论文作者是这个人”的
    # 硬记录，比按姓名去 S2/OpenAlex 搜人可靠，直接作为外部锚点喂进核验。
    # 2026-12-19 修：键原来用 detail["name"]（OpenAlex 的倒装写法 "Zhang, Qinggang"），
    # 与作者表里的 "Qinggang Zhang" 归一化后对不上，3596 条署名 ORCID 实际只挂上了百来条；
    # 改用 display_name，并同时保留 OpenAlex 作者 id（按 id 取计量可完全避开同名）。
    authorship_orcids: dict[str, dict[str, str]] = {}
    for detail in getattr(source, "author_details", None) or []:
        detail = detail or {}
        label = str(detail.get("display_name") or detail.get("name") or "").strip()
        if not label:
            continue
        key = _norm_name(label)
        if key in authorship_orcids:
            continue
        institutions = [str(x).strip() for x in (detail.get("institutions") or []) if str(x).strip()]
        authorship_orcids[key] = {
            "orcid": str(detail.get("orcid") or "").strip(),
            "affiliation": institutions[0] if institutions else "",
            "institutions": institutions,
            "author_id": str(detail.get("id") or "").strip(),
        }
    for name in candidates:
        externals = list(external_lookup(name)) if external_lookup else []
        authored = authorship_orcids.get(_norm_name(name)) or {}
        # 署名里有 OpenAlex 作者 id 时，先按 id 取档案：这条链路既不猜姓名，
        # 也不受"同名"影响，是覆盖率与准确率同时最好的一路（只给首/末位作者用，
        # 每篇最多 2 次，避免把身份预算吃光）。
        if (
            id_online
            and openalex is not None
            and authored.get("author_id")
            and name in lead_targets
            and not any(ext.h_index for ext in externals)
        ):
            profile = _author_by_id(openalex, authored["author_id"], name, record_fn=record_fn)
            if profile is not None:
                # 论文自己记录的署名机构 vs 档案机构：全都不重合才提示"机构待核"。
                # 一个人可能同时挂实验室与学校，档案也可能记着多段任职，
                # 所以这里按"任意一条对得上就算对得上"比较。
                paper_insts = authored.get("institutions") or []
                profile_insts = list(profile.affiliations or ([profile.affiliation] if profile.affiliation else []))
                if paper_insts and profile_insts and not any(
                    _same_affiliation(a, b) for a in profile_insts for b in paper_insts
                ):
                    profile.affiliation_note = (
                        f"档案记录的机构「{'、'.join(profile_insts[:2])}」"
                        f"与论文署名机构「{'、'.join(paper_insts[:2])}」无交集"
                    )
                # 展示用机构一律以论文自己记录的署名为准：档案机构可能是平台归并的结果，
                # 而署名机构在论文里可回查。档案机构只留给上面的"一致性"判断。
                if paper_insts:
                    profile.affiliation = paper_insts[0]
                externals = [*externals, profile]
        elif id_online and authored.get("orcid") and not any(ext.h_index for ext in externals):
            # 这篇只带 ORCID、没有 OpenAlex id：如果同一人此前已按 id 查过，
            # 直接复用那份档案，不再走一遍姓名检索。
            cached_by_orcid = _cached_author_by_orcid(authored["orcid"])
            if cached_by_orcid is not None:
                externals = [*externals, cached_by_orcid]
        if not externals and name in online_targets:
            externals = _online_externals(name, s2, openalex, record_fn=record_fn)
        # 预筛阶段（prestige）已经按 author id 取过计量的作者，直接复用，不再重复请求
        prestige_author = (
            (getattr(source, "author_prestige", None) or {}).get("authors", {}) or {}
        ).get(name) or {}
        if int(prestige_author.get("h_index") or 0) > 0 and not any(ext.h_index for ext in externals):
            externals = [
                *externals,
                ExternalAuthor(
                    source="prestige_id",
                    display_name=str(prestige_author.get("display_name") or name),
                    affiliation=str(prestige_author.get("affiliation") or ""),
                    orcid=str(prestige_author.get("orcid") or ""),
                    h_index=int(prestige_author.get("h_index") or 0),
                ),
            ]
        if authored.get("orcid"):
            record_orcid = authored
            if not any(ext.orcid == record_orcid["orcid"] for ext in externals):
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


def prefetch_source_points(
    source: CitationSource,
    target: PaperRecord,
    points: list[CitationPoint],
    document: Any,
    llm: Any,
    config: Any,
) -> int:
    """把这一篇代表作的多条候选合并成若干次请求，答案先存进 prefetch 表。

    只在 `judgment.batch_size > 1` 时生效：同一篇的语境彼此相邻、目标论文相同，
    合并进一次请求不会让模型失去判断依据，却能把"端点每分钟 11 次"变成
    "每分钟 11×N 条候选"。返回真正提交进合并请求的条数（0 表示没走批量）。
    """
    if llm is None or not getattr(llm, "available", False):
        return 0
    if config is None:
        return 0
    try:
        batch_size = int(config.get("judgment.batch_size", 1) or 1)
    except (TypeError, ValueError):
        batch_size = 1
    if batch_size <= 1 or len(points) < 2:
        return 0

    level = config.get("judgment.default_window", 1)
    hint = _target_hint(target)
    bundles: list[Any] = []
    keys: list[tuple[str, str, int]] = []
    for point in points:
        bundle = build_context(document, point, level)
        bundle.target_hint = hint
        bundles.append(bundle)
        keys.append(prefetch_point_key(source.source_id, point, level))

    submitted = 0
    for start in range(0, len(bundles), batch_size):
        chunk = bundles[start : start + batch_size]
        chunk_keys = keys[start : start + batch_size]
        # 落单的一条交给逐条判定：为一条单发一次批量请求，调用次数只多不少
        if len(chunk) < 2:
            continue
        submitted += int(prefetch_request_batch(chunk, chunk_keys, llm))
    return submitted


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
    identity_online: bool = False,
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
    prefetch_key: tuple[str, str, int] | None = None,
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

    # 本地预筛选（默认关）：语境里连标题词、作者-年份、引用标记都没有时，
    # 不花一次模型调用，直接记 unclear。条目仍在证据表里、原因可回查。
    use_llm = llm
    prefiltered_reason = ""
    if config is not None and bool(config.get("judgment.prefilter", False)):
        skip, why = prefilter_should_skip(bundle, target, point)
        if skip:
            use_llm = None
            prefiltered_reason = why

    judgment = classify(
        bundle,
        use_llm,
        verify_text=document_text,
        vote_samples=vote_samples,
        positive_vote_samples=positive_vote_samples,
        target_terms=terms,
        prefetch_key=prefetch_key,
    )
    if prefiltered_reason:
        _mark_prefiltered(judgment, prefiltered_reason)
    _note_benchmark_demotion(judgment, source, point, record_fn)

    while judgment.category == "unclear" and not prefiltered_reason:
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
            identity_online=identity_online,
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
