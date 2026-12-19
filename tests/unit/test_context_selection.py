"""名额分配与缓存分账的回归：这两条都直接改变"读了哪些语境、能读多少篇"。"""

from __future__ import annotations

from citation_agent.fulltext.context import section_kind, select_points
from citation_agent.ingestion.budget import Budget, spend_call
from citation_agent.schemas import CitationPoint


def _point(sentence_id: int, section: str) -> CitationPoint:
    return CitationPoint(
        source_id="src-x",
        sentence_id=sentence_id,
        page=1,
        paragraph=sentence_id,
        char_start=0,
        char_end=1,
        section_title=section,
        is_approx=False,
        matched_ref_id="",
        sentence=f"sentence {sentence_id}",
    )


def test_section_kind_splits_front_and_body() -> None:
    assert section_kind("1 Introduction") == "front"
    assert section_kind("2. Related Work") == "front"
    assert section_kind("II. Related Works") == "front"
    assert section_kind("3 Method") == "body"
    assert section_kind("Experiments") == "body"
    assert section_kind("4.1 Baselines") == "body"
    assert section_kind("") == "unknown"


def test_select_points_keeps_body_contexts() -> None:
    points = [
        _point(1, "Introduction"),
        _point(2, "Related Work"),
        _point(3, "Method"),
        _point(4, "Experiments"),
    ]
    kept = select_points(points, 2)
    # 保留 1 条前置节做"确实在正文被引"的凭据，另一条名额给方法/实验节
    assert [p.sentence_id for p in kept] == [1, 3]


def test_select_points_falls_back_when_only_front() -> None:
    points = [_point(1, "Introduction"), _point(2, "Related Work"), _point(3, "Background")]
    kept = select_points(points, 2)
    assert [p.sentence_id for p in kept] == [1, 2]


def test_select_points_keeps_all_when_under_budget() -> None:
    points = [_point(1, "Method"), _point(2, "Experiments")]
    assert select_points(points, 2) == points


class _CacheOnlyHttp:
    mode = "cache-only"


class _LiveHttp:
    mode = "network"


def test_cache_only_calls_do_not_consume_quota() -> None:
    budget = Budget(limits={"max_identity_calls": 2})
    for _ in range(50):
        spend_call(budget, _CacheOnlyHttp(), "max_identity_calls")
    assert budget.used["max_identity_calls"] == 50
    assert budget.cached_free["max_identity_calls"] == 50


def test_live_calls_still_stop_at_limit() -> None:
    budget = Budget(limits={"max_identity_calls": 2})
    spend_call(budget, _LiveHttp(), "max_identity_calls")
    spend_call(budget, _LiveHttp(), "max_identity_calls")
    try:
        spend_call(budget, _LiveHttp(), "max_identity_calls")
    except Exception as exc:  # BudgetExceeded
        assert "max_identity_calls" in str(exc)
    else:  # pragma: no cover - 真发请求时必须有上限
        raise AssertionError("联机调用应当被额度掐断")
