"""核验某一轮"报到"的全文数量是否与磁盘一致（临时脚本，用完可删）。"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

root = Path("data/fulltext")
run_id = sys.argv[1] if len(sys.argv) > 1 else "live_1218_network_verify"

touched: set[str] = set()
success: set[str] = set()
status_counter: Counter[str] = Counter()
with (root / "attempts.jsonl").open(encoding="utf-8") as handle:
    for line in handle:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("run_id") != run_id:
            continue
        sid = row.get("source_id") or ""
        if not sid:
            continue
        touched.add(sid)
        status_counter[row.get("status", "")] += 1
        if row.get("status") == "fulltext":
            success.add(sid)

missing = []
total = 0
for sid in sorted(success):
    pdf = root / f"{sid}.pdf"
    xml = root / f"{sid}.xml"
    if not pdf.exists():
        missing.append(sid)
        continue
    total += pdf.stat().st_size
print(f"轮次 {run_id}")
print(f"触及来源 {len(touched)}，其中 status=fulltext {len(success)}，no_fulltext {status_counter.get('no_fulltext', 0)}")
print(f"PDF 缺文件 {len(missing)}，合计 {total / 1024 / 1024:.0f} MB")

titles: Counter[str] = Counter()
for sid in success:
    meta = root / "meta" / f"{sid}.json"
    if meta.is_file():
        data = json.loads(meta.read_text(encoding="utf-8"))
        title = (data.get("title") or "").strip().lower()
        if title:
            titles[title] += 1
print(f"有元数据 {sum(1 for sid in success if (root / 'meta' / f'{sid}.json').is_file())}，不重复题名 {len(titles)}")
dup = [t for t, n in titles.items() if n > 1]
print(f"重复题名 {len(dup)}")
small = [
    sid
    for sid in success
    if (root / f"{sid}.pdf").exists() and (root / f"{sid}.pdf").stat().st_size < 20 * 1024
]
print(f"小于 20KB 的 PDF {len(small)}")
