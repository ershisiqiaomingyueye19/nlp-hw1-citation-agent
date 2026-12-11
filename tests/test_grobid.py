import pytest
import requests

from citation_agent.fulltext import grobid
from citation_agent.fulltext.grobid import (
    GrobidClient,
    looks_like_tei,
    tei_has_biblio_anchors,
)

TEI_WITH_ANCHOR = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text>
    <body>
      <div>
        <head>3 Method</head>
        <p><s n="1">We adopt the method of <ref type="biblio" target="#b1">[12]</ref> here.</s></p>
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

TEI_WITHOUT_ANCHOR = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body><div><p><s n="1">No citation marker here.</s></p></div></body></text>
</TEI>
"""

TEI_EMPTY_BODY = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body><div><head>3 Method</head></div></body></text>
</TEI>
"""


class _FakeResponse:
    def __init__(self, status_code: int = 200, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


class _FakePost:
    def __init__(self, response=None, raises: Exception | None = None) -> None:
        self.response = response
        self.raises = raises
        self.calls: list[dict] = []

    def __call__(self, url, **kwargs):
        self.calls.append({"url": url, **kwargs})
        if self.raises is not None:
            raise self.raises
        return self.response


def test_valid_tei_with_paragraph_is_accepted():
    assert looks_like_tei(TEI_WITH_ANCHOR) is True


def test_tei_without_paragraph_is_rejected():
    """结构解析成功但正文为空，必须让调用方退回 PyMuPDF 兜底。"""
    assert looks_like_tei(TEI_EMPTY_BODY) is False


def test_malformed_xml_is_rejected():
    assert looks_like_tei("<TEI><text>broken") is False


def test_empty_and_non_tei_payloads_are_rejected():
    assert looks_like_tei("") is False
    assert looks_like_tei('{"error": "not tei"}') is False


def test_biblio_anchors_detected():
    assert tei_has_biblio_anchors(TEI_WITH_ANCHOR) is True
    assert tei_has_biblio_anchors(TEI_WITHOUT_ANCHOR) is False


def test_disabled_client_skips_network(tmp_path, monkeypatch):
    fake = _FakePost(response=_FakeResponse(200, TEI_WITH_ANCHOR))
    monkeypatch.setattr(grobid.requests, "post", fake)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    client = GrobidClient(url="")
    assert client.enabled is False
    assert client.pdf_to_tei(pdf) is None
    assert fake.calls == []


def test_endpoint_accepts_root_or_full_url():
    assert GrobidClient(url="http://localhost:8070").endpoint == (
        "http://localhost:8070/api/processFulltextDocument"
    )
    assert GrobidClient(url="http://localhost:8070/api/processFulltextDocument").endpoint == (
        "http://localhost:8070/api/processFulltextDocument"
    )
    assert GrobidClient(url="http://localhost:8070/").endpoint == (
        "http://localhost:8070/api/processFulltextDocument"
    )


def test_successful_conversion_returns_tei(tmp_path, monkeypatch):
    fake = _FakePost(response=_FakeResponse(200, TEI_WITH_ANCHOR))
    monkeypatch.setattr(grobid.requests, "post", fake)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    tei = GrobidClient(url="http://localhost:8070").pdf_to_tei(pdf)
    assert tei == TEI_WITH_ANCHOR
    assert len(fake.calls) == 1
    call = fake.calls[0]
    assert call["url"].endswith("/api/processFulltextDocument")
    assert "input" in call["files"]
    assert "ref,biblio" == call["data"]["generateTeiCoordinates"]


def test_server_error_degrades_to_none(tmp_path, monkeypatch):
    fake = _FakePost(response=_FakeResponse(503, "busy"))
    monkeypatch.setattr(grobid.requests, "post", fake)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    assert GrobidClient(url="http://localhost:8070").pdf_to_tei(pdf) is None


def test_illegal_payload_degrades_to_none(tmp_path, monkeypatch):
    fake = _FakePost(response=_FakeResponse(200, "not xml at all"))
    monkeypatch.setattr(grobid.requests, "post", fake)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    assert GrobidClient(url="http://localhost:8070").pdf_to_tei(pdf) is None


def test_network_error_retries_then_degrades(tmp_path, monkeypatch):
    fake = _FakePost(raises=requests.ConnectionError("connection refused"))
    monkeypatch.setattr(grobid.requests, "post", fake)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    assert GrobidClient(url="http://localhost:8070", retries=2).pdf_to_tei(pdf) is None
    assert len(fake.calls) == 3  # 1 次 + 2 次重试


def test_missing_pdf_is_skipped(tmp_path, monkeypatch):
    fake = _FakePost(response=_FakeResponse(200, TEI_WITH_ANCHOR))
    monkeypatch.setattr(grobid.requests, "post", fake)

    assert GrobidClient(url="http://localhost:8070").pdf_to_tei(tmp_path / "nope.pdf") is None
    assert fake.calls == []


@pytest.mark.parametrize("retries", [0])
def test_retries_zero_means_single_attempt(retries, tmp_path, monkeypatch):
    fake = _FakePost(raises=requests.ConnectionError("boom"))
    monkeypatch.setattr(grobid.requests, "post", fake)
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4")

    assert GrobidClient(url="http://localhost:8070", retries=retries).pdf_to_tei(pdf) is None
    assert len(fake.calls) == 1
