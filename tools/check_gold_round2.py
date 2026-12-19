"""拿关键词基线跑一遍新增条目，把与我标签不一致的挑出来复核。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from citation_agent.judgment.classifier import classify  # noqa: E402
from citation_agent.judgment.evaluation import build_bundle, load_gold  # noqa: E402

PLUS = ROOT / "examples/eval/gold_pdf_contexts_plus.jsonl"


def main() -> None:
    items = [it for it in load_gold(PLUS) if it.id.startswith("W")]
    agree = 0
    diffs = []
    for item in items:
        verdict = classify(build_bundle(item))
        hit = verdict.category == item.category
        agree += hit
        if not hit:
            diffs.append((item.id, item.category, verdict.category, item.sentence[:120]))
    print(f"新增 {len(items)} 条，基线一致 {agree} 条，不一致 {len(diffs)} 条")
    for d in diffs:
        print(f"  {d[0]} 金标={d[1]} 基线={d[2]} :: {d[3]}")


if __name__ == "__main__":
    main()
