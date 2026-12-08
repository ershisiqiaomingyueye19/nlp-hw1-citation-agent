from citation_agent.fulltext.anchor import locate_target_citations
from citation_agent.fulltext.parser import ParsedDocument, RefAnchor, RefEntry, SpanSentence


def _document(ref_title: str = "Target Paper", ref_year: int = 2022) -> ParsedDocument:
    sentence = SpanSentence(
        sentence_id=1,
        text="We use the method of [12] in our pipeline.",
        section_title="3 Method",
        paragraph=1,
        page=0,
        char_start=0,
        char_end=40,
        refs=[
            RefAnchor(target_ref_id="b1", marker="[12]"),
            RefAnchor(target_ref_id="missing", marker="[99]"),
        ],
    )
    return ParsedDocument(
        source_id="s1",
        sentences=[sentence],
        references={"b1": RefEntry(ref_id="b1", title=ref_title, year=ref_year)},
        structured=True,
        text=sentence.text,
    )


def test_locates_matching_reference_and_drops_unresolved_marker():
    points = locate_target_citations(_document(), "Target Paper", 2022)
    assert len(points) == 1
    assert points[0].target_ref_id == "b1"


def test_wrong_reference_title_is_rejected():
    points = locate_target_citations(_document(ref_title="A Completely Different Work"), "Target Paper", 2022)
    assert points == []


def test_year_mismatch_is_rejected():
    points = locate_target_citations(_document(ref_year=2010), "Target Paper", 2022, year_tolerance=1)
    assert points == []
