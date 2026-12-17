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


# ------------------------------------------- 无 GROBID 时的参考文献区核验


def _plain_document(with_reference_entry: bool) -> ParsedDocument:
    sentences = [
        SpanSentence(
            sentence_id=1,
            text="Our pipeline follows Target Paper [7] for the encoder.",
            section_title="3 Method",
            paragraph=0,
            page=4,
            char_start=0,
            char_end=60,
        )
    ]
    if with_reference_entry:
        sentences.append(
            SpanSentence(
                sentence_id=2,
                text="[7] Lu Chen, et al. Target Paper: A Study of Something. ACL, 2022.",
                section_title="References",
                paragraph=0,
                page=11,
                char_start=61,
                char_end=135,
            )
        )
    return ParsedDocument(
        source_id="s2",
        sentences=sentences,
        references={},
        structured=False,
        text=" ".join(s.text for s in sentences),
    )


def test_unstructured_reference_entry_marks_location_precise():
    points = locate_target_citations(
        _plain_document(True), "Target Paper: A Study of Something", 2022, first_author="Lu Chen"
    )
    assert len(points) == 1
    assert points[0].is_approx is False
    assert points[0].match_method.endswith("+ref_verified")


def test_unstructured_without_reference_entry_stays_approx():
    points = locate_target_citations(
        _plain_document(False), "Target Paper: A Study of Something", 2022, first_author="Lu Chen"
    )
    assert len(points) == 1
    assert points[0].is_approx is True
    assert points[0].match_method == "keyword"


def test_reference_entry_for_other_number_does_not_count():
    doc = _plain_document(False)
    doc.sentences.append(
        SpanSentence(
            sentence_id=3,
            text="[8] Other Author. Target Paper: A Study of Something. 2022.",
            section_title="References",
            paragraph=0,
            page=12,
            char_start=0,
            char_end=60,
        )
    )
    points = locate_target_citations(
        doc, "Target Paper: A Study of Something", 2022, first_author="Lu Chen"
    )
    assert len(points) == 1
    assert points[0].is_approx is True
    assert points[0].match_method == "keyword"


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


# ------------------------------------ 正文枚举句不能被当成表格行误杀


def test_prose_with_many_brackets_is_not_dropped_as_table():
    """Related Work 里常见的枚举句有 4+ 个标记，但仍是有内容的正文句子。"""
    sentences = [
        SpanSentence(
            sentence_id=1,
            text=(
                "Works such as RATSQL [1], LGESQL [23], R2SQL [24], SDSQL [3], "
                "S2SQL [25], and STAR [26] refine structural reasoning in text-to-SQL."
            ),
            section_title="2 Related Work",
            paragraph=0,
            page=2,
            char_start=0,
            char_end=160,
        )
    ]
    document = ParsedDocument(
        source_id="s3",
        sentences=sentences,
        references={},
        structured=False,
        text=sentences[0].text,
    )
    points = locate_target_citations(
        document, "LGESQL: Line Graph Enhanced Text-to-SQL Model", 2021, first_author="Cao"
    )
    assert len(points) == 1
    assert points[0].match_method == "keyword"


# ------------------------------- 正文只写编号时靠参考文献条目反查语境


def _number_only_document() -> ParsedDocument:
    sentences = [
        SpanSentence(
            sentence_id=1,
            text="Following the semantic parser of [7], our encoder adds a relation graph.",
            section_title="3 Method",
            paragraph=0,
            page=5,
            char_start=0,
            char_end=80,
        ),
        SpanSentence(
            sentence_id=2,
            text="[7] Lu Chen, et al. Target Paper: A Study of Something. ACL, 2022.",
            section_title="References",
            paragraph=0,
            page=12,
            char_start=81,
            char_end=155,
        ),
    ]
    return ParsedDocument(
        source_id="s4",
        sentences=sentences,
        references={},
        structured=False,
        text=" ".join(s.text for s in sentences),
    )


def test_number_only_citation_is_located_via_reference_entry():
    points = locate_target_citations(
        _number_only_document(), "Target Paper: A Study of Something", 2022, first_author="Lu Chen"
    )
    assert len(points) == 1
    assert points[0].match_method == "ref_entry"
    assert points[0].is_approx is False


def test_number_only_citation_rejects_other_reference():
    document = _number_only_document()
    document.sentences[1].text = "[7] Other Author. A Completely Different Work. ACL, 2022."
    points = locate_target_citations(
        document, "Target Paper: A Study of Something", 2022, first_author="Lu Chen"
    )
    assert points == []


# ------------------------------------------- TEI 无 <s> 时的段内分句


_TEI_TWO_SENTENCES = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader><fileDesc><titleStmt><title>Citing Paper</title></titleStmt></fileDesc></teiHeader>
  <text><body><div><head>3 Method</head>
    <p>We follow Target Paper <ref type="bibr" target="#b0">(Chen et al., 2021)</ref> for the encoder.
    For the decoder we reuse a copy mechanism <ref type="bibr" target="#b1">(Zhao et al., 2018)</ref> as in prior work.</p>
  </div></body></text>
  <listBibl>
    <biblStruct xml:id="b0"><analytic><title level="a">Target Paper</title></analytic>
      <monogr><imprint><date when="2021"/></imprint></monogr></biblStruct>
    <biblStruct xml:id="b1"><analytic><title level="a">Copy Mechanism for Everything</title></analytic>
      <monogr><imprint><date when="2018"/></imprint></monogr></biblStruct>
  </listBibl>
</TEI>
"""


def test_tei_paragraph_is_split_so_a_callout_only_marks_its_own_sentence():
    """GROBID 0.8 的 TEI 没有 <s>，一个 <p> 常含三四句。

    旧实现把整段当一个句子，段里任何一个 callout 都会把整段记成"引用目标论文"，
    于是引文写的其实是同段另一句的内容（实测把 "we reuse a copy mechanism
    (Zhao et al., 2018)" 记成了对 WebSRC 的正面评价）。这里要求 callout 只归本句。
    """
    document = parse_grobid_tei(_TEI_TWO_SENTENCES, "s-tei")
    assert len(document.sentences) == 2, [s.text for s in document.sentences]

    points = locate_target_citations(document, "Target Paper", 2021)
    assert len(points) == 1
    assert "Target Paper" in points[0].sentence
    assert "copy mechanism" not in points[0].sentence
    assert points[0].match_method == "biblio_ref"


def test_tei_sentence_split_keeps_abbreviations_inside_the_sentence():
    """`et al.` / `Fig.` 不是句界，不能把一句切成两句，否则引文会只剩半句。"""
    from citation_agent.fulltext.parser import _sentence_spans

    text = "As shown in Fig. 3, Chen et al. 2021 report gains. Our result is higher."
    spans = _sentence_spans(text)
    assert len(spans) == 2
    assert text[spans[0][0] : spans[0][1]].strip().endswith("gains.")
