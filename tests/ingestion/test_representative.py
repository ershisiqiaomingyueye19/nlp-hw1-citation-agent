import pytest

from citation_agent.ingestion.representative import (
    fill_features,
    score_paper,
    select_across_sources,
    select_representatives,
)
from citation_agent.schemas import PaperRecord


def _paper(paper_id: str, citations: int, position: str = "middle", year: int = 2022, **kwargs) -> PaperRecord:
    return PaperRecord(
        paper_id=paper_id,
        title=f"Paper {paper_id}",
        year=year,
        citation_count=citations,
        author_position=position,
        **kwargs,
    )


def test_plausible_leader_is_stable_under_perturbation():
    papers = [
        _paper("strong", 500, "last", venue_tier=1.0, focus_match=1.0),
        _paper("middle", 80, "first", venue_tier=0.5, focus_match=0.4),
        _paper("weak", 5),
        _paper("review", 900, is_review=True, venue_tier=0.6),
    ]
    results = select_representatives(papers, scenarios=7)
    leader = next(r for r in results if r.paper.paper_id == "strong")
    assert leader.selected
    assert leader.stability >= 0.66


def test_empty_input():
    assert select_representatives([]) == []


def test_band_cut_follows_score_gap_not_a_fixed_count():
    """篇数不预设：分数在第一个大落差处断开，断点之前全入选，之后一个都不选。"""
    papers = []
    # 造一条有明显断档的曲线：前 3 篇 600/560/520，第 4 篇骤降到 120。
    for i, cites in enumerate([600, 560, 520, 120, 100, 80, 60, 40]):
        p = _paper(f"p{i}", cites, "last" if i == 0 else "middle")
        p.dedup_key = f"p{i}"
        p.citation_counts = {"OA": cites, "S2": cites}
        papers.append(p)
    config = {
        "selection": {
            "stability_threshold": 0.0,
            "scenarios": 7,
            "perturbation": 0.2,
            "citations_mode": "log",
            "weights": {"citations": 1.0},
            "cutoff": "band",  # 默认口径是 score，本用例专测 band
        }
    }
    reps, audit = select_across_sources(papers, config)
    assert audit["band_diag"]["OA"]["cut"] is True
    selected = sum(r.selected for r in reps)
    assert selected == len(audit["base_band"]["OA"])
    assert 1 <= selected < len(reps)  # 不是全选，也不等于某个写死的篇数


def test_degenerate_flat_scores_have_no_band():
    """所有论文同分时不硬造断点：退化为并列最高分，只留一条。"""
    papers = []
    for i in range(4):
        p = _paper(f"p{i}", 0)
        p.dedup_key = f"p{i}"
        p.citation_counts = {"OA": 0}
        papers.append(p)
    config = {
        "selection": {
            "stability_threshold": 0.0,
            "scenarios": 3,
            "perturbation": 0.2,
            "cutoff": "band",
            "citations_mode": "log",
            "weights": {"citations": 1.0},
        }
    }
    reps, audit = select_across_sources(papers, config)
    assert audit["band_diag"]["OA"]["cut"] is False
    assert sum(r.selected for r in reps) == 1


@pytest.mark.parametrize("source", ["OA", "S2"])
def test_missing_source_does_not_zero_stability(source):
    """只在某一个库里有引文计数的论文，稳定率按有的那个库算，不能被当成 0 直接淘汰。"""
    lone = _paper("lone", 400, "last")
    lone.dedup_key = "lone"
    lone.citation_counts = {source: 400}
    peer = _paper("peer", 380, "last")
    peer.dedup_key = "peer"
    peer.citation_counts = {"OA": 380, "S2": 380}
    config = {
        "selection": {
            
            "stability_threshold": 0.66,
            "scenarios": 7,
            "perturbation": 0.2,
            "citations_mode": "log",
            "weights": {"citations": 1.0},
        }
    }
    reps, audit = select_across_sources([lone, peer], config)
    by_id = {r.paper.paper_id: r for r in reps}
    assert by_id["lone"].stability > 0
    assert set(by_id) == {"lone", "peer"}
    assert audit["sources_scored"]["lone"] == 1
    assert audit["sources_scored"]["peer"] == 2


def test_score_floor_selects_everything_above_it():
    """界面选"分数门槛"：门槛以上的全进，不按篇数截断。"""
    papers = []
    for i, cites in enumerate([600, 560, 520, 300, 120]):
        p = _paper(f"p{i}", cites)
        p.dedup_key = f"p{i}"
        p.citation_counts = {"OA": cites, "S2": cites}
        papers.append(p)
    config = {
        "selection": {
            "cutoff": "score",
            "score_floor": 5.5,
            "stability_threshold": 0.0,
            "scenarios": 5,
            "perturbation": 0.2,
            "weights": {"citations": 1.0},
        }
    }
    reps, audit = select_across_sources(papers, config)
    assert audit["cutoff_label"] == "分数 ≥ 5.5"
    chosen = [r for r in reps if r.selected]
    assert chosen and all(r.score >= 5.5 for r in chosen)
    assert len(chosen) == len(audit["base_band"]["OA"])


def test_rank_cut_keeps_exactly_the_requested_prefix():
    """界面选"前 N 名"：只留前 N，仍要过稳定率门槛。"""
    papers = []
    for i, cites in enumerate([600, 560, 520, 300, 120]):
        p = _paper(f"p{i}", cites)
        p.dedup_key = f"p{i}"
        p.citation_counts = {"OA": cites, "S2": cites}
        papers.append(p)
    config = {
        "selection": {
            "cutoff": "rank",
            "max_rank": 2,
            "stability_threshold": 0.0,
            "scenarios": 5,
            "perturbation": 0.2,
            "weights": {"citations": 1.0},
        }
    }
    reps, audit = select_across_sources(papers, config)
    assert sum(r.selected for r in reps) == 2
    assert audit["cutoff_label"] == "分数前 2 名"


def test_unknown_cutoff_is_rejected():
    config = {
        "selection": {
            "cutoff": "magic",
            "stability_threshold": 0.66,
            "scenarios": 3,
            "perturbation": 0.2,
            "weights": {"citations": 1.0},
        }
    }
    with pytest.raises(ValueError):
        select_across_sources([_paper("a", 10)], config)


def test_corresponding_credit_is_counted_once():
    """通讯作者拿 corresponding 分；同一人排在末位时不再叠加 last_author 分。"""
    weights = {"citations": 1.0, "corresponding": 0.5, "last_author": 0.5, "first_author": 0.5}
    corr = _paper("corr", 100, "middle", is_corresponding=True)
    first = _paper("first", 100, "first")
    corr_score, corr_parts = score_paper(corr, weights)
    first_score, first_parts = score_paper(first, weights)
    assert corr_parts["corresponding"] == 1.0 and corr_parts["last_author"] == 0.0
    assert first_parts["corresponding"] == 0.0 and first_parts["first_author"] == 1.0
    assert corr_score == pytest.approx(first_score)


def test_corresponding_author_does_not_double_count_last_position():
    paper = _paper("both", 100, "last", is_corresponding=True)
    _score, parts = score_paper(paper, {"citations": 1.0, "corresponding": 0.5, "last_author": 0.5})
    assert parts["corresponding"] == 1.0
    assert parts["last_author"] == 0.0


def test_citations_per_year_mode_favours_newer_papers():
    old = _paper("old", 200, year=2016)
    new = _paper("new", 120, year=2025)
    weights = {"citations": 1.0}
    assert score_paper(old, weights, "log", 2026)[0] > score_paper(new, weights, "log", 2026)[0]
    assert score_paper(old, weights, "log_per_year", 2026)[0] < score_paper(
        new, weights, "log_per_year", 2026
    )[0]


def test_unknown_citation_mode_is_rejected():
    config = {
        "selection": {
            "band_min_gap_share": 0.05,
            "perturbation": 0.2,
            "scenarios": 3,
            "stability_threshold": 0.66,
            "citations_mode": "raw",
            "weights": {"citations": 1.0},
        }
    }
    papers = [_paper("a", 10)]
    with pytest.raises(ValueError):
        select_across_sources(papers, config)


def test_definition_sensitivity_reports_mode_switch():
    config = {
        "selection": {
            "band_window_share": 0.5,
            "perturbation": 0.2,
            "scenarios": 3,
            "stability_threshold": 0.66,
            "citations_mode": "log",
            "weights": {"citations": 1.0},
        }
    }
    papers = [
        PaperRecord(
            paper_id="old",
            title="old",
            year=2016,
            citation_count=200,
            dedup_key="old",
            citation_counts={"OA": 200},
        ),
        PaperRecord(
            paper_id="new",
            title="new",
            year=2025,
            citation_count=120,
            dedup_key="new",
            citation_counts={"OA": 120},
        ),
    ]
    _reps, audit = select_across_sources(papers, config)
    sensitivity = audit["definition_sensitivity"]
    assert sensitivity["mode"] == "log"
    assert sensitivity["alternate_mode"] == "log_per_year"
    assert sensitivity["same_set"] is False
    assert sensitivity["base_band"] == ["old"]
    assert sensitivity["alternate_band"] == ["new"]


def test_venue_secondary_tier_scores_half():
    paper = _paper("x", 10, venue="Findings of ACL")
    fill_features(paper, {"venue_terms": ["ACL"], "venue_terms_secondary": ["Findings"]})
    assert paper.venue_tier == 0.5
    primary = _paper("y", 10, venue="ACL")
    fill_features(primary, {"venue_terms": ["ACL"], "venue_terms_secondary": ["Findings"]})
    assert primary.venue_tier == 1.0
    other = _paper("z", 10, venue="Cell Reports Physical Science")
    fill_features(other, {"venue_terms": ["ACL"], "venue_terms_secondary": ["Findings"]})
    assert other.venue_tier == 0.0

