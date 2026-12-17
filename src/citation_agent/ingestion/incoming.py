"""采集施引论文，跨目标归并来源，保留每条关系实际出现的库。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from ..schemas import PaperRecord
from .clients import OPENALEX_BASE as OA
from .clients import S2_BASE as S2
from .clients import S2_CITATION_FIELDS, OpenAlexClient, SemanticScholarClient, normalize_doi
from .discovery import OA_FIELDS, date_filter
from .versions import as_source, merge_papers


def _rows(client, target: PaperRecord, options, start, end):
    for work_id in target.source_ids.get("OA", []):
        params = {
            "filter": f"cites:{work_id},{date_filter(start, end)}",
            "select": OA_FIELDS,
            "sort": "publication_date:asc",
        }
        for row in client.pages("OA", OA + "/works", params, options, target.dedup_key):
            yield "OA", OpenAlexClient._to_paper(row)
    ids = target.source_ids.get("S2", [])
    for pid in ids or (["DOI:" + target.doi] if target.doi else []):
        # 引用片段/意图/是否具影响力必须显式请求，否则 S2 不返回（旧版就是这里漏了，
        # 导致全文缺失时没有任何兜底线索可用）。
        params = {"fields": S2_CITATION_FIELDS}
        for row in client.pages("S2", f"{S2}/paper/{pid}/citations", params, options, target.dedup_key):
            paper = SemanticScholarClient._to_paper(
                row.get("citingPaper") or {},
                contexts=[c for c in (row.get("contexts") or []) if c],
                intents=[i for i in (row.get("intents") or []) if i],
                influential=bool(row.get("isInfluential")),
            )
            yield "S2", paper


def collect_incoming(client, targets, options, profile, coverage, record):
    start = options.get("citation_year_from", profile.year_from)
    end = options.get("citation_year_to", profile.year_to)
    observed = defaultdict(set)
    raw = []
    for target in targets:
        if client.stopped:
            break
        counts = Counter()
        dropped = Counter()
        lower = max(target.year, start)
        if lower > end:
            client.scope.append(
                {"target": target.dedup_key, "in_scope_raw": {}, "excluded": {"scope_empty": 1}}
            )
            continue
        for src, p in _rows(client, target, options, lower, end):
            if not p.paper_id or not p.title or not p.year:
                dropped["missing_metadata"] += 1
            elif not lower <= p.year <= end:
                dropped["out_of_scope"] += 1
            elif (p.doi and p.doi == target.doi) or p.paper_id in target.source_ids.get(src, []):
                dropped["target_itself"] += 1
            else:
                observed[src, p.paper_id].add(target.dedup_key)
                counts[src] += 1
                raw.append(p)
        client.scope.append(
            {"target": target.dedup_key, "in_scope_raw": dict(counts), "excluded": dict(dropped)}
        )
    grouped = defaultdict(list)
    for p in merge_papers(raw):
        by_target = defaultdict(set)
        for src, ids in p.source_ids.items():
            for pid in ids:
                for target in observed[src, pid]:
                    by_target[target].add(src)
        for key, sources in by_target.items():
            grouped[key].append(as_source(p, sources))

    pairs = []
    for target, scope in zip(targets, client.scope, strict=False):
        sources = grouped[scope["target"]]
        # 下载/判定预算有限，先读最可能给出实质结论的：
        # S2 标记具影响力 → 片段意图是方法/结果（不是背景）→ 有片段 → 有开放版
        # → 双源共现 → 新近。规则透明，能在报告与决策记录里逐条复述。
        def _priority(s):
            substantive_hint = any(
                i.lower() in {"methodology", "result"} for i in s.s2_intents
            )
            return (
                not s.s2_influential,
                not substantive_hint,
                not bool(s.s2_contexts),
                not (s.open_access_pdf or s.best_oa_location or s.arxiv_url),
                -len(s.observed_in),
                -s.year,
                s.dedup_key,
            )

        sources.sort(key=_priority)
        influential = sum(1 for s in sources if s.s2_influential)
        with_snippets = sum(1 for s in sources if s.s2_contexts)
        scope["s2_influential"] = influential
        scope["s2_with_snippets"] = with_snippets
        if sources and record:
            record(
                trigger="施引文献排序",
                observation=(
                    f"{target.title[:40]}… 共 {len(sources)} 篇，其中 S2 标记具影响力 {influential} 篇、"
                    f"带引用片段 {with_snippets} 篇"
                ),
                action="按“具影响力→片段意图为方法/结果→有片段→有开放全文→双源共现→新近”排序，预算优先给高价值来源",
                before="按开放版与共现数排序",
                after="高价值来源前置",
                phase="collect",
            )
        if len({s.dedup_key for s in sources}) != len(sources):
            raise ValueError("版本归并后存在重复目标与来源组合")
        scope["after_dedup"] = len(sources)
        scope["both"] = sum(len(s.observed_in) == 2 for s in sources)
        pairs.append((target, sources))
        if len(scope["in_scope_raw"]) < 2 or len(sources) < 20:
            record(
                trigger="单源或施引材料不足",
                observation=f"{target.title} {scope['in_scope_raw']}",
                action="保留已取得的施引关系并标记覆盖局限",
                before="双源采集",
                after=f"实得 {len(sources)} 篇",
                phase="collect",
            )
    coverage["candidate_total"] = len(raw)
    coverage["after_dedup"] = sum(len(rows) for _, rows in pairs)
    coverage["unique_sources"] = len({row.source_id for _, rows in pairs for row in rows})
    return pairs


def compare_recall(client, pairs, options, profile):
    comparisons = []
    for target, rows in pairs:
        if not target.doi or client.stopped:
            comparisons.append(
                {"target": target.dedup_key, "recall": None, "error": client.stopped or "no_doi"}
            )
            continue
        base = "https://opencitations.net/index/api/v2/citations/doi:"
        # 代表作可能由预印本建档，题名回查还会带回正式版本。对照两版并去重施引 DOI。
        dois = {target.doi}
        dois.update(
            normalize_doi(loc["doi"]) for loc in target.locations
            if loc.get("version") == "publishedVersion" and loc.get("doi")
        )
        result = {"target": target.dedup_key, "url": base + target.doi, "recall": None, "versions": []}
        comparisons.append(result)
        lower = max(target.year, options.get("citation_year_from", profile.year_from))
        upper = options.get("citation_year_to", profile.year_to)
        baseline = set()
        for doi in [target.doi, *sorted(dois - {target.doi})]:
            version = {"url": base + doi}
            result["versions"].append(version)
            data = client.get(version["url"])
            if not isinstance(data, list):
                version["error"] = client.stopped or "unavailable"
                continue
            identifiers = set()
            for item in data:
                year = (item.get("creation") or "")[:4]
                match = re.search(r"(?:^|\s)doi:(\S+)", item.get("citing") or "")
                if match and year.isdigit() and lower <= int(year) <= upper:
                    identifiers.add(normalize_doi(match[1]))
            version["count"] = len(identifiers)
            baseline.update(identifiers)
        if all("error" in v for v in result["versions"]):
            result["error"] = client.stopped or "unavailable"
            continue
        found = {s.doi for s in rows if s.doi}
        found.update(v["doi"] for s in rows for v in s.locations if v.get("doi"))
        hits = baseline & found
        result.update(
            baseline_dois=sorted(baseline),
            matched=sorted(hits),
            missing=sorted(baseline - found),
            recall=len(hits) / len(baseline) if baseline else None,
        )
    return comparisons
