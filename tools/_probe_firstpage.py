# -*- coding: utf-8 -*-
"""抽查一条 unconfirmed：首页文本到底有没有机构词、离姓名多远。"""
import json
import re
import sys

sys.path.insert(0, "src")

from citation_agent.fulltext.parse import parse_document  # noqa: E402
from citation_agent.fulltext.resolver import FulltextResolver  # noqa: E402
from citation_agent.schemas import CitationSource  # noqa: E402
from citation_agent.utils.budget import Budget  # noqa: E402
from citation_agent.utils.http import HttpClient  # noqa: E402

RUN = "outputs/live_1218_titles2"

ev = json.load(open(RUN + "/evidence.json", encoding="utf-8"))
targets = [e for e in ev if (e.get("identity") or {}).get("titles_match") == "unconfirmed"]
print("unconfirmed 记录:", len(targets))

citing = json.load(open(RUN + "/citing_papers.json", encoding="utf-8"))
srcs = {s["source_id"]: s for block in citing for s in block["sources"]}

seen = set()
resolver = FulltextResolver({}, HttpClient(timeout=60, min_interval=1.5, cache_mode="prefer-cache"), Budget({}))
for e in targets:
    sid = e["source_id"]
    if sid in seen:
        continue
    seen.add(sid)
    src = CitationSource.from_dict(srcs[sid])
    res = resolver.reuse_local(src)
    if res is None:
        print(sid, e["identity"]["name"], "→ 本地无 PDF")
        continue
    doc = parse_document(str(res.path), grobid_url="", timeout=60) if False else None
    break
print("需要解析器入口，见下")
