# -*- coding: utf-8 -*-
"""验证可落地路径：ACL Fellow 的 Wikidata ORCID 能否与引用文献作者 ORCID 对上。"""
import json
import re
import sys

import httpx

sys.path.insert(0, "src")

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"
RUN = r"outputs/live_1218_full"

q = """
SELECT ?person ?personLabel ?orcid ?employerLabel ?date WHERE {
  ?person wdt:P31 wd:Q5; p:P166 ?s .
  ?s ps:P166 wd:Q59765913 .
  OPTIONAL { ?s pq:P585 ?date }
  OPTIONAL { ?person wdt:P108 ?employer }
  OPTIONAL { ?person wdt:P496 ?orcid }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
LIMIT 4000
"""
r = httpx.get(
    "https://query.wikidata.org/sparql",
    params={"query": q, "format": "json"},
    headers={"User-Agent": UA, "Accept": "application/sparql-results+json"},
    timeout=120,
)
print("status", r.status_code, "len", len(r.text))
rows = r.json()["results"]["bindings"]
print("ACL Fellow rows:", len(rows))

fellows = {}
for row in rows:
    name = row["personLabel"]["value"].strip()
    orcid = re.sub(r"^https?://orcid\.org/", "", (row.get("orcid") or {}).get("value", ""))
    emp = (row.get("employerLabel") or {}).get("value", "")
    fellows.setdefault(name.lower(), []).append({"orcid": orcid, "employer": emp})
print("ACL Fellow 人数:", len(fellows), "带 ORCID 的:", sum(1 for v in fellows.values() if any(x["orcid"] for x in v)))

# 运行结果里的头衔命中者
ev = json.load(open(RUN + "/evidence.json", encoding="utf-8"))
pairs = {(e["identity"]["name"], e["source_id"]) for e in ev if (e.get("identity") or {}).get("titles")}
citing = json.load(open(RUN + "/citing_papers.json", encoding="utf-8"))
srcs = {}
for block in citing:
    for s in block["sources"]:
        srcs[s["source_id"]] = s

print("\n== 逐一核对 18 组命中 ==")
hit_orcid = hit_emp = 0
for name, sid in sorted(pairs):
    recs = fellows.get(name.lower(), [])
    dets = [d for d in (srcs.get(sid, {}).get("author_details") or []) if str(d.get("name", "")).lower() == name.lower()]
    author_orcids = {re.sub(r"^https?://orcid\.org/", "", d.get("orcid") or "") for d in dets} - {""}
    reg_orcids = {x["orcid"] for x in recs if x["orcid"]}
    employers = {x["employer"] for x in recs if x["employer"]}
    ok = bool(author_orcids & reg_orcids)
    hit_orcid += ok
    print(f"{name:18s} 名册ORCID={len(reg_orcids)} 作者ORCID={sorted(author_orcids) or '-'} 雇主={sorted(employers) or '-'} {'✓ORCID' if ok else ''}")
print(f"\nORCID 直接对上：{hit_orcid}/{len(pairs)}")
