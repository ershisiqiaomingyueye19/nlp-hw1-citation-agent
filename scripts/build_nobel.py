"""抓取诺贝尔奖官方 API，生成可回查的获奖者名单。

来源：https://api.nobelprize.org/2.1/laureates（官方开放数据，2026-12-12 实测 200）。
每条记录保留官方个人页 URL，供报告"引用者身份核验依据"直接回查。
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "examples" / "identity" / "nobel_laureates.json"
API = "https://api.nobelprize.org/2.1/laureates"


def fetch_all() -> list[dict]:
    records: list[dict] = []
    offset = 0
    while True:
        url = f"{API}?{urllib.parse.urlencode({'limit': 100, 'offset': offset})}"
        req = urllib.request.Request(url, headers={"User-Agent": "citation-agent/0.1"})
        data = json.load(urllib.request.urlopen(req, timeout=30))
        batch = data.get("laureates") or []
        if not batch:
            break
        records.extend(batch)
        offset += len(batch)
        if offset >= int((data.get("meta") or {}).get("count", 0)):
            break
    return records


def main() -> int:
    raw = fetch_all()
    people: list[dict] = []
    for item in raw:
        known = (item.get("knownName") or {}).get("en", "")
        full = (item.get("fullName") or {}).get("en", "")
        names = [n for n in (known, full) if n]
        if not names:
            continue
        for prize in item.get("nobelPrizes") or []:
            category = ((prize.get("category") or {}).get("en") or "").strip()
            year = str(prize.get("awardYear") or "")
            if not category or not year:
                continue
            people.append(
                {
                    "names": names,
                    "title": f"Nobel Prize in {category} {year}",
                    "source": "nobel",
                    "url": prize.get("nobelPrizeLink") or item.get("links", [{}])[0].get("href", ""),
                }
            )

    OUT.write_text(json.dumps(people, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"获奖记录 {len(people)} 条，覆盖 {len({tuple(p['names']) for p in people})} 人")
    cats: dict[str, int] = {}
    for p in people:
        key = p["title"].rsplit(" ", 1)[0]
        cats[key] = cats.get(key, 0) + 1
    for key, value in sorted(cats.items(), key=lambda kv: -kv[1]):
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())