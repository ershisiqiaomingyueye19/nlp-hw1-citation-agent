"""代表作打分与权重扰动稳定性检验。

score = log(1+被引) + 0.8·末位/通讯 + 0.5·首位 + 0.5·venue 等级 + 0.4·方向匹配 − 0.6·是否综述
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product

from ..schemas import PaperRecord, RepresentativePaper

DEFAULT_WEIGHTS: dict[str, float] = {
    "citations": 1.0,
    "last_author": 0.8,
    "first_author": 0.5,
    "venue": 0.5,
    "focus": 0.4,
    "review": -0.6,
}


@dataclass
class WeightScenario:
    name: str
    weights: dict[str, float]


def _components(paper: PaperRecord) -> dict[str, float]:
    return {
        "citations": math.log1p(max(0, paper.citation_count)),
        "last_author": 1.0 if paper.author_position == "last" else 0.0,
        "first_author": 1.0 if paper.author_position == "first" else 0.0,
        "venue": float(paper.venue_tier),
        "focus": float(paper.focus_match),
        "review": 1.0 if paper.is_review else 0.0,
    }


def score_paper(paper: PaperRecord, weights: dict[str, float] | None = None) -> tuple[float, dict[str, float]]:
    weights = weights or DEFAULT_WEIGHTS
    components = _components(paper)
    total = sum(weights[key] * value for key, value in components.items())
    return total, {key: round(value, 4) for key, value in components.items()}


def _scenarios(base: dict[str, float], perturbation: float, count: int) -> list[WeightScenario]:
    """确定性扰动：基准 + 每个权重 ±perturbation，循环补足到 count 个。"""
    scenarios = [WeightScenario("base", dict(base))]
    for key in base:
        for sign in (1.0, -1.0):
            weights = dict(base)
            weights[key] = base[key] * (1.0 + sign * perturbation)
            scenarios.append(WeightScenario(f"{key}{'+' if sign > 0 else '-'}", weights))
    # 两两组合补足，仍保持确定性
    keys = list(base)
    for left, right in product(keys, keys):
        if len(scenarios) >= count:
            break
        if left >= right:
            continue
        weights = dict(base)
        weights[left] *= 1.0 + perturbation
        weights[right] *= 1.0 - perturbation
        scenarios.append(WeightScenario(f"{left}+/{right}-", weights))
    return scenarios[:count]


def _rank(paper: PaperRecord, weights: dict[str, float]) -> float:
    return score_paper(paper, weights)[0]


def select_representatives(
    papers: list[PaperRecord],
    top_k: int = 3,
    perturbation: float = 0.2,
    scenarios: int = 7,
    stability_threshold: float = 0.66,
    weights: dict[str, float] | None = None,
) -> list[RepresentativePaper]:
    """返回带稳定性标记的代表作列表。

    - 每个扰动场景各取一次 top_k；
    - stability = 该论文进入 top_k 的场景比例；
    - 只有 stability >= 阈值且基准排序靠前的论文标记 selected。
    """
    if not papers:
        return []
    base_weights = weights or DEFAULT_WEIGHTS
    scenario_list = _scenarios(base_weights, perturbation, max(1, scenarios))
    counts: dict[str, int] = {p.paper_id: 0 for p in papers}
    for scenario in scenario_list:
        ranked = sorted(papers, key=lambda p: _rank(p, scenario.weights), reverse=True)[:top_k]
        for paper in ranked:
            counts[paper.paper_id] += 1

    base_order = sorted(papers, key=lambda p: _rank(p, base_weights), reverse=True)
    results: list[RepresentativePaper] = []
    for rank_index, paper in enumerate(base_order):
        score, components = score_paper(paper, base_weights)
        stability = counts[paper.paper_id] / len(scenario_list)
        selected = stability >= stability_threshold and rank_index < top_k
        results.append(
            RepresentativePaper(
                paper=paper,
                score=round(score, 4),
                components=components,
                stability=round(stability, 4),
                selected=selected,
            )
        )
    return results
