"""在被引候选文献里筛出“引用者本人是高影响力学者”的条目。

动机：现有 45 篇语料是按下标顺序取的，作者全是无名团队，导致“高影响力学者引用”
这一维度在报告里永远是 0。按作业口径，改由名单反查：先把 499 条候选的作者全取到，
再与头衔注册表（图灵奖/ACL Fellow/AAAI Fellow/中科院院士/外籍院士/诺奖）比对，
只把命中的文献纳入语料。

用法：
    py scripts/screen_citers.py
输出：
    examples/manual/citlist/notable_citers.csv
"""

from __future__ import annotations

import csv
import json
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CANDIDATES = ROOT / "examples" / "manual" / "citlist" / "candidates.csv"
DOWNLOADS = ROOT / "examples" / "manual" / "citlist" / "downloads.csv"
REGISTRY = ROOT / "examples" / "identity" / "titles_registry_production.json"
OUT = ROOT / "examples" / "manual" / "citlist" / "notable_citers.csv"
CACHE = ROOT / "examples" / "manual" / "citlist" / "candidate_authors.json"

S2 = "https://api.semanticscholar.org/graph/v1/paper/batch"
FIELDS = "title,year,venue,authors,externalIds"


def _post(ids: list[str]) -> list[dict]:
    body = json.dumps({"ids": ids}).encode("utf-8")
    req = urllib.request.Request(
        f"{S2}?fields={FIELDS}",
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "citation-agent/0.1"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def _norm(name: str) -> str:
    return " ".join(name.replace(".", " ").split()).lower()


def main() -> int:
    rows = list(csv.DictReader(CANDIDATES.open(encoding="utf-8-sig")))
    # candidates.csv 没有 idx 列：idx 是各代表作内部的 1-based 序号，
    # 与 downloads.csv / authors.csv 的 idx 对齐（已用 chemdfm 前 8 条核对）。
    counters: dict[str, int] = {}
    for row in rows:
        counters[row["rep"]] = counters.get(row["rep"], 0) + 1
        row["idx"] = str(counters[row["rep"]])

    downloaded = set()
    if DOWNLOADS.exists():
        for row in csv.DictReader(DOWNLOADS.open(encoding="utf-8-sig")):
            downloaded.add((row.get("rep", ""), str(row.get("idx", ""))))

    wanted: list[tuple[dict, str]] = []
    for row in rows:
        if row.get("doi"):
            wanted.append((row, f"DOI:{row['doi']}"))
        elif row.get("arxiv"):
            wanted.append((row, f"ARXIV:{row['arxiv']}"))

    cache: dict[str, dict] = {}
    if CACHE.exists():
        cache = json.loads(CACHE.read_text(encoding="utf-8"))

    todo = [pid for _, pid in wanted if pid not in cache]
    # 无 key 的 S2 对 batch 限流较紧：小批 + 长退避，避免整轮跑挂
    for start in range(0, len(todo), 100):
        chunk = todo[start : start + 100]
        got = None
        for attempt in range(6):
            try:
                got = _post(chunk)
                break
            except Exception as exc:  # 429 退避
                wait = 10 * (attempt + 1)
                print(f"  batch 失败（{exc}），{wait}s 后重试")
                time.sleep(wait)
        if got is None:
            print(f"  跳过 {len(chunk)} 条（持续限流）")
            continue
        for pid, item in zip(chunk, got):
            cache[pid] = item or {}
        time.sleep(5)
    CACHE.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")

    registry: dict[str, list[dict]] = {}
    for record in json.loads(REGISTRY.read_text(encoding="utf-8"))["people"]:
        for alias in record.get("names", []):
            registry.setdefault(_norm(str(alias)), []).append(record)

    hits: list[dict] = []
    for row, pid in wanted:
        item = cache.get(pid) or {}
        authors = [a.get("name", "") for a in item.get("authors") or []]
        for position, name in enumerate(authors):
            for record in registry.get(_norm(name), []):
                hits.append(
                    {
                        "rep": row["rep"],
                        "idx": row["idx"],
                        "title": row["title"],
                        "year": row["year"],
                        "position": position,
                        "n_authors": len(authors),
                        "citer": name,
                        "title_hit": record.get("title", ""),
                        "source": record.get("source", ""),
                        "url": record.get("url", ""),
                        "already_downloaded": "yes" if (row["rep"], str(row["idx"])) in downloaded else "",
                        "pdfUrl": row.get("pdfUrl", ""),
                        "doi": row.get("doi", ""),
                        "arxiv": row.get("arxiv", ""),
                    }
                )

    # 同一篇论文同一人只留一条（多份头衔合并成一列）
    merged: dict[tuple[str, str, str], dict] = {}
    for hit in hits:
        key = (hit["rep"], hit["idx"], hit["citer"])
        if key in merged:
            merged[key]["title_hit"] += f"；{hit['title_hit']}"
            continue
        merged[key] = hit

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(next(iter(merged.values())).keys()))
        writer.writeheader()
        writer.writerows(sorted(merged.values(), key=lambda h: (h["rep"], int(h["idx"] or 0))))

    print(f"候选 {len(wanted)} 条，命中 {len(merged)} 条（涉及 {len({(h['rep'], h['idx']) for h in merged.values()})} 篇文献）")
    for rep in ("lgesql", "websrc", "chemdfm"):
        subset = [h for h in merged.values() if h["rep"] == rep]
        print(f"  {rep}: {len(subset)} 条")
    print("已下载的命中条目：", sum(1 for h in merged.values() if h["already_downloaded"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())