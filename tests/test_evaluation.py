import json
from pathlib import Path

from citation_agent.judgment.evaluation import (
    evaluate,
    load_external,
    load_gold,
    run_ablations,
    write_evaluation,
)

REPO = Path(__file__).resolve().parents[1]
GOLD = REPO / "examples" / "eval" / "gold_labels.jsonl"


def test_gold_set_has_100_items_and_all_labels():
    gold = load_gold(GOLD)
    assert len(gold) == 100
    categories = {item.category for item in gold}
    assert {
        "method_adopt",
        "method_extend",
        "result_positive",
        "data_reuse",
        "comparison",
        "background",
        "negative",
        "unclear",
    } <= categories


def test_evaluate_heuristic_returns_metrics():
    gold = load_gold(GOLD)
    result = evaluate(gold, None)
    assert result["n"] == 100
    assert result["mode"] == "heuristic"
    assert 0.0 <= result["macro_f1"] <= 1.0
    assert set(result["label_accuracy"]) == {"object", "function", "stance"}
    assert len(result["per_class"]) == 8
    assert result["confusion_matrix"]
    assert "macro_f1_ci95" in result
    assert len(result["macro_f1_ci95"]) == 2
    # 关键词基线直接复制原句当短引，该指标不适用，避免用恒 1.0 冒充忠实度
    assert result["quote_fidelity"] is None
    # 错误列表只包含判错的样本
    assert all(err["gold_category"] != err["pred_category"] for err in result["errors"])


def test_ablations_cover_scaffold_and_window():
    gold = load_gold(GOLD)
    results = run_ablations(gold, None)
    assert set(results) == {"baseline", "no_section", "no_window"}
    for result in results.values():
        assert result["n"] == 100
        assert 0.0 <= result["macro_f1"] <= 1.0


def test_load_external_maps_scicite_labels(tmp_path):
    path = tmp_path / "scicite.jsonl"
    path.write_text(
        "\n".join([
            json.dumps({"id": "a", "text": "We use their method.", "label": "method"}),
            json.dumps({"id": "b", "text": "Prior work studies this.", "label": "background"}),
            json.dumps({"id": "c", "text": "Their results are strong.", "label": "result"}),
        ]),
        encoding="utf-8",
    )
    items = load_external(path, "scicite")
    assert [item.category for item in items] == ["method_adopt", "background", "result_positive"]
    assert items[0].labels["object"] == "method"


def test_load_external_reads_official_scicite_columns(tmp_path):
    """SciCite 官方 train.jsonl 的列名是 string/intent/sectionName，不是 text/label。"""
    path = tmp_path / "scicite_official.jsonl"
    path.write_text(
        "\n".join([
            json.dumps({
                "string": "We follow the schema graph of SST.",
                "intent": "method",
                "sectionName": "3 Approach",
            }),
            json.dumps({"string": "Schema linking was studied before.", "intent": "background"}),
        ]),
        encoding="utf-8",
    )
    items = load_external(path, "scicite")
    assert [item.category for item in items] == ["method_adopt", "background"]
    assert items[0].context == "We follow the schema graph of SST."
    assert items[0].section_title == "3 Approach"


def test_scicite_method_with_dataset_becomes_data_reuse(tmp_path):
    path = tmp_path / "scicite.jsonl"
    path.write_text(
        json.dumps({"id": "d", "text": "We train on their released dataset.", "label": "method"}),
        encoding="utf-8",
    )
    items = load_external(path, "scicite")
    assert items[0].category == "data_reuse"


def test_aclarc_compare_or_contrast_is_mapped(tmp_path):
    path = tmp_path / "aclarc.jsonl"
    path.write_text(
        json.dumps({"id": "x", "text": "Compared with prior work, ours is faster.", "label": "CompareOrContrast"}),
        encoding="utf-8",
    )
    items = load_external(path, "aclarc")
    assert items[0].category == "comparison"


def test_write_evaluation(tmp_path):
    gold = load_gold(GOLD)
    result = evaluate(gold, None)
    path = write_evaluation(result, tmp_path)
    assert path.exists()
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["n"] == 100
