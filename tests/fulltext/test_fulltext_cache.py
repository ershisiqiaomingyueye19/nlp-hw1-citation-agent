from __future__ import annotations

from citation_agent.fulltext.resolver import FulltextResolver
from citation_agent.ingestion.budget import Budget
from citation_agent.schemas import CitationSource


def test_cached_pdf_with_matching_title_is_reused(tmp_path):
    """上次运行已下载且文首标题对得上的 PDF 直接复用，不再发请求、不耗下载预算。"""
    title = "A Heterogeneous Graph to Abstract Syntax Tree Framework for Text-to-SQL"
    path = tmp_path / "src-abc.pdf"
    path.write_bytes(("%PDF-1.4\n" + title + "\nAuthors: Lu Chen\n").encode("latin-1"))
    resolver = FulltextResolver({}, None, Budget({"max_downloads": 5}), download_dir=tmp_path)
    source = CitationSource(
        source_id="src-abc", title=title, year=2023, open_access_pdf="https://example.org/a.pdf"
    )
    result = resolver.resolve(source)
    assert result.status == "fulltext"
    assert result.path == str(path)
    assert result.attempts[0].strategy == "cache"
    assert result.attempts[0].reason == "cache_hit"


def test_cached_pdf_with_wrong_title_is_not_reused(tmp_path):
    """缓存里的错件（文首不是这篇论文）必须重新走五跳，不能拿来凑数。"""
    path = tmp_path / "src-xyz.pdf"
    path.write_bytes(b"%PDF-1.4\nA completely different paper about databases\n")
    resolver = FulltextResolver({}, None, Budget({"max_downloads": 5}), download_dir=tmp_path)
    source = CitationSource(
        source_id="src-xyz",
        title="A Heterogeneous Graph to Abstract Syntax Tree Framework for Text-to-SQL",
        year=2023,
    )
    result = resolver.resolve(source)
    assert result.status == "no_fulltext"
    assert all(attempt.strategy != "cache" for attempt in result.attempts)