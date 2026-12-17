"""跨代表作轮转配额与生态检索关键词的回归测试。"""

from __future__ import annotations

from citation_agent.agent.orchestrator import _round_robin_pairs
from citation_agent.impact.ecosystem import keyword_for


class _T:
    def __init__(self, name: str) -> None:
        self.name = name


class _S:
    def __init__(self, name: str) -> None:
        self.name = name


def test_round_robin_gives_every_representative_a_first_slot() -> None:
    a, b = _T("a"), _T("b")
    pairs = [(a, [_S("a1"), _S("a2"), _S("a3")]), (b, [_S("b1")])]
    order = [src.name for _, srcs in _round_robin_pairs(pairs) for src in srcs]
    assert order == ["a1", "b1", "a2", "a3"]


def test_round_robin_keeps_inner_priority() -> None:
    a = _T("a")
    pairs = [(a, [_S("first"), _S("second")])]
    order = [src.name for _, srcs in _round_robin_pairs(pairs) for src in srcs]
    assert order == ["first", "second"]


def test_round_robin_skips_empty_buckets() -> None:
    a, b = _T("a"), _T("b")
    order = [(t.name, s.name) for t, srcs in _round_robin_pairs([(a, []), (b, [_S("b1")])]) for s in srcs]
    assert order == [("b", "b1")]


def test_keyword_prefers_leading_acronym() -> None:
    assert keyword_for("LGESQL: Line Graph Enhanced Text-to-SQL Model") == "LGESQL"
    assert keyword_for("WebSRC: A Dataset for Web-Based Structural Reading") == "WebSRC"


def test_keyword_skips_function_words() -> None:
    kw = keyword_for("A Heterogeneous Graph to Abstract Syntax Tree Framework for Text-to-SQL")
    assert kw == "Heterogeneous Graph Abstract Syntax"