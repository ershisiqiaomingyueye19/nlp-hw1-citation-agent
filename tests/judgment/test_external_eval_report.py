from __future__ import annotations

import json

from citation_agent.judgment.evaluation import (
    evaluate,
    load_external,
    write_external_evaluations,
)


def test_load_external_scicite_maps_data_cue_and_writes_separate_report(tmp_path):
    path = tmp_path / "scicite_dev.jsonl"
    rows = [
        {
            "id": "1",
            "string": "We evaluate on the dataset released by Smith et al.",
            "sectionName": "Experiments",
            "intent": "method",
        },
        {
            "id": "2",
            "string": "Our model follows the architecture of Smith et al.",
            "sectionName": "Method",
            "intent": "method",
        },
        {
            "id": "3",
            "string": "This task was introduced by Smith et al.",
            "sectionName": "Introduction",
            "intent": "background",
        },
    ]
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    items = load_external(path, "scicite")
    assert len(items) == 3
    assert [item.category for item in items] == ["data_reuse", "method_adopt", "background"]
    assert items[0].section_title == "Experiments"

    result = evaluate(items, None, dataset="scicite")
    assert result["dataset"] == "scicite"
    assert result["n"] == 3
    assert any(row["support"] > 0 for row in result["per_class"])

    out = write_external_evaluations({"scicite": result}, tmp_path / "out")
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["datasets"]["scicite"]["n"] == 3
    assert "note" in payload
