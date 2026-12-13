"""给 authors.csv 里缺行的文献按题名反查 Crossref，补上作者表。

只补"整行缺失"的条目；已有作者的行一律不动。题名相似度不到 0.85 视为没查准，
宁可不写，也不把别人的作者表按到这篇上。
"""

from __future__ import annotations

import csv
import difflib
import re
import shutil
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
CITLIST = ROOT / "examples" / "manual" / "citlist"
DOWNLOADS = CITLIST / "downloads.csv"
AUTHORS = CITLIST / "authors.csv"
UA = {"User-Agent": "citation-agent/0.1 (mailto:student@sjtu.edu.cn)"}
USABLE = {"ok", "manual_ok"}
THRESHOLD = 0.85


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", text.lower()).strip()


def crossref_authors(title: str) -> tuple[list[str], str]:
    resp = requests.get(
        "https://api.crossref.org/works",
        params={"query.bibliographic": title, "rows": 3},
        headers=UA,
        timeout=40,
    )
    resp.raise_for_status()
    best: tuple[float, list[str], str] = (0.0, [], "")
    for item in resp.json()["message"]["items"]:
        cand = (item.get("title") or [""])[0]
        score = difflib.SequenceMatcher(None, norm(title), norm(cand)).ratio()
        names = [
            f"{a.get('given', '')} {a.get('family', '')}".strip()
            for a in item.get("author", [])
        ]
        names = [n for n in names if n]
        if names and score > best[0]:
            best = (score, names, item.get("DOI", ""))
    return best[1], f"{best[0]:.3f} {best[2]}"


def main() -> None:
    shutil.copyfile(AUTHORS, AUTHORS.with_name("authors.bak3.csv"))
    with AUTHORS.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    known = {(r["rep"], r["idx"]) for r in rows}

    todo = []
    for row in csv.DictReader(DOWNLOADS.open(encoding="utf-8-sig")):
        if row.get("status") not in USABLE:
            continue
        key = (row["rep"], row["idx"])
        if key in known:
            continue
        if str(row["idx"]) == "0":
            continue  # 代表作本身的 PDF 不是引用文献，不补作者表
        todo.append(row)
    print(f"缺作者行 {len(todo)} 篇")

    added = 0
    for row in todo:
        title = row.get("title", "")
        try:
            names, detail = crossref_authors(title)
        except Exception as exc:  # noqa: BLE001
            print(f"- {row['rep']}-{row['idx']}: 查询失败 {type(exc).__name__}")
            continue
        if not names:
            print(f"- {row['rep']}-{row['idx']}: 未命中（{detail}）")
            continue
        if float(detail.split()[0]) < THRESHOLD:
            # 相似度不够就是另一篇论文，宁可留空标 unverified，也不按错作者表
            print(f"- {row['rep']}-{row['idx']}: 相似度不足（{detail}），跳过")
            continue
        rows.append(
            {
                "rep": row["rep"],
                "idx": row["idx"],
                "title": title,
                "authors": ";".join(names),
                "authors_from": "crossref_metadata",
            }
        )
        added += 1
        print(f"+ {row['rep']}-{row['idx']}: {len(names)} 位作者（相似度 {detail}）")
        time.sleep(1.0)

    with AUTHORS.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(f"补入 {added} 行")


if __name__ == "__main__":
    main()