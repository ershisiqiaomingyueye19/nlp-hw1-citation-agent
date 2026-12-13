"""把“引用者本人是知名学者”的候补文献补进人工语料。

为什么单独做：原有 45 篇是按下标顺序取的，作者全是无名团队，报告里“高影响力学者
引用”永远是 0。这里按名单反查补充一小组文献，与原语料并存、可分别统计，
不替换、不覆盖原有抽样，避免“挑好看的样本”。

校验：下载后必须 %PDF 开头、%%EOF 结尾且能读出页数，否则记 corrupt，不记 ok。
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import time
import urllib.request
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CITLIST = ROOT / "examples" / "manual" / "citlist"
FULLTEXT = ROOT / "examples" / "manual" / "fulltext"
NOTABLE = CITLIST / "notable_citers.csv"
DOWNLOADS = CITLIST / "downloads.csv"
AUTHORS = CITLIST / "authors.csv"
CACHE = CITLIST / "candidate_authors.json"


def slug(text: str, limit: int = 40) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return "-".join(words)[:limit].strip("-") or "paper"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 citation-agent/0.1"})
    with urllib.request.urlopen(req, timeout=90) as resp:
        return resp.read()


def healthy(raw: bytes) -> tuple[bool, int, str]:
    if not raw.startswith(b"%PDF"):
        return False, 0, "非 PDF 响应（可能被门户页拦截）"
    if b"%%EOF" not in raw[-2048:]:
        return False, 0, "缺少 %%EOF，文件被截断"
    tmp = FULLTEXT / "_probe.pdf"
    tmp.write_bytes(raw)
    try:
        pages = len(PdfReader(str(tmp)).pages)
    except Exception as exc:
        return False, 0, f"解析失败: {exc}"
    finally:
        tmp.unlink(missing_ok=True)
    if pages < 3:
        return False, pages, f"仅 {pages} 页，疑似摘要页"
    return True, pages, ""


def main() -> int:
    notable = list(csv.DictReader(NOTABLE.open(encoding="utf-8-sig")))
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}

    existing = list(csv.DictReader(DOWNLOADS.open(encoding="utf-8-sig")))
    done = {(row["rep"], str(row["idx"])) for row in existing if row.get("status") in {"ok", "manual_ok"}}
    fields = list(existing[0].keys())

    unique: dict[tuple[str, str], dict] = {}
    for row in notable:
        unique.setdefault((row["rep"], row["idx"]), row)

    downloaded = skipped = failed = 0
    for (rep, idx), row in sorted(unique.items()):
        if (rep, idx) in done:
            skipped += 1
            continue
        url = (row.get("pdfUrl") or "").strip()
        if not url:
            print(f"  跳过 {rep}-{idx}：无开放 PDF 链接")
            failed += 1
            continue
        try:
            raw = fetch(url)
        except Exception as exc:
            print(f"  失败 {rep}-{idx}：{exc}")
            failed += 1
            continue
        ok, pages, reason = healthy(raw)
        if not ok:
            print(f"  失败 {rep}-{idx}：{reason}")
            failed += 1
            continue

        filename = f"{rep}_{int(idx):02d}_{slug(row['title'])}.pdf"
        (FULLTEXT / filename).write_bytes(raw)
        existing.append(
            {
                "group": "NOTABLE",
                "rep": rep,
                "idx": idx,
                "title": row["title"],
                "year": row["year"],
                "venue": "",
                "doi": row.get("doi", ""),
                "pdfUrl": url,
                "status": "manual_ok",
                "bytes": str(len(raw)),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "note": f"引用者 {row['citer']}（{row['title_hit']}）；{pages} 页",
                "file": filename,
            }
        )
        downloaded += 1
        print(f"  下载 {rep}-{idx} → {filename}（{len(raw)//1024} KB，{pages} 页）")
        time.sleep(1.5)

    with DOWNLOADS.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(existing)

    # 作者侧表补录：作者名取自 S2 书目记录，标记来源，供身份核验用作者表锚点
    author_rows = list(csv.DictReader(AUTHORS.open(encoding="utf-8-sig")))
    known = {(r["rep"], str(r["idx"])) for r in author_rows}
    for (rep, idx), row in sorted(unique.items()):
        if (rep, idx) in known:
            continue
        pid = f"DOI:{row['doi']}" if row.get("doi") else f"ARXIV:{row['arxiv']}"
        item = cache.get(pid) or {}
        names = [a.get("name", "") for a in item.get("authors") or []]
        if not names:
            continue
        author_rows.append({"rep": rep, "idx": idx, "title": row["title"], "authors": ";".join(names)})

    with AUTHORS.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["rep", "idx", "title", "authors"])
        writer.writeheader()
        writer.writerows(author_rows)

    print(f"新增 {downloaded} 篇，跳过已下载 {skipped} 篇，失败 {failed} 篇")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())