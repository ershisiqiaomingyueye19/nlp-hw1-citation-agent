# -*- coding: utf-8 -*-
"""反向验证：用引用文献作者 ORCID 去 Wikidata 反查其获奖记录（P166）。"""
import json
import re

import httpx

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"
ORCIDS = [
    "0000-0001-5522-1351",  # Mohit Bansal
    "0000-0002-6011-6115",  # Maosong Sun
    "0000-0002-5702-6143",  # Jianfeng Gao
    "0009-0002-1447-5173",  # Dan Roth
    "0000-0002-6221-6195",  # Hang Li
    "0000-0002-0661-7189",  # Jimmy Lin
]

q = """
SELECT ?person ?personLabel ?awardLabel ?employerLabel ?date WHERE {
  VALUES ?orcid { %s }
  ?person wdt:P496 ?orcid .
  OPTIONAL { ?person p:P166 ?s . ?s ps:P166 ?award .
             OPTIONAL { ?s pq:P585 ?date } }
  OPTIONAL { ?person wdt:P108 ?employer }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en,zh". }
}
""" % " ".join('"%s"' % o for o in ORCIDS)

r = httpx.get(
    "https://query.wikidata.org/sparql",
    params={"query": q, "format": "json"},
    headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
    timeout=90,
)
print("status", r.status_code, "len", len(r.text))
if r.status_code != 200:
    print(r.text[:300])
else:
    rows = r.json()["results"]["bindings"]
    print("rows:", len(rows))
    for row in rows:
        print(
            (row.get("personLabel") or {}).get("value", "?"),
            "|",
            (row.get("awardLabel") or {}).get("value", "-"),
            "|",
            (row.get("employerLabel") or {}).get("value", "-"),
            "|",
            (row.get("date") or {}).get("value", "")[:4],
        )
