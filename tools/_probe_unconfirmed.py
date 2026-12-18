# -*- coding: utf-8 -*-
"""抽查 unconfirmed 来源的首页文本：机构词有没有、离姓名多远、是否为空。"""
import json
import re
import sys

sys.path.insert(0, "src")

from citation_agent.fulltext.parser import load_document  # noqa: E402
from citation_agent.fulltext.resolver import FulltextResolver  # noqa: E402
from citation_agent.judgment.identity import (  # noqa: E402
    _tokens_near_name,
    declared_affiliations,
    title_registry_from_payload,
)
from citation_agent.judgment.titles import fetch_registry_sources, parse_wikidata_rows  # noqa: E402
from citation_agent.schemas import CitationSource  # noqa: E402
from citation_agent.ingestion.budget import Budget  # noqa: E402
from citation_agent.utils.http import HttpClient  # noqa: E402

RUN = "outputs/live_1218_titles2"

# 名册从缓存重建（prefer-cache，不会打网络）
http = HttpClient(timeout=120, min_interval=2.0, cache_mode="prefer-cache")
records, _ = fetch_registry_sources(
    [
        {"url": "https://aclweb.org/aclwiki/ACL_Fellows", "parser": "acl_fellow_html"},
        {
            "url": "https://query.wikidata.org/sparql",
            "parser": "wikidata_awards",
            "awards": [
                "Q59765913", "Q18748042", "Q18748039", "Q185667", "Q111734", "Q5442484",
                "Q9384263", "Q10873733", "Q38104", "Q44585", "Q80061", "Q37922",
                "Q47170", "Q35637", "Q84606034", "Q63315195",
            ],
        },
    ],
    http,
)
registry = title_registry_from_payload(records)
print("名册:", len(registry), "姓名")

ev = json.load(open(RUN + "/evidence.json", encoding="utf-8"))
targets = [e for e in ev if (e.get("identity") or {}).get("titles_match") == "unconfirmed"]
citing = json.load(open(RUN + "/citing_papers.json", encoding="utf-8"))
srcs = {s["source_id"]: s for block in citing for s in block["sources"]}

resolver = FulltextResolver({}, http, Budget({}))
seen = set()
for e in targets[:6]:
    sid = e["source_id"]
    name = e["identity"]["name"]
    if sid in seen:
        continue
    seen.add(sid)
    src = CitationSource.from_dict(srcs[sid])
    res = resolver.reuse_local(src)
    if res is None:
        print(sid, name, "→ 本地无 PDF")
        continue
    doc = load_document(res.path, sid)
    first = " ".join(s.text for s in doc.sentences if s.page <= 1) or doc.text[:3000]
    declared = declared_affiliations(name, [name], registry)
    near = _tokens_near_name(first, name)
    hit_tokens = [t for a in declared for t in re.findall(r"[a-z]+", a.lower()) if t in near]
    print(
        f"{sid} {name:16s} 首页{len(first):5d}字 声明机构={declared[:2]} 姓名附近命中={hit_tokens[:6]}"
    )
