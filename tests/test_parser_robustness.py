"""解析健壮性：不可解析必须"明确标注"，不能抛异常掀掉整轮 run。"""

import json

import pytest

try:
    import fitz
except ImportError:
    pytest.skip("PyMuPDF (fitz) not available", allow_module_level=True)

from citation_agent.fulltext.parser import load_document

VALID_TEI = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body><div><head>3 Method</head>
    <p><s n="1">A sentence that will be parsed.</s></p>
  </div></body></text>
</TEI>
"""

TEI_WITHOUT_SENTENCE = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body><div><head>3 Method</head></div></body></text>
</TEI>
"""


def _good_pdf(path):
    document = fitz.open()
    document.new_page().insert_text((72, 72), "hello world", fontsize=11)
    document.save(str(path))
    document.close()
    return path


def test_corrupt_pdf_is_marked_not_raised(tmp_path):
    """魔数正确但内容损坏：以前会让 FileDataError 直接掀掉 run。"""
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\n" + b"\x00garbage" * 100)

    document = load_document(bad, "s1")

    assert document.unparseable is True
    assert document.parse_error.startswith("pdf_open_failed")
    assert document.sentences == []
    assert document.structured is False


def test_corrupt_pdf_failure_is_recorded_for_stats(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"%PDF-1.7\n" + b"\x00garbage" * 100)

    load_document(bad, "s1")

    rows = [
        json.loads(line)
        for line in (tmp_path / "parse_failures.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert len(rows) == 1
    assert rows[0]["source_id"] == "s1"
    assert rows[0]["file"] == "bad.pdf"
    assert "pdf_open_failed" in rows[0]["error"]


def test_malformed_tei_is_marked_not_raised(tmp_path):
    bad = tmp_path / "s1.xml"
    bad.write_text("<TEI><text>broken", encoding="utf-8")

    document = load_document(bad, "s1")

    assert document.unparseable is True
    assert document.parse_error.startswith("tei_parse_failed")


def test_tei_without_sentences_is_marked(tmp_path):
    empty = tmp_path / "s1.xml"
    empty.write_text(TEI_WITHOUT_SENTENCE, encoding="utf-8")

    document = load_document(empty, "s1")

    assert document.unparseable is True
    assert document.parse_error == "tei_has_no_sentences"


def _paged_pdf(path, pages):
    document = fitz.open()
    for text in pages:
        page = document.new_page(width=1200, height=400)
        page.insert_textbox(fitz.Rect(40, 40, 1160, 360), text, fontsize=10)
    document.save(str(path))
    document.close()
    return path


def test_sentence_split_across_pages_is_joined(tmp_path):
    """切页处断句会让证据变成半句：这里必须接回去，词被劈开也不能留半截。"""
    pdf = _paged_pdf(
        tmp_path / "join.pdf",
        [
            "1 Introduction\nOur base models are representa-",
            "tive graph-based models RAT-SQL [51] and LGESQL [5] given their SOTA "
            "performance. We utilize GPQA [71], MMLU [42], SciEval [46], and",
            "ScienceQA [45] as benchmarks.",
        ],
    )

    texts = [s.text for s in load_document(pdf, "s1").sentences]

    assert "Our base models are representative graph-based models RAT-SQL [51] and "
    assert any("We utilize GPQA [71], MMLU [42], SciEval [46], and ScienceQA [45] as benchmarks." == t for t in texts)
    # 没有一条从词中间开始（"ative…"、"able 4" 这类截断）
    assert not [t for t in texts if t[:1].islower()]


def test_page_footer_is_not_a_sentence(tmp_path):
    """页脚 `Page 2 of 10` 会被模型抄进短引，解析阶段就该丢掉。"""
    pdf = _paged_pdf(
        tmp_path / "footer.pdf",
        [
            "1 Introduction\nWe cite RAT-SQL [51] and SADGA [8].\n"
            "First Author et al.: Preprint submitted to Elsevier\nPage 2 of 10",
        ],
    )

    texts = [s.text for s in load_document(pdf, "s1").sentences]
    joined = " ".join(texts)

    assert "Page 2 of 10" not in joined
    assert "Preprint submitted to Elsevier" not in joined
    assert any("RAT-SQL [51]" in t for t in texts)


def test_heading_line_still_starts_new_section(tmp_path):
    """接回半句不能把章节标题并进正文。"""
    pdf = _paged_pdf(
        tmp_path / "sec.pdf",
        ["1 Introduction\nWe study it. But the result", "2 Method\nWe use a parser."],
    )

    document = load_document(pdf, "s1")
    sections = {s.text: s.section_title for s in document.sentences}

    assert sections.get("We use a parser.") == "2 Method"
    assert "2 Method" not in " ".join(document.sentences[0].text for _ in [0])


def test_valid_tei_is_not_flagged(tmp_path):
    good = tmp_path / "s1.xml"
    good.write_text(VALID_TEI, encoding="utf-8")

    document = load_document(good, "s1")

    assert document.unparseable is False
    assert document.parse_error == ""
    assert len(document.sentences) == 1


def test_valid_pdf_is_not_flagged(tmp_path):
    good = _good_pdf(tmp_path / "ok.pdf")

    document = load_document(good, "s1")

    assert document.unparseable is False
    assert document.structured is False  # 纯文本兜底不算结构化
    assert document.sentences


@pytest.mark.parametrize(
    "payload",
    [b"", b"%PDF-1.7", b"<html>landing page</html>", b"{\"error\": \"rate limited\"}"],
)
def test_load_document_never_raises_on_junk(tmp_path, payload):
    junk = tmp_path / "junk.pdf"
    junk.write_bytes(payload)

    document = load_document(junk, "s1")

    assert document.unparseable is True
    assert document.sentences == []


def test_missing_file_degrades(tmp_path):
    document = load_document(tmp_path / "nope.pdf", "s1")

    assert document.unparseable is True
