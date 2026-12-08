from citation_agent.ingestion.representative import select_representatives
from citation_agent.schemas import PaperRecord


def _paper(paper_id: str, citations: int, position: str = "middle", **kwargs) -> PaperRecord:
    return PaperRecord(
        paper_id=paper_id,
        title=f"Paper {paper_id}",
        year=2022,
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
