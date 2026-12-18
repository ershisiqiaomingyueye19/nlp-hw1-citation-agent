# -*- coding: utf-8 -*-
"""联网实测：新名册抓取能拿到多少人、多少带 ORCID；对上一轮的 18 组命中能核实几条。"""
import json
import sys

sys.path.insert(0, "src")

from citation_agent.judgment.identity import (  # noqa: E402
    ExternalAuthor,
    registry_orcid_index,
    title_registry_from_payload,
    verify_identity,
)
from citation_agent.judgment.titles import fetch_orcid_awards, fetch_registry_sources  # noqa: E402
from citation_agent.utils.http import HttpClient  # noqa: E402

RUN = r"outputs/live_1218_full"

http = HttpClient(timeout=120, min_interval=2.0, cache_mode="network")
specs = [
    {"url": "https://aclweb.org/aclwiki/ACL_Fellows", "parser": "acl_fellow_html"},
    {
        "url": "https://query.wikidata.org/sparql",
        "parser": "wikidata_awards",
        "awards": [
            "Q59765913", "Q18748039", "Q185667", "Q47170", "Q174929", "Q47170",
            "Q829250", "Q989963", "Q84606034", "Q63315195", "Q19605968", "Q174929",
        ],
    },
]
records, report = fetch_registry_sources(specs, http)
registry = title_registry_from_payload(records)
orcid_count = sum(1 for recs in registry.values() for r in recs if r.get("orcid"))
print("抓取报告:")
for r in report:
    print(f"  {r['parser']:18s} {r['status']:7s} {r['count']:5d} 条  {r['detail']}")
print(f"名册姓名 {len(registry)} 个，条目 {sum(len(v) for v in registry.values())} 条，其中带 ORCID {orcid_count} 条")

index = registry_orcid_index(registry)
print(f"ORCID 索引 {len(index)} 个")

# 用上一轮的实际命中重算：如果 ORCID 通道生效，这几条应当变成 orcid_confirmed
ev = json.load(open(RUN + "/evidence.json", encoding="utf-8"))
pairs = {(e["identity"]["name"], e["source_id"]) for e in ev if (e.get("identity") or {}).get("titles")}
citing = json.load(open(RUN + "/citing_papers.json", encoding="utf-8"))
srcs = {s["source_id"]: s for block in citing for s in block["sources"]}

lookups = 0
for name, sid in sorted(pairs):
    src = srcs.get(sid, {})
    details = [
        d for d in (src.get("author_details") or [])
        if str(d.get("name", "")).lower() == name.lower()
    ]
    ext = [
        ExternalAuthor(
            source="oa_authorship",
            display_name=d.get("name", name),
            affiliation=d.get("institution", ""),
            orcid=d.get("orcid", "") or "",
        )
        for d in details
    ]
    ext = [e for e in ext if e.orcid]

    def lookup(orcid: str):
        global lookups
        lookups += 1
        return fetch_orcid_awards(http, orcid)

    result = verify_identity(
        name,
        src.get("authors") or [name],
        externals=ext,
        registry=registry,
        registry_by_orcid=index,
        orcid_title_lookup=lookup,
        authors_from_metadata=bool(src.get("authors_from")),
    )
    print(
        f"{name:18s} match={result.titles_match or '-':16s} conf={result.confidence:6s} "
        f"titles={result.titles}"
    )
print("ORCID 反查次数:", lookups, "| 真实 HTTP 请求:", http.live_requests)
