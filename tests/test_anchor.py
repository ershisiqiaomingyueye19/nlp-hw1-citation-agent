import pytest

from citation_agent.fulltext.anchor import locate_target_citations
from citation_agent.fulltext.parser import (
    ParsedDocument,
    RefAnchor,
    RefEntry,
    SpanSentence,
    parse_grobid_tei,
)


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


# --------------------------------------------------------------- ref 标签兼容

_GROBID_TEI = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text>
    <body><div><head>3 Method</head>
      <p><s n="1">We use the method of <ref type="{ref_type}" target="#b1">[12]</ref> here.</s></p>
    </div></body>
    <back><div type="references"><listBibl>
      <biblStruct xml:id="b1">
        <analytic><title level="a">Target Paper</title></analytic>
        <monogr><imprint><date when="2022">2022</date></imprint></monogr>
      </biblStruct>
    </listBibl></div></back>
  </text>
</TEI>
"""


@pytest.mark.parametrize("ref_type", ["bibr", "biblio"])
def test_both_grobid_ref_labels_are_located(ref_type):
    """GROBID 0.6+ 用 @type="bibr"，旧版用 "biblio"；两者都必须能定位。

    真实数据里只认 "biblio" 会让锚定整体失效，合成样本用的正是旧标签，
    所以这条参数化测试是用来锁住这个坑的。
    """
    document = load_document_from_text(_GROBID_TEI.format(ref_type=ref_type))
    points = locate_target_citations(document, "Target Paper", 2022)

    assert len(points) == 1
    assert points[0].matched_ref_id == "b1"


def load_document_from_text(xml_text: str):
    return parse_grobid_tei(xml_text, source_id="s1")


def test_tei_has_biblio_anchors_accepts_both_labels():
    from citation_agent.fulltext.grobid import tei_has_biblio_anchors

    assert tei_has_biblio_anchors(_GROBID_TEI.format(ref_type="bibr")) is True
    assert tei_has_biblio_anchors(_GROBID_TEI.format(ref_type="biblio")) is True
    assert tei_has_biblio_anchors(_GROBID_TEI.format(ref_type="figure")) is False
