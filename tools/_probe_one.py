# -*- coding: utf-8 -*-
"""核对单个条目：Mohit Bansal 在 Wikidata 里到底有没有 P496 / P166。"""
import httpx

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"
q = """
SELECT ?person ?personLabel ?orcid ?awardLabel WHERE {
  ?person rdfs:label "Mohit Bansal"@en .
  OPTIONAL { ?person wdt:P496 ?orcid }
  OPTIONAL { ?person p:P166 ?s . ?s ps:P166 ?award }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
"""
r = httpx.get(
    "https://query.wikidata.org/sparql",
    params={"query": q, "format": "json"},
    headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
    timeout=60,
)
print(r.status_code, len(r.text))
if r.status_code == 200:
    for row in r.json()["results"]["bindings"]:
        print(
            (row.get("person") or {}).get("value", "").rsplit("/", 1)[-1],
            (row.get("personLabel") or {}).get("value"),
            "| orcid:", (row.get("orcid") or {}).get("value"),
            "| award:", (row.get("awardLabel") or {}).get("value"),
        )
else:
    print(r.text[:200])
