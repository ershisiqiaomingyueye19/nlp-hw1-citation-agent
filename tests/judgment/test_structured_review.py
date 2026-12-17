from __future__ import annotations

import pytest

from citation_agent.ingestion.budget import BudgetExceeded
from citation_agent.judgment.classifier import Judgment, classify
from citation_agent.judgment.review import apply_review
from citation_agent.schemas import CitationPoint, ContextBundle
from citation_agent.utils.text import ends_sentence, extend_quote_to_sentence, verify_quote


class FakeLLM:
    available = True
    model = "fake-model"

    def __init__(self, payload=None, payloads=None, error=None, cached=False):
        self.payload = payload or {}
        self.payloads = list(payloads or [])
        self.error = error
        self.calls = 0
        self.last_cache_hit = cached

    def chat_json(self, system, user):
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.payloads:
            return self.payloads.pop(0)
        return self.payload


def _bundle(sentence="We adopt their method."):
    point = CitationPoint(
        source_id="s1",
        sentence_id=1,
        page=1,
        paragraph=1,
        char_start=0,
        char_end=len(sentence),
        section_title="Method",
        is_approx=False,
        matched_ref_id="",
        sentence=sentence,
    )
    return ContextBundle(point=point, windows={"±1": point.sentence}, used_level="±1", text=sentence)


def _judgment(category="method_adopt", quote="We adopt their method."):
    return Judgment(
        labels={"object": "method", "function": "use", "stance": "positive"},
        category=category,
        quote=quote,
        reason="test",
        source="llm",
        quote_verified=True,
    )


def test_review_structured_rejects_setup_object():
    records = []
    llm = FakeLLM(
        payload={
            "supported": True,
            "cited_object": "setup",
            "relation_check": True,
            "quote_complete": True,
            "reason": "只是遵循其实验设置",
        },
        cached=True,
    )
    result = apply_review(
        _judgment(),
        _bundle("Following (Cao et al., 2021), we employ RAT-SQL as our encoder."),
        llm,
        source_id="s1",
        record_fn=lambda **kwargs: records.append(kwargs),
    )
    assert result.category == "unclear"
    assert result.extra["review_status"] == "rejected"
    assert result.extra["review_cited_object"] == "setup"
    assert result.extra["review_cached"] is True
    assert result.extra["low_confidence"] is True
    assert records and records[0]["trigger"] == "复核否决"


def test_review_structured_passes_method_with_metadata():
    llm = FakeLLM(
        payload={
            "supported": True,
            "cited_object": "method",
            "relation_check": True,
            "quote_complete": True,
            "reason": "明确采用被引模型",
        },
        cached=False,
    )
    result = apply_review(_judgment(), _bundle(), llm, source_id="s1")
    assert result.category == "method_adopt"
    assert result.extra["review_status"] == "passed"
    assert result.extra["review_cited_object"] == "method"
    assert result.extra["review_cached"] is False


def test_review_rejects_incomplete_quote():
    llm = FakeLLM(
        payload={
            "supported": True,
            "cited_object": "method",
            "relation_check": True,
            "quote_complete": False,
            "reason": "短引截断",
        }
    )
    result = apply_review(_judgment(), _bundle(), llm, source_id="s1")
    assert result.category == "unclear"
    assert result.extra["review_status"] == "rejected"
    assert "短引不完整" in result.reason


def test_review_budget_exceeded_propagates():
    llm = FakeLLM(error=BudgetExceeded("预算耗尽"))
    with pytest.raises(BudgetExceeded):
        apply_review(_judgment(), _bundle(), llm)


def test_positive_vote_samples_trigger_only_for_positive_and_mark_disagreement():
    payloads = [
        {
            "object": "method",
            "function": "use",
            "stance": "positive",
            "quote": "We adopt their method.",
            "reason": "采用",
        },
        {
            "object": "none",
            "function": "background",
            "stance": "neutral",
            "quote": "We adopt their method.",
            "reason": "背景",
        },
        {
            "object": "none",
            "function": "background",
            "stance": "neutral",
            "quote": "We adopt their method.",
            "reason": "背景",
        },
    ]
    llm = FakeLLM(payloads=payloads)
    result = classify(
        _bundle(),
        llm,
        verify_text="We adopt their method. Next sentence.",
        vote_samples=1,
        positive_vote_samples=3,
    )
    assert llm.calls == 3
    assert result.category == "background"
    assert result.extra["low_confidence"] is True
    assert result.extra["vote_counts"] == {"method_adopt": 1, "background": 2}


def test_non_positive_does_not_trigger_extra_votes():
    payloads = [
        {
            "object": "none",
            "function": "background",
            "stance": "neutral",
            "quote": "We adopt their method.",
            "reason": "背景",
        }
    ]
    llm = FakeLLM(payloads=payloads)
    result = classify(
        _bundle(),
        llm,
        verify_text="We adopt their method. Next sentence.",
        vote_samples=1,
        positive_vote_samples=3,
    )
    assert llm.calls == 1
    assert result.category == "background"
    assert result.extra.get("low_confidence") is not True


def test_ellipsis_quote_marks_incomplete():
    llm = FakeLLM(
        payload={
            "object": "method",
            "function": "use",
            "stance": "positive",
            "quote": "We adopt ... their method.",
            "cited_object": "method",
            "quote_complete": True,
            "reason": "采用",
        }
    )
    result = classify(_bundle(), llm, verify_text="We adopt ... their method. Next.")
    assert result.extra["quote_complete"] is False


def test_extend_quote_to_sentence_cross_page_or_table():
    document = (
        "Introduction. We choose the LGESQL (Cao et al., 2021) as the downstream\n"
        "Table 4: Results.\n"
        "parser for all experiments. The next sentence."
    )
    quote = "we choose the LGESQL (Cao et al., 2021) as the downstream"
    # 大小写不敏感定位：原文首字母大写也能接上
    extended = extend_quote_to_sentence(quote, document)
    assert extended is not None
    assert ends_sentence(extended)
    assert verify_quote(extended, document)
    assert extended.lower().startswith(quote.lower())
    # 已经是完整句：不再扩展
    assert extend_quote_to_sentence("We adopt their method.", "We adopt their method. Next.") is None
    # 找不到终点：返回 None，由上层标 quote_complete=False
    assert extend_quote_to_sentence("we choose LGESQL as", "we choose LGESQL as") is None


def test_quote_extension_does_not_cross_references():
    document = "We adopt their method References Smith. Next sentence."
    extended = extend_quote_to_sentence("We adopt their method", document)
    assert extended is None or "references" not in extended.lower()
