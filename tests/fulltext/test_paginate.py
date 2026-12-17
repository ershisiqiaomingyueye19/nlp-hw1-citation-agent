"""页码回填测试：用 PyMuPDF 现场生成可控 PDF，不依赖外部文件。"""

import pytest

try:
    import fitz
except ImportError:
    pytest.skip("PyMuPDF (fitz) not available", allow_module_level=True)

from citation_agent.fulltext.anchor import locate_target_citations
from citation_agent.fulltext.paginate import backfill_pages, normalise_for_match
from citation_agent.fulltext.parser import ParsedDocument, SpanSentence, load_document

SENTENCE = "We adopt the compression method of [12] in our pipeline."

# 用真实 GROBID 的标签 type="bibr"（0.6+），顺带覆盖旧标签兼容问题
TEI_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text>
    <body>
      <div>
        <head>3 Method</head>
        <p><s n="1">We adopt the compression method of <ref type="bibr" target="#b1">[12]</ref> in our pipeline.</s></p>
      </div>
    </body>
    <back>
      <div type="references">
        <listBibl>
          <biblStruct xml:id="b1">
            <analytic><title level="a">A Simple Long-Context Compression Method</title></analytic>
            <monogr><imprint><date when="2022">2022</date></imprint></monogr>
          </biblStruct>
        </listBibl>
      </div>
    </back>
  </text>
</TEI>
"""


def _make_pdf(path, pages: list[str]):
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 72), text, fontsize=10)
    document.save(str(path))
    document.close()
    return path


def _document(*texts: str) -> ParsedDocument:
    sentences = [
        SpanSentence(
            sentence_id=index + 1,
            text=text,
            section_title="3 Method",
            paragraph=1,
            page=0,
            char_start=0,
            char_end=len(text),
        )
        for index, text in enumerate(texts)
    ]
    return ParsedDocument(
        source_id="s1", sentences=sentences, references={}, structured=True, text=" ".join(texts)
    )


def test_normalisation_strips_punctuation_and_case():
    assert normalise_for_match("We adopt [12],\n  the METHOD.") == "weadopt12themethod"


def test_backfill_locates_sentence_on_its_page(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", ["filler page one", "filler page two", SENTENCE])
    document = _document(SENTENCE)

    stats = backfill_pages(document, pdf)

    assert document.sentences[0].page == 3
    assert stats.filled == 1
    assert stats.missed == 0
    assert stats.pages_in_pdf == 3
    assert stats.fill_rate == 1.0


def test_backfill_matches_across_line_breaks_and_hyphenation(tmp_path):
    """PDF 抽出的文本会断行加连字符，归一化后仍要能命中。"""
    pdf = _make_pdf(
        tmp_path / "a.pdf",
        ["compression me-\nthod of the target paper in our retrieval pipeline for long context"],
    )
    document = _document("compression method of the target paper in our retrieval pipeline")

    backfill_pages(document, pdf)
    assert document.sentences[0].page == 1


def test_existing_page_is_not_overwritten_by_default(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", [SENTENCE])
    document = _document(SENTENCE)
    document.sentences[0].page = 7

    stats = backfill_pages(document, pdf)

    assert document.sentences[0].page == 7
    assert stats.skipped == 1
    assert stats.filled == 0


def test_overwrite_true_recomputes_page(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", [SENTENCE])
    document = _document(SENTENCE)
    document.sentences[0].page = 99

    backfill_pages(document, pdf, overwrite=True)

    assert document.sentences[0].page == 1


def test_missed_sentence_stays_zero_and_is_recorded(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", ["completely unrelated content on this page"])
    document = _document(SENTENCE)

    stats = backfill_pages(document, pdf)

    assert document.sentences[0].page == 0
    assert stats.missed == 1
    assert stats.missed_sentence_ids == [1]
    assert stats.fill_rate == 0.0


def test_short_sentence_is_skipped(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", ["abc"])
    document = _document("abc")

    stats = backfill_pages(document, pdf)

    assert stats.skipped == 1
    assert stats.missed == 0


def test_missing_pdf_reports_error(tmp_path):
    stats = backfill_pages(_document(SENTENCE), tmp_path / "nope.pdf")

    assert stats.error == "pdf_not_found"
    assert stats.filled == 0


def test_corrupt_pdf_degrades_without_raising(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")

    stats = backfill_pages(_document(SENTENCE), bad)

    assert stats.error
    assert stats.filled == 0


def test_stats_serialise_to_dict(tmp_path):
    pdf = _make_pdf(tmp_path / "a.pdf", [SENTENCE])
    stats = backfill_pages(_document(SENTENCE), pdf)
    payload = stats.to_dict()

    assert payload["filled"] == 1
    assert payload["fill_rate"] == 1.0
    assert "missed_sentence_ids" in payload


# --------------------------------------------------------------- 与 load_document 的接线


def test_load_document_backfills_from_sibling_pdf(tmp_path):
    tei = tmp_path / "s1.xml"
    tei.write_text(TEI_TEMPLATE, encoding="utf-8")
    _make_pdf(tmp_path / "s1.pdf", ["page one filler", "page two filler", SENTENCE])

    document = load_document(tei, "s1")

    assert document.sentences[0].page == 3


def test_backfilled_page_turns_off_is_approx(tmp_path):
    """页码拿到之后，锚定结果就不该再标成"近似位置"。"""
    tei = tmp_path / "s1.xml"
    tei.write_text(TEI_TEMPLATE, encoding="utf-8")
    _make_pdf(tmp_path / "s1.pdf", ["page one filler", "page two filler", SENTENCE])

    document = load_document(tei, "s1")
    points = locate_target_citations(document, "A Simple Long-Context Compression Method", 2022)

    assert len(points) == 1
    assert points[0].page == 3
    assert points[0].is_approx is False


def test_load_document_can_skip_backfill(tmp_path):
    tei = tmp_path / "s1.xml"
    tei.write_text(TEI_TEMPLATE, encoding="utf-8")
    _make_pdf(tmp_path / "s1.pdf", [SENTENCE])

    document = load_document(tei, "s1", backfill_pages=False)

    assert document.sentences[0].page == 0
    points = locate_target_citations(document, "A Simple Long-Context Compression Method", 2022)
    assert points[0].is_approx is True


def test_load_document_without_sibling_pdf_still_works(tmp_path):
    tei = tmp_path / "s1.xml"
    tei.write_text(TEI_TEMPLATE, encoding="utf-8")

    document = load_document(tei, "s1")

    assert document.sentences[0].page == 0
    assert document.structured is True


def test_pb_page_from_tei_is_preserved(tmp_path):
    """TEI 自己带 <pb> 时以 TEI 为准，不被 PDF 反查覆盖。"""
    tei = tmp_path / "s1.xml"
    tei.write_text(
        TEI_TEMPLATE.replace("<head>3 Method</head>", '<head>3 Method</head>\n        <pb n="9"/>'),
        encoding="utf-8",
    )
    _make_pdf(tmp_path / "s1.pdf", [SENTENCE])

    document = load_document(tei, "s1")

    assert document.sentences[0].page == 9


@pytest.mark.parametrize("ladder", [(120, 80, 60, 40)])
def test_needle_ladder_matches_short_page_text(tmp_path, ladder):
    """句子比页面文本长时，靠短 needle 仍能命中。"""
    pdf = _make_pdf(tmp_path / "a.pdf", [SENTENCE])
    document = _document(SENTENCE + " " + "extra trailing words " * 40)

    backfill_pages(document, pdf)

    assert document.sentences[0].page == 1
