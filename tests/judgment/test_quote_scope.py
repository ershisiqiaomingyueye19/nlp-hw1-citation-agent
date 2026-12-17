from __future__ import annotations

from types import SimpleNamespace

from citation_agent.agent.stages.judge import _quote_touches_trigger

TARGET = SimpleNamespace(
    title="LGESQL: Line Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local Relations",
    year=2021,
    authors=["Lu Chen"],
)

POINT = SimpleNamespace(
    sentence="Since LGESQL is originally developed for single-turn setting, we extend LGESQL to "
    "context-dependent setting."
)


def test_cross_sentence_quote_is_accepted():
    quote = (
        "we choose LGESQL (Cao et al., 2021) as our base model given its superior performance. "
        "Since LGESQL is originally developed for single-turn setting, we extend LGESQL to "
        "contextdependent setting"
    )
    assert _quote_touches_trigger(quote, POINT, TARGET) is True


def test_unrelated_quote_is_rejected():
    quote = "we retain knowledge application and scientific calculation subsets, capping each task"
    assert _quote_touches_trigger(quote, POINT, TARGET) is False


def test_quote_with_target_title_is_accepted():
    quote = "The model is built on the Line Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local Relations"
    assert _quote_touches_trigger(quote, POINT, TARGET) is True