"""标题相似度的阈值化快速路径必须与精确计算给出同一个判定。"""

from __future__ import annotations

from citation_agent.utils.text import title_similarity, title_similarity_at_least

PAIRS = [
    ("Line Graph Neural Networks", "line graph neural networks"),
    ("Line Graph Neural Networks for Conversation", "Line Graph Neural Networks"),
    ("Multidimensional attention for dialogue", "Line Graph Neural Networks"),
    ("", "Line Graph Neural Networks"),
    ("ABCDE", "ABCDX"),
    ("a b c d e f g", "a b c d e f h"),
]


def test_gate_matches_exact_ratio_for_all_thresholds() -> None:
    for left, right in PAIRS:
        exact = title_similarity(left, right)
        for threshold in (0.5, 0.7, 0.85, 0.9, 0.99):
            assert title_similarity_at_least(left, right, threshold) == (exact >= threshold)


def test_gate_keeps_identical_title_and_empty_title() -> None:
    assert title_similarity_at_least("Same Title", "same title", 0.99)
    assert not title_similarity_at_least("", "Same Title", 0.5)


def test_gate_rejects_low_overlap_cheaply() -> None:
    # 长度上界就够不到阈值，函数应直接返回 False，不必进入精确比对
    assert not title_similarity_at_least("Graph Neural Network", "Reinforcement Learning Survey", 0.85)
