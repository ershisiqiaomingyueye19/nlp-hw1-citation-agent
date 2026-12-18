# -*- coding: utf-8 -*-
"""1) 用现有解析器数 ACL Wiki 到底能出多少人；2) 复现 16 奖项 SPARQL 的真实行为。"""
import sys
import time

import httpx

sys.path.insert(0, "src")
from citation_agent.judgment.titles import (  # noqa: E402
    DEFAULT_AWARD_QIDS,
    build_wikidata_query,
    parse_acl_fellows_html,
)

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"

print("== ACL Wiki 解析结果 ==")
r = httpx.get("https://aclweb.org/aclwiki/ACL_Fellows", headers={"User-Agent": UA}, timeout=30)
recs = parse_acl_fellows_html(r.text)
print("records:", len(recs))
years = {}
for rec in recs:
    years[rec["year"]] = years.get(rec["year"], 0) + 1
print("按年份:", dict(sorted(years.items())))

import re  # noqa: E402

heads = re.findall(r"<h[23][^>]*>(.*?)</h[23]>", r.text, re.S)
print("页面 h2/h3 标题:", [re.sub(r"<[^>]+>", "", h).strip()[:40] for h in heads][:25])

print("\n== 16 奖项 SPARQL（现行代码的 query） ==")
q = build_wikidata_query(list(DEFAULT_AWARD_QIDS))
print("query len:", len(q))
t0 = time.time()
try:
    resp = httpx.get(
        "https://query.wikidata.org/sparql",
        params={"query": q, "format": "json"},
        headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
        timeout=120,
    )
    dt = time.time() - t0
    print("status", resp.status_code, f"{dt:.1f}s", "len", len(resp.text))
    if resp.status_code == 200:
        rows = resp.json()["results"]["bindings"]
        print("rows:", len(rows))
    else:
        print(resp.text[:400].replace("\n", " "))
except Exception as exc:
    print("ERR", type(exc).__name__, str(exc)[:300], f"{time.time() - t0:.1f}s")
