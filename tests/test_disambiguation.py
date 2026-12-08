from citation_agent.ingestion.disambiguation import disambiguate
from citation_agent.schemas import PaperRecord, ScholarProfile


def _profile() -> ScholarProfile:
    return ScholarProfile(
        name="Lu Chen",
        homepage="https://example.org",
        affiliation="Demo University",
        year_from=2018,
        year_to=2026,
        whitelist_titles=["A Simple Long-Context Compression Method"],
        collaborators=["Alice Fellow"],
    )


def test_whitelist_title_is_confirmed():
    paper = PaperRecord(
        paper_id="p1",
        title="A Simple Long-Context Compression Method",
        year=2022,
        authors=["Lu Chen"],
        institutions=["Demo University"],
    )
    decisions = disambiguate(_profile(), [paper])
    assert decisions[0].state == "confirmed"


def test_unrelated_paper_is_excluded():
    paper = PaperRecord(paper_id="p2", title="High Energy Physics", year=2010)
    decisions = disambiguate(_profile(), [paper])
    assert decisions[0].state == "excluded"


def test_pending_can_be_resolved_by_llm_only_when_asked():
    paper = PaperRecord(
        paper_id="p3",
        title="Another Paper",
        year=2020,
        authors=["Lu Chen"],
        institutions=["Other University"],
    )
    decisions = disambiguate(_profile(), [paper])
    assert decisions[0].state == "pending"

    resolved = disambiguate(_profile(), [paper], llm_judge=lambda p: True)
    assert resolved[0].state == "confirmed"
