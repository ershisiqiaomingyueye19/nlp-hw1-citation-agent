"""代表作打分与权重扰动稳定性检验。

score = 被引项 + 0.5·通讯 + 0.5·首位 + 0.5·末位 + 0.5·venue 等级 + 0.4·方向匹配 − 0.2·是否综述

被引项有两种口径（selection.citations_mode）：
- ``log``：log1p(累计被引)，代表"长期影响力"，代表作评价里最常用的读法；
- ``log_per_year``：log1p(被引 / 发表年数)，抵消"老论文攒引用时间长"的偏置（FWCI 一类指标的思路）。

三种署名信号同权 0.5：一作与通讯都是 CS 的核心贡献位次，末位（通常是导师）在没有通讯标记时
按末位计；通讯与末位互斥，避免同一位作者拿两次信用。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from datetime import date
from itertools import product

from ..schemas import PaperRecord, RepresentativePaper

DEFAULT_WEIGHTS: dict[str, float] = {
    "citations": 1.0,
    "corresponding": 0.5,
    "last_author": 0.5,
    "first_author": 0.5,
    "venue": 0.5,
    "focus": 0.4,
    "review": -0.2,
}

CITATION_MODES = ("log", "log_per_year")

# 分项的中文名：报告与看板共用一份，避免两处各写一套。
COMPONENT_LABEL = {
    "citations": "被引",
    "corresponding": "通讯作者",
    "last_author": "末位作者",
    "first_author": "首位作者",
    "venue": "会议/期刊",
    "focus": "方向匹配",
    "review": "综述降权",
}


@dataclass
class WeightScenario:
    name: str
    weights: dict[str, float]


def _reference_year() -> int:
    return date.today().year


def _citation_term(paper: PaperRecord, mode: str, ref_year: int | None = None) -> float:
    count = max(0, paper.citation_count)
    if mode == "log_per_year":
        ref = ref_year or _reference_year()
        # 当年论文按 1 年算，避免除以 0 把新论文抬到无穷大。
        age = max(1, ref - int(paper.year or ref) + 1)
        return math.log1p(count / age)
    return math.log1p(count)


def _components(
    paper: PaperRecord, mode: str = "log", ref_year: int | None = None
) -> dict[str, float]:
    corresponding = 1.0 if getattr(paper, "is_corresponding", False) else 0.0
    return {
        "citations": _citation_term(paper, mode, ref_year),
        "corresponding": corresponding,
        "last_author": 1.0 if paper.author_position == "last" and not corresponding else 0.0,
        "first_author": 1.0 if paper.author_position == "first" else 0.0,
        "venue": float(paper.venue_tier),
        "focus": float(paper.focus_match),
        "review": 1.0 if paper.is_review else 0.0,
    }


def score_paper(
    paper: PaperRecord,
    weights: dict[str, float] | None = None,
    mode: str = "log",
    ref_year: int | None = None,
) -> tuple[float, dict[str, float]]:
    weights = weights or DEFAULT_WEIGHTS
    components = _components(paper, mode, ref_year)
    total = sum(weights.get(key, 0.0) * value for key, value in components.items())
    return total, {key: round(value, 4) for key, value in components.items()}


def _scenarios(base: dict[str, float], perturbation: float, count: int) -> list[WeightScenario]:
    """确定性扰动：基准 + 每个权重 ±perturbation，循环补足到 count 个。"""
    scenarios = [WeightScenario("base", dict(base))]
    for key, value in base.items():
        for sign in (1.0, -1.0):
            weights = dict(base)
            if value == 0:
                # 零权重扰动不出有意义的对比，改成给该分量一个小正值，模拟"这个信号也算一点分"。
                weights[key] = 0.1 if sign > 0 else 0.0
            else:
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


def _rank(
    paper: PaperRecord,
    weights: dict[str, float],
    mode: str = "log",
    ref_year: int | None = None,
) -> float:
    return score_paper(paper, weights, mode, ref_year)[0]


def fill_features(paper, options):
    def matches(text, terms):
        return any(re.search(r"\b" + re.escape(term) + r"\b", text, re.IGNORECASE) for term in terms)

    # venue 分两档：一级（本领域顶会顶刊）1.0，二级（同领域但影响力次一档/Findings 类）0.5。
    # 二级词先判：Findings of ACL 这类题名里也含 ACL，若先判一级会直接给到 1.0。
    if options.get("venue_terms_secondary") and matches(paper.venue, options["venue_terms_secondary"]):
        paper.venue_tier = 0.5
    elif matches(paper.venue, options.get("venue_terms", [])):
        paper.venue_tier = 1.0
    else:
        paper.venue_tier = 0.0
    paper.focus_match = float(matches(paper.title, options.get("focus_terms", [])))
    paper.is_review = paper.is_review or matches(paper.title, ["survey", "review", "meta-analysis"])


def select_representatives(
    papers: list[PaperRecord],
    top_k: int = 3,
    perturbation: float = 0.2,
    scenarios: int = 7,
    stability_threshold: float = 0.66,
    weights: dict[str, float] | None = None,
    mode: str = "log",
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
        ranked = sorted(papers, key=lambda p: _rank(p, scenario.weights, mode), reverse=True)[:top_k]
        for paper in ranked:
            counts[paper.paper_id] += 1

    base_order = sorted(papers, key=lambda p: _rank(p, base_weights, mode), reverse=True)
    results: list[RepresentativePaper] = []
    for rank_index, paper in enumerate(base_order):
        score, components = score_paper(paper, base_weights, mode)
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


def _definition_sensitivity(candidates, weights, k, mode, ref_year):
    """同一批候选、只换被引口径时，top_k 集合与名次是否变化。

    权重扰动只能证明"权重稳"，证明不了"定义稳"；这里补上一次口径切换的对照。
    """
    alt = "log_per_year" if mode == "log" else "log"
    base_order = [p.dedup_key for p in sorted(candidates, key=lambda p: -_rank(p, weights, mode, ref_year))]
    alt_order = [p.dedup_key for p in sorted(candidates, key=lambda p: -_rank(p, weights, alt, ref_year))]
    base_set, alt_set = base_order[:k], alt_order[:k]
    return {
        "mode": mode,
        "alternate_mode": alt,
        "same_set": set(base_set) == set(alt_set),
        "base_top_k": base_set,
        "alternate_top_k": alt_set,
        "rank_changes": [
            {"key": key, "base": base_order.index(key) + 1, "alternate": alt_order.index(key) + 1}
            for key in alt_set or base_set
            if key in base_order and key in alt_order and base_order.index(key) != alt_order.index(key)
        ],
    }


def select_across_sources(papers, config):
    """各库独立排名，同一论文不相加被引量。保留每次扰动的排名及分母。"""
    params = config.get("selection")
    weights = params["weights"]
    mode = params.get("citations_mode", "log")
    if mode not in CITATION_MODES:
        raise ValueError(f"selection.citations_mode 只支持 {CITATION_MODES}，收到 {mode!r}")
    ref_year = params.get("citations_reference_year") or _reference_year()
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
            ranked = sorted(candidates, key=lambda p: -_rank(p, scenario.weights, mode, ref_year))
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
        score, components = score_paper(p, weights, mode, ref_year)
        stability = min(group.get(key, 0.0) for group in by_source.values())
        selected = i < k and stability >= params["stability_threshold"]
        reps.append(RepresentativePaper(p, round(score, 4), components, round(stability, 4), selected))
    primary_candidates = [
        replace(p, citation_count=p.citation_counts[primary]) for p in papers if primary in p.citation_counts
    ]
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
        "citations_mode": mode,
        "definition_sensitivity": _definition_sensitivity(
            primary_candidates, weights, k, mode, ref_year
        )
        if primary_candidates
        else None,
    }