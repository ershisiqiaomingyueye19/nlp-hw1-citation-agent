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
