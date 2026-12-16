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
    results = select_representatives(papers, top_k=1, scenarios=7)
    leader = next(r for r in results if r.paper.paper_id == "strong")
    assert leader.selected
    assert leader.stability >= 0.66


def test_empty_input():
    assert select_representatives([]) == []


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
            "top_k": 3,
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
            "top_k": 1,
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
    assert sensitivity["base_top_k"] == ["old"]
    assert sensitivity["alternate_top_k"] == ["new"]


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