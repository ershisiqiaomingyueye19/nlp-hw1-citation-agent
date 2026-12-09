"""判定质量指标：每类 P/R/F1、macro-F1、混淆矩阵。

只依赖标准库，便于在离线环境下直接对 100 条标注集评测。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Sequence


@dataclass
class ClassResult:
    label: str
    precision: float
    recall: float
    f1: float
    support: int
    predicted: int

    def to_dict(self) -> dict[str, float | int | str]:
        return {
            "label": self.label,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
            "support": self.support,
            "predicted": self.predicted,
        }


def _safe_div(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def confusion_matrix(
    gold: Sequence[str],
    pred: Sequence[str],
    labels: Sequence[str],
) -> dict[str, dict[str, int]]:
    """行=金标，列=预测。"""
    if len(gold) != len(pred):
        raise ValueError("gold 与 pred 长度不一致")
    matrix = {g: {p: 0 for p in labels} for g in labels}
    for g, p in zip(gold, pred):
        if g not in matrix:
            matrix[g] = {label: 0 for label in labels}
        if p not in matrix[g]:
            matrix[g][p] = 0
        matrix[g][p] += 1
    return matrix


def per_class_results(
    gold: Sequence[str],
    pred: Sequence[str],
    labels: Sequence[str],
) -> list[ClassResult]:
    if len(gold) != len(pred):
        raise ValueError("gold 与 pred 长度不一致")
    gold_counter = Counter(gold)
    pred_counter = Counter(pred)
    results: list[ClassResult] = []
    for label in labels:
        tp = sum(1 for g, p in zip(gold, pred) if g == label and p == label)
        support = gold_counter.get(label, 0)
        predicted = pred_counter.get(label, 0)
        precision = _safe_div(tp, predicted)
        recall = _safe_div(tp, support)
        f1 = _safe_div(2 * precision * recall, precision + recall)
        results.append(ClassResult(label, precision, recall, f1, support, predicted))
    return results


def macro_f1(results: Sequence[ClassResult], *, only_supported: bool = True) -> float:
    """macro-F1：默认只在金标出现过的类别上平均，避免空类稀释。"""
    values = [r.f1 for r in results if (r.support > 0 or not only_supported)]
    return _safe_div(sum(values), len(values))


def label_accuracy(gold_labels: Sequence[str], pred_labels: Sequence[str]) -> float:
    if len(gold_labels) != len(pred_labels):
        raise ValueError("gold 与 pred 长度不一致")
    if not gold_labels:
        return 0.0
    correct = sum(1 for g, p in zip(gold_labels, pred_labels) if g == p)
    return correct / len(gold_labels)


def bootstrap_ci(
    gold: Sequence[str],
    pred: Sequence[str],
    labels: Sequence[str],
    *,
    n_boot: int = 1000,
    alpha: float = 0.05,
    seed: int = 42,
) -> tuple[float, float]:
    """macro-F1 的 bootstrap 百分位置信区间（默认 95%）。"""
    import random

    if len(gold) != len(pred):
        raise ValueError("gold 与 pred 长度不一致")
    if not gold:
        return 0.0, 0.0
    rng = random.Random(seed)
    values: list[float] = []
    size = len(gold)
    for _ in range(n_boot):
        idx = [rng.randrange(size) for _ in range(size)]
        sample_gold = [gold[i] for i in idx]
        sample_pred = [pred[i] for i in idx]
        values.append(macro_f1(per_class_results(sample_gold, sample_pred, labels)))
    values.sort()
    low = values[int((alpha / 2) * n_boot)]
    high = values[min(n_boot - 1, int((1 - alpha / 2) * n_boot))]
    return low, high
