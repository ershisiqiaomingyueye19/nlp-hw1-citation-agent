"""本地全文复用：上一轮下过的 PDF / 解析过的 TEI 不该在复跑里再去下载或重解析。

2026-12-17 的 cache-only 复跑暴露了两条真问题：
1. ``TeiResolver.resolve`` 直接进 ``_fetch_ordered``，把基类的 data/fulltext
   复用整段绕过去了 —— 433 个本地 PDF，一轮仍重下 127 篇；
2. PDF 标题核对只看原始字节，而 PDF 正文流是压缩的，标题常常不在前 4KB，
   于是缓存里完好的文件被判成错件。
这两个测试盯的就是"本地有就不联网"和"标题按首页文字复核"。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from citation_agent.fulltext.parser import load_document
from citation_agent.fulltext.resolver import FulltextResolver
from citation_agent.fulltext.tei_resolver import TeiResolver
from citation_agent.ingestion.budget import Budget
from citation_agent.schemas import CitationSource

TITLE = "A Simple Long-Context Compression Method"


class RecordingHttp:
    """记下所有下载调用；本地复用命中时它应该一条都收不到。"""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.last_was_cached = False

    def get_bytes(self, url, headers=None, **kwargs):  # noqa: ARG002
        self.calls.append(url)
        return b"%PDF-1.4 downloaded", "application/pdf"


def _source(**kwargs) -> CitationSource:
    base = {"source_id": "src-1", "title": TITLE, "year": 2024}
    base.update(kwargs)
    return CitationSource(**base)


def _fake_pdf_with_title(tmp_path, text: str):
    """造一个首页含指定文字的 PDF（只有真 PDF 才过得了 fitz 复核）。"""
    fitz = pytest.importorskip("fitz")
    path = tmp_path / "src-1.pdf"
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), text, fontsize=11)
    doc.save(str(path))
    doc.close()
    return path


def test_reuse_local_accepts_pdf_whose_title_is_only_in_page_text(tmp_path):
    """原始字节里没有标题、首页文字里有 → 必须认成缓存命中，不能再下。"""
    _fake_pdf_with_title(tmp_path, TITLE)
    resolver = FulltextResolver({}, RecordingHttp(), Budget(limits={}), download_dir=tmp_path)

    result = resolver.reuse_local(_source())

    assert result is not None and result.status == "fulltext"
    assert result.attempts[0].strategy == "cache"


def test_reuse_local_rejects_pdf_of_another_paper(tmp_path):
    """缓存里是别人的 PDF（标题对不上）时不能复用，否则会拿错正文去定位引用。"""
    _fake_pdf_with_title(tmp_path, "Completely Different Paper About Databases")
    resolver = FulltextResolver({}, RecordingHttp(), Budget(limits={}), download_dir=tmp_path)

    assert resolver.reuse_local(_source()) is None


def test_tei_resolver_reuses_local_pdf_without_any_network_call(tmp_path):
    """已有本地 PDF 时，resolve 应该直接复用并升级 TEI，一个请求都不发。"""
    _fake_pdf_with_title(tmp_path, TITLE)
    http = RecordingHttp()
    resolver = TeiResolver(
        {"grobid_url": "http://localhost:8070"},
        http,
        Budget(limits={"max_downloads": 50}),
        download_dir=tmp_path,
    )
    resolver.grobid.pdf_to_tei = lambda path: "<TEI/>"  # type: ignore[method-assign]

    result = resolver.resolve(_source())

    assert result.status == "fulltext"
    assert http.calls == []
    assert result.attempts[0].strategy == "cache"


def test_tei_resolver_reuses_existing_tei_without_calling_grobid(tmp_path):
    """上一轮已经解析好的 .xml 直接复用：GROBID 单篇几十秒，重跑不该再排一遍队。"""
    pdf = _fake_pdf_with_title(tmp_path, TITLE)
    tei_path = pdf.with_suffix(".xml")
    tei_path.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body><div>'
        '<p><s n="1">We adopt it.</s></p></div></body></text></TEI>',
        encoding="utf-8",
    )
    resolver = TeiResolver(
        {"grobid_url": "http://localhost:8070"},
        RecordingHttp(),
        Budget(limits={"max_downloads": 50}),
        download_dir=tmp_path,
    )
    called: list[str] = []
    resolver.grobid.pdf_to_tei = lambda path: called.append(str(path)) or None  # type: ignore[method-assign]

    result = resolver.resolve(_source())

    assert result.status == "fulltext"
    assert called == [], "已有 TEI 时不应再调 GROBID"
    assert Path(result.path).suffix == ".xml"
    # 复用到的 TEI 必须真能被解析出句子，否则等于交了个空文件
    assert load_document(result.path, "src-1").sentences

def test_cache_only_local_miss_is_settled_without_any_request(tmp_path):
    """cache-only 且本地库里没有：直接收口，一跳都不试。

    旧行为是"本地没有 → 五跳候选地址逐条查缓存"，每篇四五个 URL，几百篇就是
    上千次磁盘/快照试探，日志刷满 `改用 X 小时前的缓存响应`，时间全花在
    证明"确实没有"上。这条测试数的是 http 被调了几次：必须是 0。
    """
    resolver = TeiResolver(
        {"per_source_seconds": 5},
        RecordingHttp(),
        Budget(limits={}),
        download_dir=tmp_path,
        cache_mode="cache-only",
    )
    result = resolver.resolve(_source(title="Local Library Has No Copy"))
    assert result.status == "no_fulltext"
    assert result.reason_codes == ["cache_only_no_local"]
    assert result.attempts and result.attempts[0].strategy == "local_library"
    assert resolver.http.calls == []


def test_fulltext_resolver_cache_only_local_miss_is_settled_early(tmp_path):
    resolver = FulltextResolver(
        {"per_source_seconds": 5},
        RecordingHttp(),
        Budget(limits={}),
        download_dir=tmp_path,
        cache_mode="cache-only",
    )
    result = resolver.resolve(_source(title="Local Library Has No Copy"))
    assert result.status == "no_fulltext"
    assert result.reason_codes == ["cache_only_no_local"]
    assert resolver.http.calls == []
