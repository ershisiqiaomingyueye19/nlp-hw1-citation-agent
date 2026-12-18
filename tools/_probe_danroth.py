# -*- coding: utf-8 -*-
"""直接复算 Dan Roth 这条：同一份名册 + 同一份首页文本，看 verify_identity 给什么结论。"""
import json
import sys

sys.path.insert(0, "src")

from citation_agent.fulltext.parser import load_document  # noqa: E402
from citation_agent.fulltext.resolver import FulltextResolver  # noqa: E402
from citation_agent.judgment.identity import (  # noqa: E402
    ExternalAuthor,
    affiliation_confirmed,
    title_registry_from_payload,
    verify_identity,
)
from citation_agent.judgment.titles import fetch_registry_sources  # noqa: E402
from citation_agent.ingestion.budget import Budget  # noqa: E402
from citation_agent.schemas import CitationSource  # noqa: E402
from citation_agent.utils.http import HttpClient  # noqa: E402

RUN = "outputs/live_1218_titles2"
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
print("dan roth 条目:", [(r["title"], r["affiliation_at_election"], r["person_qid"]) for r in registry.get("dan roth", [])])

ev = json.load(open(RUN + "/evidence.json", encoding="utf-8"))
citing = json.load(open(RUN + "/citing_papers.json", encoding="utf-8"))
srcs = {s["source_id"]: s for block in citing for s in block["sources"]}
row = next(e for e in ev if (e.get("identity") or {}).get("name") == "Dan Roth"
           and (e.get("identity") or {}).get("titles_match") == "unconfirmed")
sid = row["source_id"]
src = CitationSource.from_dict(srcs[sid])
res = FulltextResolver({}, http, Budget({})).reuse_local(src)
doc = load_document(res.path, sid)
first = " ".join(s.text for s in doc.sentences if s.page <= 1) or doc.text[:3000]
print("首页字数:", len(first), "| sentences:", len(doc.sentences), "pages:", sorted({s.page for s in doc.sentences})[:6])
print("affiliation_confirmed →", affiliation_confirmed("Dan Roth", ["Dan Roth"], registry, first))

result = verify_identity(
    "Dan Roth",
    src.authors,
    externals=[ExternalAuthor("oa_authorship", "Dan Roth", "", "0009-0002-1447-5173")],
    registry=registry,
    citer_page_text=first,
    authors_from_metadata=bool(src.authors_from),
)
print("verify_identity →", result.titles_match, result.confidence, result.titles)
print("evidence:", result.evidence_quote[:120])
