from citation_agent.judgment.metrics import (
    confusion_matrix,
    label_accuracy,
    macro_f1,
    per_class_results,
)


def test_per_class_and_macro_f1():
    gold = ["x", "x", "y", "y"]
    pred = ["x", "y", "y", "y"]
    results = per_class_results(gold, pred, ["x", "y"])
    by_label = {r.label: r for r in results}

    assert by_label["x"].precision == 1.0
    assert by_label["x"].recall == 0.5
    assert abs(by_label["x"].f1 - 2 / 3) < 1e-9

    assert abs(by_label["y"].precision - 2 / 3) < 1e-9
    assert by_label["y"].recall == 1.0
    assert abs(by_label["y"].f1 - 0.8) < 1e-9

    assert abs(macro_f1(results) - (2 / 3 + 0.8) / 2) < 1e-9


def test_macro_f1_skips_unsupported_class():
    gold = ["x", "x"]
    pred = ["x", "y"]
    results = per_class_results(gold, pred, ["x", "y"])
    # y 的 support=0，默认不计入 macro
    assert abs(macro_f1(results) - (2 / 3)) < 1e-9
    assert abs(macro_f1(results, only_supported=False) - (2 / 3) / 2) < 1e-9


def test_confusion_matrix_and_accuracy():
    gold = ["a", "a", "b"]
    pred = ["a", "b", "b"]
    matrix = confusion_matrix(gold, pred, ["a", "b"])
    assert matrix["a"]["a"] == 1
    assert matrix["a"]["b"] == 1
    assert matrix["b"]["b"] == 1
    assert abs(label_accuracy(gold, pred) - 2 / 3) < 1e-9
