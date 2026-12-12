"""代表作打分与权重扰动稳定性检验。

score = log(1+被引) + 0.8·末位/通讯 + 0.5·首位 + 0.5·venue 等级 + 0.4·方向匹配 − 0.6·是否综述
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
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


def score_paper(
    paper: PaperRecord, weights: dict[str, float] | None = None
) -> tuple[float, dict[str, float]]:
    weights = weights or DEFAULT_WEIGHTS
    components = _components(paper)
    total = sum(weights[key] * value for key, value in components.items())
    return total, {key: round(value, 4) for key, value in components.items()}


def _scenarios(base: dict[str, float], perturbation: float, count: int) -> list[WeightScenario]:
    """确定性扰动：基准 + 每个权重 ±perturbation，循环补足到 count 个。"""
    scenarios = [WeightScenario("base", dict(base))]
    for key, value in base.items():
        for sign in (1.0, -1.0):
            weights = dict(base)
            weights[key] = value * (1.0 + sign * perturbation)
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


def fill_features(paper, options):
    def matches(text, terms):
        return any(re.search(r"\b" + re.escape(term) + r"\b", text, re.IGNORECASE) for term in terms)

    paper.venue_tier = float(matches(paper.venue, options.get("venue_terms", [])))
    paper.focus_match = float(matches(paper.title, options.get("focus_terms", [])))
    paper.is_review = paper.is_review or matches(paper.title, ["survey", "review", "meta-analysis"])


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


def select_across_sources(papers, config):
    """各库独立排名，同一论文不相加被引量。保留每次扰动的排名及分母。"""
    params = config.get("selection")
    weights = params["weights"]
    scenarios = _scenarios(weights, params["perturbation"], params["scenarios"])
    k = params["top_k"]
    rankings, by_source = {}, {}
    for source in ("OA", "S2"):
        candidates = [
            replace(p, citation_count=p.citation_counts[source])
            for p in papers
            if source in p.citation_counts
        ]
        if not candidates:
            continue
        candidates.sort(key=lambda p: p.dedup_key)
        orders = {}
        for scenario in scenarios:
            ranked = sorted(candidates, key=lambda p: -_rank(p, scenario.weights))
            orders[scenario.name] = [p.dedup_key for p in ranked]
        rankings[source] = orders
        by_source[source] = {
            p.dedup_key: sum(p.dedup_key in o[:k] for o in orders.values()) / len(orders) for p in candidates
        }
    primary = next(iter(rankings), None)
    reps = []
    index = {p.dedup_key: p for p in papers}
    for i, key in enumerate(rankings.get(primary, {}).get("base", [])):
        p = index[key]
        score, components = score_paper(p, weights)
        stability = min(group.get(key, 0.0) for group in by_source.values())
        selected = i < k and stability >= params["stability_threshold"]
        reps.append(RepresentativePaper(p, round(score, 4), components, round(stability, 4), selected))
    return reps, {
        "primary": primary,
        "confirmed": len(papers),
        "scored": {s: len(r) for s, r in by_source.items()},
        "weights": {s.name: s.weights for s in scenarios},
        "rankings": rankings,
        "stability_by_source": by_source,
        "selected": [r.paper.dedup_key for r in reps if r.selected],
        "top_k": k,
        "stability_threshold": params["stability_threshold"],
    }
