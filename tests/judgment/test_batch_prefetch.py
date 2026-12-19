"""批量判定与本地预筛选：只省调用次数，不改任何一条的校验与降级路径。

这里要钉住的三件事：
1. 合并请求拿到的答案能被逐条判定直接采信，不再多发一次请求；
2. 合并请求答歪了（结构不对）时返回 0，调用方照常逐条请求，不会丢证据；
3. 预筛选只在"标题词、作者-年份、引用标记全都没有"时才跳过，命中任一就照常送模型。
"""

from __future__ import annotations

from types import SimpleNamespace

from citation_agent.judgment import prefetch
from citation_agent.judgment.classifier import classify
from citation_agent.judgment.prefilter import should_skip
from citation_agent.schemas import CitationPoint, ContextBundle


class _FakeLLM:
    """够用的假客户端：只记调用次数，固定回一个 payload。"""

    available = True

    def __init__(self, payload) -> None:
        self.payload = payload
        self.calls = 0

    def chat_json_meta(self, system: str, user: str):
        self.calls += 1
        return self.payload, False

    def chat_json(self, system: str, user: str):
        self.calls += 1
        return self.payload


def _bundle(sentence: str, text: str, *, sentence_id: int = 1, ref_id: str = "cite_7"):
    point = CitationPoint(
        source_id="src-1",
        sentence_id=sentence_id,
        page=3,
        paragraph=2,
        char_start=10,
        char_end=120,
        section_title="Experiments",
        is_approx=False,
        matched_ref_id=ref_id,
        sentence=sentence,
    )
    return ContextBundle(point=point, windows={"1": text}, used_level="1", text=text)


def _item(quote: str, function: str = "use") -> dict:
    return {
        "object": "method",
        "function": function,
        "stance": "neutral",
        "quote": quote,
        "cited_object": "method",
        "quote_complete": True,
        "reason": "测试",
    }


def test_batch_answer_is_reused_without_another_call() -> None:
    prefetch._reset_for_tests()
    first = _bundle("We use LGESQL as our base model.", "We use LGESQL as our base model.", sentence_id=1)
    second = _bundle(
        "We compare with LGESQL on Spider.",
        "We compare with LGESQL on Spider.",
        sentence_id=2,
    )
    llm = _FakeLLM(
        {
            "items": [
                {"id": 1, **_item("We use LGESQL as our base model")},
                {"id": 2, **_item("We compare with LGESQL", function="compare")},
            ]
        }
    )
    keys = [
        prefetch.point_key("src-1", first.point, 1),
        prefetch.point_key("src-1", second.point, 1),
    ]
    assert prefetch.request_batch([first, second], keys, llm) == 2
    assert llm.calls == 1, "两条候选只该发一次合并请求"

    judged = classify(first, llm, verify_text=first.text, prefetch_key=keys[0])
    assert judgment_ok(judged, "use")
    assert llm.calls == 1, "命中预取答案后不该再发请求"
    assert judged.extra["batch_prefetched"] is True

    judged2 = classify(second, llm, verify_text=second.text, prefetch_key=keys[1])
    assert judgment_ok(judged2, "compare")


def judgment_ok(judgment, function: str) -> bool:
    return bool(judgment is not None and judgment.labels.get("function") == function)


def test_batch_payload_miss_returns_zero_and_falls_back() -> None:
    prefetch._reset_for_tests()
    first = _bundle("We use LGESQL.", "We use LGESQL.", sentence_id=1)
    second = _bundle("We use LGESQL too.", "We use LGESQL too.", sentence_id=2)
    # 端点回了结构不对的东西：批量层必须认栽返回 0，让调用方逐条重判
    llm = _FakeLLM({"oops": 1})
    keys = [
        prefetch.point_key("src-1", first.point, 1),
        prefetch.point_key("src-1", second.point, 1),
    ]
    assert prefetch.request_batch([first, second], keys, llm) == 0
    assert prefetch.stats()["failed"] == 1
    assert prefetch.peek(keys[0]) is None


def test_single_point_is_not_batched() -> None:
    prefetch._reset_for_tests()
    only = _bundle("We use LGESQL.", "We use LGESQL.")
    llm = _FakeLLM({"items": [{"id": 1, **_item("We use LGESQL")}]})
    keys = [prefetch.point_key("src-1", only.point, 1)]
    assert prefetch.request_batch([only], keys, llm) == 0
    assert llm.calls == 0, "一条候选不值得单发一次合并请求"


def test_prefilter_requires_all_three_anchors_missing() -> None:
    target = SimpleNamespace(
        title="LGESQL Graph Enhanced Text-to-SQL Model", authors=["Cao"], year=2021
    )
    unrelated = _bundle(
        "Recent studies have explored several directions.", "Recent studies have explored several directions.",
        ref_id="cite_9",
    )
    assert should_skip(unrelated, target, unrelated.point)[0] is True

    with_title = _bundle("We use LGESQL here.", "We use LGESQL here.")
    assert should_skip(with_title, target, with_title.point)[0] is False

    with_author_year = _bundle("Following Cao (2021), we build it.", "Following Cao (2021), we build it.")
    assert should_skip(with_author_year, target, with_author_year.point)[0] is False

    with_marker = _bundle("See [7] for details.", "See [7] for details.", ref_id="cite_7")
    assert should_skip(with_marker, target, with_marker.point)[0] is False
