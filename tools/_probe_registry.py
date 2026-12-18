# -*- coding: utf-8 -*-
"""诊断头衔名册两个上游：ACL Wiki 页面结构、Wikidata SPARQL 是否可查。"""
import json
import sys

import httpx

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"

print("== 1. ACL Wiki ==")
try:
    r = httpx.get(
        "https://aclweb.org/aclwiki/ACL_Fellows",
        headers={"User-Agent": UA, "Accept": "text/html"},
        follow_redirects=True,
        timeout=30,
    )
    print("status", r.status_code, "len", len(r.text))
    body = r.text
    for key in ["Fellows", "2024 Fellows", "<table", "<ul", "<h2", "<h3"]:
        print(f"  count {key!r}:", body.count(key))
    i = body.find("Fellows")
    print("  head:", body[:200].replace("\n", " ")[:200])
except Exception as exc:
    print("ERR", type(exc).__name__, exc)

print("\n== 2. Wikidata SPARQL ==")
query = """
SELECT ?person ?personLabel ?awardLabel ?employerLabel ?date WHERE {
  VALUES ?award { wd:Q59765913 wd:Q18748039 wd:Q185667 }
  ?person wdt:P31 wd:Q5; p:P166 ?statement .
  ?statement ps:P166 ?award .
  OPTIONAL { ?statement pq:P585 ?date }
  OPTIONAL { ?person wdt:P108 ?employer }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en,zh". }
}
LIMIT 50
"""
for ua in [UA, "citation-agent/0.1 (research; 10581528@qq.com)"]:
    try:
        r = httpx.get(
            "https://query.wikidata.org/sparql",
            params={"query": query, "format": "json"},
            headers={"User-Agent": ua, "Accept": "application/sparql-results+json"},
            timeout=60,
        )
        print("ua:", ua[:30], "status", r.status_code, "len", len(r.text))
        if r.status_code == 200:
            data = r.json()
            rows = data["results"]["bindings"]
            print("  rows:", len(rows))
            for row in rows[:3]:
                print("   ", row["personLabel"]["value"], "|", row["awardLabel"]["value"])
        else:
            print("  body:", r.text[:300].replace("\n", " "))
    except Exception as exc:
        print("ua:", ua[:30], "ERR", type(exc).__name__, str(exc)[:200])
