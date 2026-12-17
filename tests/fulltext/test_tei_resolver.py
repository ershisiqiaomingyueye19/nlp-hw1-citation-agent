import pytest

from citation_agent.fulltext.anchor import locate_target_citations
from citation_agent.fulltext.parser import load_document
from citation_agent.fulltext.tei_resolver import TeiResolver, normalise_pdf_url
from citation_agent.ingestion.budget import Budget, BudgetExceeded
from citation_agent.schemas import CitationSource
from citation_agent.utils.http import HttpError

ACL_URL = "https://aclanthology.org/2021.acl-long.123.pdf"
TARGET_TITLE = "A Simple Long-Context Compression Method"

TEI_TEXT = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text>
    <body>
      <div>
        <head>3 Method</head>
        <pb n="4"/>
        <p><s n="1">We adopt the compression method of <ref type="biblio" target="#b1">[12]</ref> in our pipeline.</s></p>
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
  <text><body><div><p><s n="1">Marker missing from this sentence.</s></p></div></body></text>
</TEI>
"""


class FakeHttp:
    """按 URL 返回预置响应，并记录调用顺序。"""

    def __init__(self, payloads: dict[str, tuple[bytes, str] | Exception]) -> None:
        self.payloads = payloads
        self.calls: list[str] = []

    def get_bytes(self, url: str, headers=None, **kwargs):
        self.calls.append(url)
        # 真实 HttpClient 只在"确实要联网"时回调 on_live 扣下载预算，
        # 这里照同一条契约执行，预算耗尽的行为才测得出来
        on_live = kwargs.get("on_live")
        if on_live is not None:
            on_live()
        value = self.payloads.get(url)
        if value is None:
            raise HttpError(f"HTTP 404: {url}", status=404)
        if isinstance(value, Exception):
            raise value
        return value


def _source(**kwargs) -> CitationSource:
    base = {"source_id": "s1", "title": "Citing Paper", "year": 2024}
    base.update(kwargs)
    return CitationSource(**base)


def _resolver(tmp_path, http, *, grobid_url="http://localhost:8070", tei=TEI_TEXT):
    resolver = TeiResolver(
        {"grobid_url": grobid_url, "user_agent": "test-agent"},
        http,
        Budget(limits={"max_downloads": 50, "max_wall_seconds": 600}),
        download_dir=tmp_path,
    )
    if tei is None:
        resolver.grobid.pdf_to_tei = lambda path: None  # type: ignore[method-assign]
    else:
        resolver.grobid.pdf_to_tei = lambda path: tei  # type: ignore[method-assign]
    return resolver


# --------------------------------------------------------------- 五跳顺序


def test_venue_candidates_are_inserted_before_author_homepage(tmp_path):
    source = _source(doi="10.18653/v1/2021.acl-long.123", homepage="https://example.org/paper.pdf")
    resolver = _resolver(tmp_path, FakeHttp({}))
    strategies = [strategy for strategy, _ in resolver.ordered_candidates(source)]
    assert strategies == ["acl_anthology", "author_homepage"]


def test_venue_hit_stops_before_author_homepage(tmp_path):
    source = _source(doi="10.18653/v1/2021.acl-long.123", homepage="https://example.org/paper.pdf")
    http = FakeHttp({ACL_URL: (b"%PDF-1.4 anthology", "application/pdf")})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "fulltext"
    assert http.calls == [ACL_URL]


def test_earlier_hops_still_win(tmp_path):
    """s2 的 OA 链接命中时不应再走会议仓库。"""
    source = _source(
        doi="10.18653/v1/2021.acl-long.123",
        open_access_pdf="https://example.org/s2.pdf",
    )
    http = FakeHttp({"https://example.org/s2.pdf": (b"%PDF-1.4", "application/pdf")})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "fulltext"
    assert http.calls == ["https://example.org/s2.pdf"]


def test_identical_urls_across_hops_are_fetched_once(tmp_path):
    source = _source(doi="10.18653/v1/2021.acl-long.123", open_access_pdf=ACL_URL)
    http = FakeHttp({ACL_URL: (b"%PDF-1.4", "application/pdf")})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "fulltext"
    assert http.calls == [ACL_URL]


def test_arxiv_abs_landing_page_is_normalised_and_fetched_once(tmp_path):
    """A 线填的 arxiv_url 是 /abs/ 落地页，必须先归一成 PDF 再下载，且与第 4 跳去重。"""
    source = _source(arxiv_url="https://arxiv.org/abs/2106.00001v2")
    http = FakeHttp({"https://arxiv.org/pdf/2106.00001.pdf": (b"%PDF-1.4", "application/pdf")})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "fulltext"
    assert http.calls == ["https://arxiv.org/pdf/2106.00001.pdf"]
    assert (tmp_path / "s1.pdf").exists()


def test_html_landing_page_is_rejected_not_treated_as_fulltext(tmp_path):
    """HTML 落地页必须判失败并继续下一跳，否则 load_document 会拿 HTML 当 PDF 崩掉。"""
    source = _source(
        open_access_pdf="https://example.org/landing",
        homepage="https://example.org/paper.pdf",
    )
    http = FakeHttp(
        {
            "https://example.org/landing": (b"<!DOCTYPE html><html>abs page</html>", "text/html"),
            "https://example.org/paper.pdf": (b"%PDF-1.4 real", "application/pdf"),
        }
    )
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "fulltext"
    assert [a.reason for a in result.attempts[:2]] == ["not_pdf", ""]
    # 真正的 PDF 才落盘，且随后被升级成 TEI
    assert (tmp_path / "s1.pdf").read_bytes() == b"%PDF-1.4 real"
    assert result.path.endswith(".xml")


def test_all_hops_returning_html_yields_no_fulltext(tmp_path):
    source = _source(open_access_pdf="https://example.org/landing")
    http = FakeHttp({"https://example.org/landing": (b"<html>nope</html>", "text/html")})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "no_fulltext"
    assert result.reason_codes == ["not_pdf"]


# --------------------------------------------------------------- TEI 落盘与接线


def test_successful_run_writes_tei_and_keeps_pdf(tmp_path):
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "fulltext"
    assert result.path.endswith("s1.xml")
    assert (tmp_path / "s1.xml").read_text(encoding="utf-8") == TEI_TEXT
    assert (tmp_path / "s1.pdf").exists()
    assert result.attempts[-1].strategy == "grobid_tei"
    assert result.attempts[-1].reason == "biblio_anchors"


def test_tei_suffix_routes_existing_parser_to_grobid_branch(tmp_path):
    """接线证明：落盘成 .xml 后，既有 load_document 自动走 parse_grobid_tei。"""
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    result = _resolver(tmp_path, http).resolve(source)

    document = load_document(result.path, source.source_id)
    assert document.structured is True
    assert document.references["b1"].title == TARGET_TITLE

    points = locate_target_citations(document, TARGET_TITLE, 2022)
    assert len(points) == 1
    assert points[0].matched_ref_id == "b1"
    assert points[0].page == 4
    assert points[0].is_approx is False


def test_tei_document_exposes_header_title_for_wrong_file_check(tmp_path):
    """TEI 正文从 <body> 起，标题只在 teiHeader 里。

    2026-12-17 复跑时"下到的是不是这篇"这道校验只比正文，结果 124 篇真 PDF
    全被判成错件、一篇定位都没做。标题必须能单独取出来给校验用。
    """
    tei = TEI_TEXT.replace(
        "<text>",
        "<teiHeader><fileDesc><titleStmt><title>"
        + TARGET_TITLE
        + "</title></titleStmt></fileDesc></teiHeader><text>",
        1,
    )
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    result = _resolver(tmp_path, http, tei=tei).resolve(source)

    document = load_document(result.path, source.source_id)
    assert document.title == TARGET_TITLE
    # 正文里没有标题是正常的，不能因此把真件判成错件
    assert TARGET_TITLE.casefold() not in document.text.casefold()


def test_grobid_failure_keeps_pdf_and_records_reason(tmp_path):
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    result = _resolver(tmp_path, http, tei=None).resolve(source)

    assert result.status == "fulltext"
    assert result.path.endswith(".pdf")
    assert "grobid_unavailable" in result.reason_codes
    assert result.attempts[-1].reason == "grobid_unavailable"


def test_grobid_disabled_leaves_pdf_untouched(tmp_path):
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    result = _resolver(tmp_path, http, grobid_url="").resolve(source)

    assert result.path.endswith(".pdf")
    assert all(attempt.strategy != "grobid_tei" for attempt in result.attempts)
    assert result.reason_codes == []


def test_tei_without_anchors_is_flagged(tmp_path):
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    result = _resolver(tmp_path, http, tei=TEI_WITHOUT_ANCHOR).resolve(source)

    assert result.path.endswith(".xml")
    assert "no_biblio_anchors" in result.reason_codes
    assert result.attempts[-1].reason == "no_biblio_anchors"


def test_xml_fixture_is_not_sent_to_grobid(tmp_path):
    fixture = tmp_path / "fixture.xml"
    fixture.write_text(TEI_TEXT, encoding="utf-8")
    http = FakeHttp({})
    result = _resolver(tmp_path, http).resolve(_source(), fixture_path=str(fixture))

    assert result.status == "fulltext"
    assert result.path == str(fixture)
    assert http.calls == []
    assert result.attempts[0].strategy == "fixture"


# --------------------------------------------------------------- 失败与预算


def test_network_exception_on_one_hop_does_not_crash_run(tmp_path):
    """requests 层的 ConnectionError/ReadTimeout 只让这一跳失败。

    真实事故：raw.githubusercontent.com 读超时抛 ConnectionError，旧版没接住，
    整轮 run 直接崩掉，已下载的材料全丢。
    """
    import requests

    source = _source(
        open_access_pdf="https://example.org/boom.pdf",
        doi="10.18653/v1/2021.acl-long.321",
    )
    failing = requests.ConnectionError("Read timed out")
    resolver = _resolver(
        tmp_path,
        FakeHttp(
            {
                "https://example.org/boom.pdf": failing,
                "https://aclanthology.org/2021.acl-long.321.pdf": (
                    b"%PDF-1.4 fallback",
                    "application/pdf",
                ),
            }
        ),
    )
    result = resolver.resolve(source)
    assert result.status == "fulltext"
    assert "network:ConnectionError" in result.reason_codes or any(
        "network:ConnectionError" in a.reason for a in result.attempts
    )


def test_all_hops_failing_yields_no_fulltext_with_reasons(tmp_path):
    source = _source(
        open_access_pdf="https://example.org/forbidden.pdf",
        doi="10.18653/v1/2021.acl-long.123",
    )
    http = FakeHttp({"https://example.org/forbidden.pdf": HttpError("403", status=403)})
    result = _resolver(tmp_path, http).resolve(source)

    assert result.status == "no_fulltext"
    assert any("paywall" in reason for reason in result.reason_codes)


def test_download_budget_is_enforced(tmp_path):
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    resolver = TeiResolver(
        {"grobid_url": ""},
        http,
        Budget(limits={"max_downloads": 0}),
        download_dir=tmp_path,
    )
    with pytest.raises(BudgetExceeded):
        resolver.resolve(source)


def test_no_http_client_marks_hops_skipped(tmp_path):
    source = _source(open_access_pdf="https://example.org/citer.pdf")
    resolver = TeiResolver({"grobid_url": ""}, None, Budget(limits={}), download_dir=tmp_path)
    result = resolver.resolve(source)

    assert result.status == "no_fulltext"
    assert result.attempts[0].status == "skipped"
    assert result.attempts[0].reason == "no_http_client"


# --------------------------------------------------------------- 留痕


def test_trace_records_each_source(tmp_path):
    """成功路径上的降级信号必须留痕，否则统计看不见。"""
    import json

    source = _source(open_access_pdf="https://example.org/citer.pdf")
    http = FakeHttp({"https://example.org/citer.pdf": (b"%PDF-1.4 raw", "application/pdf")})
    _resolver(tmp_path, http, tei=None).resolve(source)

    lines = (tmp_path / "attempts.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record["source_id"] == "s1"
    assert record["status"] == "fulltext"
    assert record["file"] == "s1.pdf"
    assert record["grobid_enabled"] is True
    assert "grobid_unavailable" in record["reason_codes"]
    assert record["attempts"][-1]["strategy"] == "grobid_tei"


def test_trace_marks_fixture_runs(tmp_path):
    import json

    fixture = tmp_path / "fixture.xml"
    fixture.write_text(TEI_TEXT, encoding="utf-8")
    _resolver(tmp_path, FakeHttp({})).resolve(_source(), fixture_path=str(fixture))

    record = json.loads((tmp_path / "attempts.jsonl").read_text(encoding="utf-8").splitlines()[0])
    assert record["fixture"] is True
    assert record["file"] == "fixture.xml"

def test_normalise_upgrades_plain_http_arxiv_pdf():
    """S2 的 openAccessPdf 常给 http://（80 端口在校园网被丢包），必须升到 https 并补 .pdf。"""
    assert normalise_pdf_url("http://arxiv.org/pdf/2305.06655") == (
        "https://arxiv.org/pdf/2305.06655.pdf"
    )
    assert normalise_pdf_url("https://arxiv.org/abs/2305.06655v2") == (
        "https://arxiv.org/pdf/2305.06655.pdf"
    )


def test_normalise_upgrades_known_https_hosts_only():
    assert normalise_pdf_url("http://aclanthology.org/2021.acl-long.198.pdf") == (
        "https://aclanthology.org/2021.acl-long.198.pdf"
    )
    # 不在白名单里的主机不动它的 scheme
    assert normalise_pdf_url("http://example.org/paper.pdf") == "http://example.org/paper.pdf"
