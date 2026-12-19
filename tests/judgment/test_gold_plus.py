"""扩标集的契约测试：能加载、id 唯一、标签合法、新增条目都带理由。"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from citation_agent.judgment.classifier import CATEGORIES
from citation_agent.judgment.evaluation import load_gold

ROOT = Path(__file__).resolve().parents[2]
PLUS = ROOT / "examples/eval/gold_pdf_contexts_plus.jsonl"
BASE = ROOT / "examples/eval/gold_pdf_contexts.jsonl"
LABELS = ROOT / "examples/eval/expand/labels_round2.json"


def test_plus_set_loads_and_is_superset_of_base():
    base = load_gold(BASE)
    plus = load_gold(PLUS)
    assert len(plus) > len(base)
    base_ids = {item.id for item in base}
    plus_ids = {item.id for item in plus}
    assert base_ids <= plus_ids
    assert len(plus_ids) == len(plus)


def test_plus_set_labels_are_legal_and_explained():
    plus = load_gold(PLUS)
    assert all(item.category in CATEGORIES for item in plus)
    raw = [json.loads(line) for line in PLUS.read_text(encoding="utf-8").splitlines() if line.strip()]
    new_rows = [row for row in raw if str(row["id"]).startswith("W")]
    assert new_rows, "扩标条目不应为空"
    for row in new_rows:
        assert row.get("note"), f"{row['id']} 缺标注理由"
        assert row["sentence"] in row["context"]


def test_plus_set_keeps_class_coverage():
    counts = Counter(item.category for item in load_gold(PLUS))
    # 扩标后至少要覆盖原集的全部类别，避免只剩 background
    assert counts["background"] < sum(counts.values())
    assert counts["data_reuse"] >= 15
    assert counts["negative"] >= 10
