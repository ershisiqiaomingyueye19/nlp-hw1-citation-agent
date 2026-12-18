"""把第二轮人工核对后的标签并进评测集，生成扩标版 gold。

输入
    examples/eval/gold_pdf_contexts.jsonl        原有 46 条
    examples/eval/expand/candidates_round2.jsonl 抽出的语境（无标签）
    examples/eval/expand/labels_round2.json      逐条标签 + 理由
输出
    examples/eval/gold_pdf_contexts_plus.jsonl   46 + 保留条数
    examples/eval/expand/dropped_round2.json     本轮剔除的候选与原因

用法: python tools/merge_gold_round2.py
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "examples/eval/gold_pdf_contexts.jsonl"
CAND = ROOT / "examples/eval/expand/candidates_round2.jsonl"
LABELS = ROOT / "examples/eval/expand/labels_round2.json"
OUT = ROOT / "examples/eval/gold_pdf_contexts_plus.jsonl"
DROPPED = ROOT / "examples/eval/expand/dropped_round2.json"

# 不可判定的条目：句子里无法确认目标论文，或跨页断句
DROP_REASONS = {
    "W002": "并列引用 [43,5] 无法确认哪一个是目标论文，句子描述的是整类方法的局限",
    "W009": "跨页断句，句子主语被图表说明截断，读不出完整命题",
}


def main() -> None:
    gold = [json.loads(l) for l in GOLD.read_text(encoding="utf-8").splitlines() if l.strip()]
    cands = {r["id"]: r for r in (json.loads(l) for l in CAND.read_text(encoding="utf-8").splitlines() if l.strip())}
    labels = json.loads(LABELS.read_text(encoding="utf-8"))

    merged = list(gold)
    missing = [i for i in labels if i not in cands]
    if missing:
        raise SystemExit(f"标签里出现候选表没有的 id: {missing}")

    for wid in sorted(labels):
        row = cands[wid]
        lab = labels[wid]
        merged.append(
            {
                "id": wid,
                "page": row.get("page", 0),
                "section_title": row.get("section_title", ""),
                "context": row["context"],
                "sentence": row["sentence"],
                "object": lab["object"],
                "function": lab["function"],
                "stance": lab["stance"],
                "category": lab["category"],
                "note": lab["note"],
            }
        )

    with OUT.open("w", encoding="utf-8") as fh:
        for row in merged:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    dropped = [{"id": k, "reason": v} for k, v in DROP_REASONS.items() if k in cands]
    DROPPED.write_text(json.dumps(dropped, ensure_ascii=False, indent=2), encoding="utf-8")

    old = Counter(r["category"] for r in gold)
    new = Counter(r["category"] for r in merged[-len(labels):])
    print(f"原集 {len(gold)} 条 -> 合并 {len(merged)} 条（新增 {len(labels)}，剔除 {len(dropped)}）")
    print("原集类别:", dict(sorted(old.items())))
    print("新增类别:", dict(sorted(new.items())))
    print("合并类别:", dict(sorted(Counter(r['category'] for r in merged).items())))


if __name__ == "__main__":
    main()
