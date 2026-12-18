# -*- coding: utf-8 -*-
"""跟随 301 看 ACL Fellows 真正落在哪一页、能解析出多少人。"""
import sys

import httpx

sys.path.insert(0, "src")
from citation_agent.judgment.titles import _strip_tags, parse_acl_fellows_html  # noqa: E402

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"
r = httpx.get("https://aclweb.org/aclwiki/ACL_Fellows", headers={"User-Agent": UA},
              follow_redirects=True, timeout=30)
print("final url:", r.url, "status", r.status_code, "len", len(r.text))
print("history:", [(h.status_code, str(h.url)) for h in r.history])
recs = parse_acl_fellows_html(r.text)
years = {}
for rec in recs:
    years[rec["year"]] = years.get(rec["year"], 0) + 1
print("records:", len(recs), "years:", dict(sorted(years.items())))
lines = _strip_tags(r.text)
heads = [ln for ln in lines if "Fellow" in ln][:12]
print("Fellow 行:", heads)
print("总行数:", len(lines))
