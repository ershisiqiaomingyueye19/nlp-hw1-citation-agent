"""采集施引论文，跨目标归并来源，保留每条关系实际出现的库。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict

from ..schemas import PaperRecord
from .clients import OPENALEX_BASE as OA
from .clients import S2_BASE as S2
from .clients import OpenAlexClient, SemanticScholarClient, normalize_doi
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
        params = {"fields": "title,authors,year,externalIds,openAccessPdf,url,venue"}
        for row in client.pages("S2", f"{S2}/paper/{pid}/citations", params, options, target.dedup_key):
            yield "S2", SemanticScholarClient._to_paper(row.get("citingPaper") or {})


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
        sources.sort(
            key=lambda s: (
                not (s.open_access_pdf or s.best_oa_location or s.arxiv_url),
                -len(s.observed_in),
                s.dedup_key,
            )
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
        path = "https://opencitations.net/index/api/v2/citations/doi:" + target.doi
        data = client.get(path)
        result = {"target": target.dedup_key, "url": path, "recall": None}
        comparisons.append(result)
        if not isinstance(data, list):
            result["error"] = client.stopped or "unavailable"
            continue
        lower = max(target.year, options.get("citation_year_from", profile.year_from))
        upper = options.get("citation_year_to", profile.year_to)
        baseline = set()
        for item in data:
            year = (item.get("creation") or "")[:4]
            match = re.search(r"(?:^|\s)doi:(\S+)", item.get("citing") or "")
            if match and year.isdigit() and lower <= int(year) <= upper:
                baseline.add(normalize_doi(match[1]))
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
