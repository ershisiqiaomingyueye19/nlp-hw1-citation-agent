"""扩标条目的原文回查：确认 W 系列句子的 context 真的出现在对应来源的解析结果里。

解析缓存按 data/fulltext/parsed/p-<version>-<hash>.json 存放，hash 对应来源 id。
只做一件事：报告每条新增标注能否在该来源的解析正文里逐字（折叠空白后）找到。
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path("D:/homework/自然语言处理/assignment1-citation-agent")
PARSED = ROOT / "data/fulltext/parsed"
OUT = ROOT / "examples/eval/expand/quote_check_round2.json"


def fold(text: str) -> str:
    text = re.sub(r"-\s+", "", text)
    return re.sub(r"\s+", "", text).lower()


def main() -> None:
    cands = [
        json.loads(l)
        for l in (ROOT / "examples/eval/expand/candidates_round2.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    labels = json.loads((ROOT / "examples/eval/expand/labels_round2.json").read_text(encoding="utf-8"))
    cache: dict[str, str] = {}
    results = []
    # 解析缓存按内容哈希命名，只能读 source_id 字段建索引
    index: dict[str, str] = {}
    for path in PARSED.glob("*.json"):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 - 坏缓存跳过
            continue
        sid = payload.get("source_id")
        if sid:
            index[sid] = payload.get("text") or ""
    for row in cands:
        if row["id"] not in labels:
            continue
        sid = row["source_id"]
        if sid not in cache:
            cache[sid] = fold(index.get(sid, ""))
        found_sentence = fold(row["sentence"]) in cache[sid]
        results.append({"id": row["id"], "source_id": row["source_id"], "sentence_in_parsed": found_sentence})
    ok = sum(1 for r in results if r["sentence_in_parsed"])
    OUT.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"回查 {len(results)} 条，在解析正文中逐字命中 {ok} 条，未命中 {len(results) - ok} 条 -> {OUT}")
    for r in results:
        if not r["sentence_in_parsed"]:
            print("  未命中:", r["id"], r["source_id"])


if __name__ == "__main__":
    main()
