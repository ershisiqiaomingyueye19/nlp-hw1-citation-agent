"""目标论文身份：判定必须知道"这句话在说哪篇"。

回归样例来自 live_1218_network_verify 的 E207：
    Despite having only 5 billion parameters, ScreenAI achieved state-of-the-art
    results in multiple UI understanding tasks such as WebSRC and Multipage DocVQA …
目标论文是 WebSRC（评测集），被夸的是 ScreenAI。旧提示词里没有目标身份，
模型把"某系统在本数据集上刷到 SOTA"读成"本文正面评价该数据集"，记为
result_positive。这里锁三件事：目标身份进提示词、基准提及降级、主语自夸不误伤。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.agent.prompts import classify_user_prompt  # noqa: E402
from citation_agent.judgment.classifier import (  # noqa: E402
    Judgment,
    demote_third_party_praise,
)
from citation_agent.schemas import CitationPoint, ContextBundle  # noqa: E402

E207 = (
    "Despite having only 5 billion parameters, ScreenAI achieved state-of-the-art "
    "results in multiple UI understanding tasks such as WebSRC and Multipage DocVQA."
)


def bundle(hint: str = "") -> ContextBundle:
    point = CitationPoint(
        source_id="src-test",
        sentence_id=1,
        page=1,
        paragraph=1,
        char_start=0,
        char_end=len(E207),
        section_title="Introduction",
        is_approx=False,
        matched_ref_id="ref-1",
        sentence=E207,
    )
    return ContextBundle(point=point, windows={"±1": E207}, used_level="±1", text=E207, target_hint=hint)


def make(category: str, quote: str) -> Judgment:
    return Judgment(
        labels={"object": "result", "function": "use", "stance": "positive"},
        category=category,
        quote=quote,
        reason="llm",
        source="llm",
    )


def test_prompt_carries_target_identity():
    prompt = classify_user_prompt(bundle("《WebSRC: A Dataset for Web-Based Structural Reading》"))
    assert "【目标论文】" in prompt
    assert "Web-Based Structural Reading" in prompt
    assert "其他系统不是判定对象" in prompt


def test_prompt_without_hint_stays_unchanged():
    assert "【目标论文】" not in classify_user_prompt(bundle())


def test_benchmark_mention_demotes_result_positive():
    judgment = make("result_positive", E207)
    assert demote_third_party_praise(judgment, ["WebSRC"]) is True
    assert judgment.category == "data_reuse"
    assert judgment.labels == {"object": "data", "function": "use", "stance": "neutral"}
    assert "只作为基准" in judgment.reason


def test_target_as_subject_is_not_demoted():
    # 主语就是目标数据集本身：这是真的在评价它，不能降级。
    quote = "WebSRC provides a challenging benchmark for structural reading comprehension."
    judgment = make("result_positive", quote)
    assert demote_third_party_praise(judgment, ["WebSRC"]) is False
    assert judgment.category == "result_positive"


def test_no_target_terms_is_noop():
    judgment = make("result_positive", E207)
    assert demote_third_party_praise(judgment, None) is False
