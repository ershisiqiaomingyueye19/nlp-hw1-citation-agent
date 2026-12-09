import pytest

from citation_agent.ingestion.budget import BudgetExceeded
from citation_agent.judgment.classifier import Judgment
from citation_agent.judgment.review import apply_review
from citation_agent.schemas import CitationPoint, ContextBundle


class FakeLLM:
    available = True

    def __init__(self, payload=None, error=None):
        self.payload = payload or {}
        self.error = error
        self.calls = 0

    def chat_json(self, system, user):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.payload


def _bundle():
    point = CitationPoint(
        source_id="s1", sentence_id=1, page=1, paragraph=1,
        char_start=0, char_end=20, section_title="Method",
        is_approx=False, matched_ref_id="", sentence="We adopt their method.",
    )
    return ContextBundle(point=point, windows={"±1": point.sentence}, used_level="±1", text=point.sentence)


def _judgment(category="method_adopt"):
    return Judgment(
        labels={"object": "method", "function": "use", "stance": "positive"},
        category=category,
        quote="We adopt their method.",
        reason="test",
        source="llm",
        quote_verified=True,
    )


def test_review_rejection_downgrades_and_records():
    records = []
    llm = FakeLLM(payload={"supported": False, "reason": "短引只说采用，没有正面评价"})
    result = apply_review(
        _judgment(), _bundle(), llm,
        source_id="s1",
        record_fn=lambda **kwargs: records.append(kwargs),
    )
    assert result.category == "unclear"
    assert result.extra["review_status"] == "rejected"
    assert "复核否决" in result.reason
    assert records and records[0]["trigger"] == "复核否决"


def test_review_skips_background():
    llm = FakeLLM(payload={"supported": False})
    result = apply_review(_judgment("background"), _bundle(), llm)
    assert result.category == "background"
    assert llm.calls == 0


def test_review_budget_exceeded_propagates():
    llm = FakeLLM(error=BudgetExceeded("预算耗尽"))
    with pytest.raises(BudgetExceeded):
        apply_review(_judgment(), _bundle(), llm)


def test_review_failure_is_marked_skipped():
    records = []
    llm = FakeLLM(error=RuntimeError("timeout"))
    result = apply_review(
        _judgment(), _bundle(), llm,
        source_id="s1",
        record_fn=lambda **kwargs: records.append(kwargs),
    )
    assert result.category == "method_adopt"
    assert result.extra["review_status"] == "skipped"
    assert records and records[0]["trigger"] == "复核未执行"
