"""单篇来源的时间闸：一篇慢站不能把整轮预算吃光。"""

from __future__ import annotations

from citation_agent.fulltext import resolver as resolver_module
from citation_agent.fulltext.resolver import FulltextResolver
from citation_agent.ingestion.budget import Budget
from citation_agent.schemas import CitationSource
from citation_agent.utils.http import HttpError


class _FailHttp:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def get_bytes(self, url, headers=None, **kwargs):
        self.calls.append(url)
        raise HttpError("forbidden", status=403)


def _source() -> CitationSource:
    return CitationSource(
        source_id="src-slow",
        title="Slow Paper",
        year=2024,
        doi="10.1234/slow",
        homepage="https://example.org/slow.pdf",
        open_access_pdf="https://example.org/slow-oa.pdf",
    )


def test_source_level_deadline_skips_remaining_hops(tmp_path, monkeypatch):
    clock = iter([0.0, 10.0, 1000.0, 1000.0, 1000.0, 1000.0])
    monkeypatch.setattr(resolver_module.time, "monotonic", lambda: next(clock, 1000.0))

    http = _FailHttp()
    resolver = FulltextResolver(
        config={"per_source_seconds": 90, "max_bytes_mb": 80},
        http=http,
        budget=Budget(limits={"max_downloads": 10}),
        download_dir=tmp_path,
    )
    result = resolver.resolve(_source())

    assert result.status == "no_fulltext"
    assert "budget:source" in result.reason_codes
    assert len(http.calls) == 1, "超时后的跳应直接跳过，不再发请求"