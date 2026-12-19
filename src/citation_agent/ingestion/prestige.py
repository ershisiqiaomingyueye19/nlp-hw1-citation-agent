"""引用者声望预筛：在下载全文之前，把高声望引用者（头衔/高 h-index/可选优先名单）前置。

设计原则：
- 只用书目元数据里已有的作者名单与作者 ID，不按姓名模糊搜人；
  优先使用 OpenAlex/S2 的 author id 拉计量，避免常见姓名同名错配。
- 本地头衔名册匹配零网络成本；h-index 查询有独立上限（retrieval.author_lookup_max），
  达到上限或身份预算耗尽时停止查询，不影响主流程。
- 结果是排序信号（prestige_score）与依据（prestige_basis），写入 CitationSource
  与决策日志，不直接改变引用类别判定。
"""

from __future__ import annotations

from typing import Any

from ..judgment.identity import _display_name_match
from ..judgment.identity import _norm as norm_name
from .budget import BudgetExceeded

SCORE_PRIORITY_CITER = 4.0
SCORE_TITLE_HIT = 3.0
SCORE_HIGH_H_INDEX = 2.0


def _title_hits(name: str, registry: dict[str, list[dict[str, str]]] | None) -> tuple[list[str], list[str]]:
    if not registry:
        return [], []
    titles: list[str] = []
    sources: list[str] = []
    for record in registry.get(norm_name(name), []) or []:
        title = str(record.get("title") or "").strip()
        if title and title not in titles:
            titles.append(title)
        label = str(record.get("url") or record.get("source") or "").strip()
        if label and label not in sources:
            sources.append(label)
    return titles, sources


def _detail_map(source: Any) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for detail in getattr(source, "author_details", []) or []:
        name = str(detail.get("name") or detail.get("display_name") or "")
        if name and name not in out:
            out[name] = detail
    return out


def _provider(detail: dict[str, Any]) -> str:
    raw = str(detail.get("source") or "").strip().lower()
    if raw in {"oa", "openalex"}:
        return "OA"
    if raw in {"s2", "semantic_scholar", "semanticscholar"}:
        return "S2"
    if detail.get("id") and "openalex.org" in str(detail.get("id")):
        return "OA"
    return "S2" if detail.get("id") else ""


def _lookup_author_metric(
    client: Any,
    provider: str,
    author_id: str,
) -> dict[str, Any]:
    if client is None:
        raise LookupError("无可用客户端")
    if provider == "OA":
        return client.lookup_author_by_id(author_id)
    return client.lookup_author_by_id(author_id)


def attach_prestige(
    pairs: list[tuple[Any, list[Any]]],
    *,
    profile: Any,
    registry: dict[str, list[dict[str, str]]] | None,
    openalex: Any = None,
    s2: Any = None,
    offline: bool = False,
    config: Any = None,
    record_fn: Any = None,
) -> dict[str, int]:
    """给每条 CitationSource 打分并写入 author_prestige/prestige_score/prestige_basis。"""
    enabled = bool(config.get("retrieval.prestige_enabled", True)) if config else True
    stats: dict[str, int] = {
        "prestige_candidates": 0,
        "priority_candidates": 0,
        "titled_candidates": 0,
        "high_h_candidates": 0,
        "prestiged_candidates": 0,
        "prestige_lookups": 0,
        "prestige_lookup_failures": 0,
        "prestige_lookup_budget_stopped": 0,
        "prestige_lookup_limit_reached": 0,
    }
    if not enabled:
        return stats

    priority_names = {
        norm_name(str(name))
        for name in (getattr(profile, "priority_citers", []) or [])
        if str(name or "").strip()
    }
    # null / 缺省 = 不限次：预筛只是排序信号，不该因为"查计量查够了"就把
    # 后面的候选全部放弃。写成数字才设闸（0 表示一次也不查）。
    raw_lookup = config.get("retrieval.author_lookup_max") if config else None
    lookup_max = None if raw_lookup in (None, "") else int(raw_lookup)
    h_cutoff = int(config.get("identity.highly_cited_h_index", 40) if config else 40)
    metric_cache: dict[str, tuple[dict[str, Any] | None, str]] = {}
    lookup_used = 0
    budget_stopped = False
    limit_reached = False

    for _target, sources in pairs:
        for source in sources:
            stats["prestige_candidates"] += 1
            authors = [str(a) for a in (getattr(source, "authors", []) or []) if str(a or "").strip()]
            details = _detail_map(source)
            authors_info: dict[str, dict[str, Any]] = {}
            priority_hits: list[str] = []
            matched_titles: list[str] = []
            title_sources_all: list[str] = []

            for name in dict.fromkeys(authors):
                titles, title_sources = _title_hits(name, registry)
                is_priority = norm_name(name) in priority_names
                if is_priority:
                    priority_hits.append(name)
                for title in titles:
                    if title not in matched_titles:
                        matched_titles.append(title)
                for label in title_sources:
                    if label not in title_sources_all:
                        title_sources_all.append(label)
                authors_info[name] = {
                    "priority": is_priority,
                    "titles": titles,
                    "title_sources": title_sources,
                    "h_index": 0,
                    "h_index_source": "",
                    "h_index_confident": False,
                    "display_name": "",
                    "orcid": "",
                    "affiliation": "",
                }

            # h-index 查询只针对第一/末位作者、头衔命中者、priority 命中者，最多 4 个，
            # 且必须来自书目元数据里已有的 author id（不按姓名搜人）。
            interesting: list[str] = []
            for candidate in [
                authors[0] if authors else "",
                authors[-1] if authors else "",
                *(n for n, info in authors_info.items() if info["titles"] or info["priority"]),
            ]:
                if candidate and candidate in authors_info and candidate not in interesting:
                    interesting.append(candidate)
            if not offline and not budget_stopped and not limit_reached:
                for name in interesting[:4]:
                    detail = details.get(name) or {}
                    author_id = str(detail.get("id") or "").strip()
                    provider = _provider(detail)
                    if not author_id or provider not in {"OA", "S2"}:
                        continue
                    if lookup_max is not None and lookup_used >= lookup_max:
                        limit_reached = True
                        break
                    key = f"{provider}:{author_id}"
                    if key not in metric_cache:
                        client = openalex if provider == "OA" else s2
                        try:
                            record = _lookup_author_metric(client, provider, author_id)
                            metric_cache[key] = (record, "")
                        except BudgetExceeded as exc:
                            metric_cache[key] = (None, str(exc))
                            budget_stopped = True
                            stats["prestige_lookup_budget_stopped"] = 1
                            break
                        except Exception as exc:  # noqa: BLE001 - 预筛失败不应中断主流程
                            metric_cache[key] = (None, f"{type(exc).__name__}: {exc}")
                            stats["prestige_lookup_failures"] += 1
                        lookup_used += 1
                        stats["prestige_lookups"] = lookup_used
                    record, error = metric_cache[key]
                    if not record:
                        if error:
                            continue
                        continue
                    display = str(record.get("display_name") or name)
                    if display and name and not _display_name_match(name, display):
                        continue
                    info = authors_info[name]
                    info["h_index"] = int(record.get("h_index") or 0)
                    info["h_index_source"] = f"{provider}:{author_id}"
                    info["h_index_confident"] = bool(info["h_index"] > 0)
                    info["display_name"] = display
                    info["orcid"] = str(record.get("orcid") or "")
                    info["affiliation"] = str(record.get("affiliation") or "")

            score = 0.0
            basis: list[str] = []
            best_author: dict[str, Any] = {}
            max_h_index = 0
            for name, info in authors_info.items():
                author_score = 0.0
                if info["priority"]:
                    author_score = max(author_score, SCORE_PRIORITY_CITER)
                    basis.append(f"priority_citer:{name}")
                if info["titles"]:
                    author_score = max(author_score, SCORE_TITLE_HIT)
                    basis.append(f"title_hit:{name}={'/'.join(info['titles'])}")
                max_h_index = max(max_h_index, int(info["h_index"] or 0))
                if info["h_index"] >= h_cutoff and info["h_index_confident"]:
                    author_score = max(author_score, SCORE_HIGH_H_INDEX)
                    basis.append(f"h_index>={h_cutoff}:{name}={info['h_index']}")
                if author_score > score:
                    score = author_score
                    best_author = {
                        "name": name,
                        "score": author_score,
                        "priority": info["priority"],
                        "titles": list(info["titles"]),
                        "h_index": info["h_index"],
                        "h_index_source": info["h_index_source"],
                    }
            source.prestige_score = score
            source.prestige_basis = basis
            source.author_prestige = {
                "best_author": best_author,
                "priority_hits": priority_hits,
                "matched_titles": matched_titles,
                "title_sources": title_sources_all,
                "max_h_index": max_h_index,
                "authors": authors_info,
            }
            if priority_hits:
                stats["priority_candidates"] += 1
            if matched_titles:
                stats["titled_candidates"] += 1
            if max_h_index >= h_cutoff:
                stats["high_h_candidates"] += 1
            if score >= 2:
                stats["prestiged_candidates"] += 1

    stats["prestige_lookup_budget_stopped"] = int(budget_stopped)
    stats["prestige_lookup_limit_reached"] = int(limit_reached)
    if record_fn and pairs:
        top = sorted(
            (s for _, sources in pairs for s in sources),
            key=lambda s: (-float(getattr(s, "prestige_score", 0) or 0), s.source_id),
        )[:5]
        top_text = "；".join(
            f"{s.title[:28]}…(score={s.prestige_score:g}, basis={'/'.join(s.prestige_basis) or '无'})"
            for s in top
            if getattr(s, "prestige_score", 0) > 0
        ) or "本轮候选头衔/高声望指标未命中"
        record_fn(
            trigger="高声望引用者预筛",
            observation=(
                f"候选 {stats['prestige_candidates']} 篇；priority 命中 {stats['priority_candidates']}、"
                f"头衔命中 {stats['titled_candidates']}、h-index≥{h_cutoff} {stats['high_h_candidates']}；"
                f"作者计量查询 {stats['prestige_lookups']} 次（失败 {stats['prestige_lookup_failures']}）"
            ),
            action=(
                "按 priority_citers → 头衔名册命中 → h-index≥阈值 给候选打声望分并前置排序；"
                "作者计量只用书目元数据里的 author id，不按姓名搜人"
            ),
            before="仅按 S2 意图/影响力/开放全文排序",
            after=f"加入声望分排序；高分样例：{top_text[:360]}",
            phase="collect",
        )
    return stats
