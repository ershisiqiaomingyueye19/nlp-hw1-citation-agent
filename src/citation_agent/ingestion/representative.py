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
from .sources import ranking_sources, source_policy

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

# 代表作的入选不按"取前几篇"，而是按一条打分曲线上的自然断点：
# 把候选按加权总分排序，只在"分数不低于最高分一半"的窗口里找相邻名次的最大落差，
# 落差达到最高分 5% 就视为断档，断点之前的一档即质量带；没有断档时取并列最高分。
BAND_WINDOW_SHARE = 0.5
BAND_MIN_GAP_SHARE = 0.05

# 界面可选的三种入选口径，都不预设篇数：
# score 是默认——只收"加权总分 ≥ 门槛"，默认门槛 6.0（依据见下），不填就用它；
# band 按分数曲线的自然断档定阈值（无自由参数，数据变了自己跟着变）；
# rank 给"就要前几名"的场景用，默认前 5，仍叠加稳定率门槛。
# 6.0 的来历：2026-12-17 线上跑出的分数曲线，第 4 名 6.3904 与第 5 名 5.9106 之间
# 是最大断档（0.4798），门槛落在两者之间即恰好圈住同一档，故 band 与 score 互为校验。
CUTOFF_MODES = ("band", "score", "rank")
DEFAULT_CUTOFF = "score"
DEFAULT_SCORE_FLOOR = 6.0
DEFAULT_MAX_RANK = 5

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


def band_keys(
    score_map: dict[str, float],
    window_share: float = BAND_WINDOW_SHARE,
    min_gap_share: float = BAND_MIN_GAP_SHARE,
) -> tuple[set[str], dict]:
    """按分数曲线的自然断点划出"质量带"，返回带内键与断点诊断。

    做法：降序排列，只在分数 ≥ 最高分 × window_share 的窗口内找相邻名次的最大落差；
    落差 ≥ 最高分 × min_gap_share 才算断档，断点（含）之前为一档。
    没有断档时退化为"并列最高分"，不再人为截断篇数。
    """
    ordered = sorted(score_map.items(), key=lambda kv: (-kv[1], kv[0]))
    if not ordered:
        return set(), {"size": 0, "gap": 0.0, "top": 0.0, "cut": False}
    top = ordered[0][1]
    if top <= 0:
        return {ordered[0][0]}, {"size": 1, "gap": 0.0, "top": round(top, 4), "cut": False}
    window = [kv for kv in ordered if kv[1] >= window_share * top] or ordered[:1]
    best_gap, cut_at = 0.0, 0
    for i in range(len(window) - 1):
        gap = window[i][1] - window[i + 1][1]
        if gap > best_gap + 1e-12:
            best_gap, cut_at = gap, i
    if best_gap >= min_gap_share * top:
        keys = {key for key, _ in window[: cut_at + 1]}
        return keys, {
            "size": len(keys),
            "gap": round(best_gap, 4),
            "top": round(top, 4),
            "cut": True,
            "neighbour": round(window[cut_at + 1][1], 4),
        }
    keys = {key for key, value in ordered if abs(value - top) <= 1e-9}
    return keys, {"size": len(keys), "gap": round(best_gap, 4), "top": round(top, 4), "cut": False}


def cut_text(diag: dict) -> str:
    """把断点诊断写成人话：哪个库、第几名差了多少。"""
    parts = []
    for source, info in (diag or {}).items():
        if not info:
            continue
        if info.get("cutoff") == "score":
            parts.append(f"{source} 门槛 {info.get('score_floor')} 分，达标 {info.get('size')} 篇")
            continue
        if info.get("cutoff") == "rank":
            parts.append(f"{source} 取前 {info.get('max_rank')} 名")
            continue
        if not info.get("cut"):
            parts.append(f"{source} 无自然断点，取并列最高分 {info.get('top')}")
            continue
        size = int(info.get("size") or 0)
        gap = float(info.get("gap") or 0)
        parts.append(f"{source} 第 {size} 名与第 {size + 1} 名相差 {round(gap, 4)}")
    return "；".join(parts) or "无断点信息"


def _rule(
    cutoff: str,
    window_share: float = BAND_WINDOW_SHARE,
    min_gap_share: float = BAND_MIN_GAP_SHARE,
    score_floor: float = DEFAULT_SCORE_FLOOR,
    max_rank: int = DEFAULT_MAX_RANK,
) -> dict:
    """把界面上的三种选法收敛成一条规则，后续逐场景套用同一规则算稳定率。"""
    if cutoff not in CUTOFF_MODES:
        raise ValueError(f"selection.cutoff 只支持 {CUTOFF_MODES}，收到 {cutoff!r}")
    return {
        "cutoff": cutoff,
        "window_share": float(window_share),
        "min_gap_share": float(min_gap_share),
        "score_floor": float(score_floor),
        "max_rank": int(max_rank),
    }


def _included(score_map: dict[str, float], rule: dict) -> tuple[set[str], dict]:
    """按规则给出"这一场景下的入选集合"与诊断信息。"""
    cutoff = rule["cutoff"]
    if cutoff == "score":
        floor = rule["score_floor"]
        keys = {key for key, value in score_map.items() if value >= floor}
        return keys, {"cutoff": "score", "score_floor": round(floor, 4), "size": len(keys)}
    if cutoff == "rank":
        limit = max(1, rule["max_rank"])
        ordered = sorted(score_map.items(), key=lambda kv: (-kv[1], kv[0]))
        keys = {key for key, _ in ordered[:limit]}
        return keys, {"cutoff": "rank", "max_rank": limit, "size": len(keys)}
    keys, diag = band_keys(score_map, rule["window_share"], rule["min_gap_share"])
    return keys, {"cutoff": "band", **diag}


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
    perturbation: float = 0.2,
    scenarios: int = 7,
    stability_threshold: float = 0.66,
    weights: dict[str, float] | None = None,
    mode: str = "log",
    window_share: float = BAND_WINDOW_SHARE,
    min_gap_share: float = BAND_MIN_GAP_SHARE,
    cutoff: str = DEFAULT_CUTOFF,
    score_floor: float = DEFAULT_SCORE_FLOOR,
    max_rank: int = DEFAULT_MAX_RANK,
) -> list[RepresentativePaper]:
    """返回带稳定性标记的代表作列表，入选由打分标准决定，篇数不预设。

    入选口径 `cutoff` 三选一（界面可选，默认 score）：
    - score：分数 ≥ ``score_floor``（默认 6.0，不填门槛就用它）；
    - band：每个扰动场景各划一次质量带（分数曲线的自然断点，无自由参数）；
    - rank：名次 ≤ ``max_rank``。
    stability = 该论文在每个扰动场景下仍满足同一口径的比例；
    selected = 基准口径内且 stability ≥ 阈值。
    """
    if not papers:
        return []
    base_weights = weights or DEFAULT_WEIGHTS
    scenario_list = _scenarios(base_weights, perturbation, max(1, scenarios))
    counts: dict[str, int] = {p.paper_id: 0 for p in papers}
    rule = _rule(cutoff, window_share, min_gap_share, score_floor, max_rank)
    for scenario in scenario_list:
        scores = {p.paper_id: _rank(p, scenario.weights, mode) for p in papers}
        keys, _diag = _included(scores, rule)
        for key in keys:
            counts[key] += 1

    base_scores = {p.paper_id: _rank(p, base_weights, mode) for p in papers}
    base_keys, _base_diag = _included(base_scores, rule)
    base_order = sorted(papers, key=lambda p: (-base_scores[p.paper_id], p.paper_id))
    results: list[RepresentativePaper] = []
    for paper in base_order:
        score, components = score_paper(paper, base_weights, mode)
        stability = counts[paper.paper_id] / len(scenario_list)
        selected = paper.paper_id in base_keys and stability >= stability_threshold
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


def _definition_sensitivity(candidates, weights, mode, ref_year, window_share, min_gap_share):
    """同一批候选、只换被引口径时，质量带集合与名次是否变化。

    权重扰动只能证明"权重稳"，证明不了"定义稳"；这里补上一次口径切换的对照。
    """
    alt = "log_per_year" if mode == "log" else "log"
    base_scores = {p.dedup_key: _rank(p, weights, mode, ref_year) for p in candidates}
    alt_scores = {p.dedup_key: _rank(p, weights, alt, ref_year) for p in candidates}
    base_order = [k for k, _ in sorted(base_scores.items(), key=lambda kv: (-kv[1], kv[0]))]
    alt_order = [k for k, _ in sorted(alt_scores.items(), key=lambda kv: (-kv[1], kv[0]))]
    base_set, _ = band_keys(base_scores, window_share, min_gap_share)
    alt_set, _ = band_keys(alt_scores, window_share, min_gap_share)
    alt_ranks = {key: rank for rank, key in enumerate(alt_order, 1)}
    return {
        "mode": mode,
        "alternate_mode": alt,
        "same_set": base_set == alt_set,
        "base_band": base_order and [k for k in base_order if k in base_set],
        "alternate_band": alt_order and [k for k in alt_order if k in alt_set],
        "rank_changes": [
            {"key": key, "base": rank, "alternate": alt_ranks[key]}
            for rank, key in enumerate(base_order, 1)
            if key in (alt_set or base_set) and rank != alt_ranks[key]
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
    rule = _rule(
        params.get("cutoff", DEFAULT_CUTOFF),
        params.get("band_window_share", BAND_WINDOW_SHARE),
        params.get("band_min_gap_share", BAND_MIN_GAP_SHARE),
        params.get("score_floor", DEFAULT_SCORE_FLOOR),
        params.get("max_rank", DEFAULT_MAX_RANK),
    )
    rankings, by_source, bands, band_diag = {}, {}, {}, {}
    for source in ranking_sources(source_policy(config)):
        candidates = [
            replace(p, citation_count=p.citation_counts[source])
            for p in papers
            if source in p.citation_counts
        ]
        if not candidates:
            continue
        candidates.sort(key=lambda p: p.dedup_key)
        orders, cuts = {}, {}
        for scenario in scenarios:
            scores = {p.dedup_key: _rank(p, scenario.weights, mode, ref_year) for p in candidates}
            keys, diag = _included(scores, rule)
            orders[scenario.name] = [k for k, _ in sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))]
            cuts[scenario.name] = keys
            if scenario.name == "base":
                band_diag[source] = diag
        rankings[source] = orders
        bands[source] = cuts
        by_source[source] = {
            p.dedup_key: sum(p.dedup_key in c for c in cuts.values()) / len(cuts) for p in candidates
        }
    primary = next(iter(rankings), None)
    reps = []
    index = {p.dedup_key: p for p in papers}
    sources_scored: dict[str, int] = {}
    base_band = set().union(*[b.get("base", set()) for b in bands.values()]) if bands else set()
    # 保留所有有计数的论文。仅遍历主库会漏掉只在另一库收录的已确认论文。
    # 展示分以主库计数优先，缺失时用另一库。入选仍按分库扰动结果决定。
    for key in sorted(set().union(*by_source.values())):
        paper = index[key]
        source = next(s for s in rankings if key in by_source[s])
        p = replace(paper, citation_count=paper.citation_counts[source])
        score, components = score_paper(p, weights, mode, ref_year)
        # 只在"确实收录了这篇论文"的库里算稳定率。原来 min() 把缺失当 0，
        # 于是只在 OpenAlex 有、S2 没索引的论文稳定率必然 0，永远进不了代表作——
        # 那是库的覆盖差异，不是排序不稳。缺失的库单列在 sources_scored 里。
        rates = [group[key] for group in by_source.values() if key in group]
        stability = min(rates) if rates else 0.0
        sources_scored[key] = len(rates)
        selected = key in base_band and stability >= params["stability_threshold"]
        reps.append(RepresentativePaper(p, round(score, 4), components, round(stability, 4), selected))
    reps.sort(key=lambda r: (-r.score, r.paper.dedup_key))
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
        "sources_scored": sources_scored,
        "selected": [r.paper.dedup_key for r in reps if r.selected],
        "cutoff": rule,
        "cutoff_label": {
            "band": "分数曲线自然断点",
            "score": f"分数 ≥ {rule['score_floor']}",
            "rank": f"分数前 {rule['max_rank']} 名",
        }[rule["cutoff"]],
        "base_band": {s: sorted(b.get("base", set())) for s, b in bands.items()},
        "band_diag": band_diag,
        "stability_threshold": params["stability_threshold"],
        "citations_mode": mode,
        "definition_sensitivity": _definition_sensitivity(
            primary_candidates,
            weights,
            mode,
            ref_year,
            rule["window_share"],
            rule["min_gap_share"],
        )
        if primary_candidates
        else None,
    }
