"""引用关系判定：三维标签（对象 / 功能 / 立场）→ 可解释类别。"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from ..schemas import ContextBundle
from ..utils.text import verify_quote

OBJECTS = ("method", "data", "result", "none")
FUNCTIONS = ("use", "extend", "compare", "background")
STANCES = ("positive", "neutral", "negative", "unclear")
CITED_OBJECTS = ("method", "data", "result", "setup", "background", "none", "other", "")

POSITIVE_CATEGORIES = {"method_adopt", "method_extend", "result_positive"}
CATEGORIES = (
    "method_adopt",
    "method_extend",
    "result_positive",
    "data_reuse",
    "comparison",
    "background",
    "negative",
    "unclear",
)

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "data": ("dataset", "data set", "corpus", "benchmark", "数据集", "语料", "评测集"),
    "result": (
        "result",
        "accuracy",
        "finding",
        "gain",
        "evaluation",
        "结果",
        "准确率",
    ),
    "method": ("method", "approach", "model", "framework", "algorithm", "方法", "模型", "框架", "算法"),
    "extend": ("extend", "build on", "built upon", "further", "improve", "enhance", "augment", "扩展", "改进", "基于", "进一步"),
    "compare": (
        "baseline",
        "comparison",
        "compared",
        "compare",
        "contrast",
        "outperform",
        "better than",
        "worse than",
        "relative to",
        "lower latency",
        "more efficient",
        "对比",
        "优于",
        "差于",
    ),
    "background": (
        "related work",
        "prior work",
        "recent works",
        "recent advances",
        "earlier research",
        "line of work",
        "growing interest",
        "the field has",
        "researchers have",
        "has been proposed",
        "have been proposed",
        "attracted much attention",
        "rapid progress",
        "background",
        "相关工作",
        "背景",
        "近年来",
    ),
    "positive": (
        "effective",
        "efficient",
        "promising",
        "significant",
        "outperform",
        "improvement",
        "gain",
        "strong",
        "impressive",
        "convincing",
        "robust",
        "better",
        "higher",
        "state-of-the-art",
        "有效",
        "高效",
        "显著",
        "简洁",
    ),
    "negative": (
        "limitation",
        "fail",
        "degrade",
        "worse",
        "drawback",
        "unstable",
        "ineffective",
        "underperform",
        "cannot",
        "suffer",
        "局限",
        "失败",
        "下降",
        "不足",
    ),
}

# 只有“指向别处”的句子判为 unclear，避免把正常背景句误伤
_UNCLEAR_CUES = (
    "see [",
    "refer to",
    "referred to",
    "for details",
    "omit the details",
    "beyond the scope",
    "references therein",
    "additional information",
    "discusses related topics",
    "further discussion",
)


@dataclass
class Judgment:
    labels: dict[str, str]
    category: str
    quote: str
    reason: str
    source: str
    quote_verified: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


def export_category(labels: dict[str, str]) -> str:
    """三维标签 → 导出类别。

    顺序很重要：先处理立场与“对比”，避免 object 判错时把对比类整批压成背景。
    """
    obj = labels.get("object", "none")
    func = labels.get("function", "background")
    stance = labels.get("stance", "unclear")

    if stance == "negative":
        return "negative"
    if stance == "unclear":
        return "unclear"
    if func == "compare":
        return "comparison"
    if obj == "data" and func == "use":
        return "data_reuse"
    if func == "background":
        return "background"
    if obj == "method" and func == "use":
        return "method_adopt"
    if obj == "method" and func == "extend":
        return "method_extend"
    if stance == "positive" and obj != "none":
        return "result_positive"
    # object 未知且不是对比/背景：材料不足，回 unclear，不硬塞进 background
    return "unclear"


def _contains(text: str, key: str) -> bool:
    return any(word in text for word in _KEYWORDS[key])


def heuristic_classify(bundle: ContextBundle) -> Judgment:
    """无 LLM 时的确定性基线。仅用于 smoke test 与降级。"""
    text = bundle.text.lower()

    # 仅指向别处的句子：材料不足，判 unclear
    if any(cue in text for cue in _UNCLEAR_CUES):
        labels = {"object": "none", "function": "background", "stance": "unclear"}
        return Judgment(
            labels=labels,
            category="unclear",
            quote=bundle.point.sentence,
            reason="关键词基线：句子仅指向别处，未提供可判定内容",
            source="heuristic",
            extra={"cited_object": "", "quote_complete": True, "classify_cached": False},
        )

    obj = "none"
    if _contains(text, "data"):
        obj = "data"
    elif _contains(text, "result"):
        obj = "result"
    elif _contains(text, "method"):
        obj = "method"

    if _contains(text, "extend"):
        func = "extend"
    elif _contains(text, "compare"):
        func = "compare"
    elif _contains(text, "background"):
        func = "background"
    else:
        func = "use"

    if _contains(text, "negative"):
        stance = "negative"
    elif _contains(text, "positive"):
        stance = "positive"
    else:
        stance = "neutral"

    labels = {"object": obj, "function": func, "stance": stance}
    return Judgment(
        labels=labels,
        category=export_category(labels),
        quote=bundle.point.sentence,
        reason="关键词基线判定（未使用 LLM）",
        source="heuristic",
        extra={"cited_object": "", "quote_complete": True, "classify_cached": False},
    )


def _validate_labels(data: dict[str, Any]) -> dict[str, str] | None:
    labels = {
        "object": str(data.get("object", "")).lower(),
        "function": str(data.get("function", "")).lower(),
        "stance": str(data.get("stance", "")).lower(),
    }
    if labels["object"] not in OBJECTS:
        return None
    if labels["function"] not in FUNCTIONS:
        return None
    if labels["stance"] not in STANCES:
        return None
    return labels


# 兜底提示词 = 正式提示词 + 一条短引约束。之前这里另写了一份精简版，
# 把 9 条边界规则全丢了，导致同一条语境在兜底时被判成 background；
# 现在只加约束、不改判定规则，两轮的标签才可比。
_QUOTE_FALLBACK_RULE = """
短引兜底约束（本次必须遵守）：
quote 必须逐字取自给定上下文：从【引用句】里原样复制一个能支撑判断的最短连续片段；
若某个片段抄不准，就整句复制【引用句】。不得改写、不得省略词、不得拼接跨句内容。"""


def _fallback_classify_system() -> str:
    from ..agent.prompts import CLASSIFY_SYSTEM

    return CLASSIFY_SYSTEM + _QUOTE_FALLBACK_RULE


def _judgment_from_payload(
    payload: dict[str, Any],
    bundle: ContextBundle,
    verify_text: str | None,
    *,
    relaxed_quote: bool = False,
    classify_cached: bool = False,
) -> Judgment | None:
    """把模型回复校验成 Judgment。

    批量判定与逐条判定共用这一段：标签是否合法、短引能否在原文字面回查，
    两条路径的判据必须完全一致，否则同一个模型答出来的东西会因为"走哪条路"而不同。
    """
    labels = _validate_labels(payload)
    quote = str(payload.get("quote", "")).strip()
    if labels is None or not quote:
        return None
    verified = True
    if verify_text is not None and not verify_quote(quote, verify_text):
        if not relaxed_quote:
            return None
        # 兜底：模型改写过的短引一律不采信，直接退回触发句本身。
        # 触发句一定在原文里，既能通过回查，也如实反映"我们读的是这一句"。
        quote = bundle.point.sentence
        verified = verify_quote(quote, verify_text)
        if not verified:
            return None
    cited_object = str(payload.get("cited_object", "") or "").strip().lower()
    if cited_object not in CITED_OBJECTS:
        cited_object = "other"
    raw_complete = payload.get("quote_complete", True)
    if isinstance(raw_complete, str):
        quote_complete = raw_complete.strip().lower() not in {"false", "0", "no", "否"}
    else:
        quote_complete = bool(raw_complete)
    if "..." in quote or "…" in quote:
        quote_complete = False
    return Judgment(
        labels=labels,
        category=export_category(labels),
        quote=quote,
        reason=str(payload.get("reason", "")),
        source="llm_fallback" if relaxed_quote else "llm",
        quote_verified=verified,
        extra={
            "cited_object": cited_object,
            "quote_complete": quote_complete,
            "classify_cached": classify_cached,
        },
    )


def _llm_judgment(
    bundle: ContextBundle,
    llm: Any,
    verify_text: str | None,
    *,
    relaxed_quote: bool = False,
    prefetch_key: tuple[str, str, int] | None = None,
) -> Judgment | None:
    """单次 LLM 判定；输出不合法或短引无法回查时返回 None。

    prefetch_key 命中时先用批量判定已经拿到的答案，校验不过再照常真发请求：
    批量只省调用次数，不放松任何一条校验。
    relaxed_quote=True 是第三次兜底：短引被改写时退回触发句本身（必在原文），
    只用 LLM 给的三维标签，不再接受改写过的短引。
    """
    from ..agent.prompts import CLASSIFY_SYSTEM, classify_user_prompt

    if prefetch_key is not None:
        from . import prefetch

        cached_payload = prefetch.peek(prefetch_key)
        if cached_payload is not None:
            taken = _judgment_from_payload(
                cached_payload,
                bundle,
                verify_text,
                relaxed_quote=relaxed_quote,
                classify_cached=False,
            )
            if taken is not None:
                prefetch.take(prefetch_key)
                taken.extra = {**taken.extra, "batch_prefetched": True}
                return taken

    system = _fallback_classify_system() if relaxed_quote else CLASSIFY_SYSTEM
    # 并发判定时 last_cache_hit 会被别的线程覆盖，优先用 chat_json_meta 的返回值标记 provenance
    chat_meta = getattr(llm, "chat_json_meta", None)
    if callable(chat_meta):
        payload, classify_cached = chat_meta(system, classify_user_prompt(bundle))
    else:
        payload = llm.chat_json(system, classify_user_prompt(bundle))
        classify_cached = bool(getattr(llm, "last_cache_hit", False))
    return _judgment_from_payload(
        payload,
        bundle,
        verify_text,
        relaxed_quote=relaxed_quote,
        classify_cached=classify_cached,
    )


def _majority(votes: list[Judgment]) -> Judgment | None:
    """多数投票；票数并列记 unclear，避免硬选一个；有分歧标 low_confidence。"""
    counts = Counter(vote.category for vote in votes)
    if not counts:
        return None
    top = max(counts.values())
    winners = [category for category, count in counts.items() if count == top]
    if len(winners) > 1:
        return Judgment(
            labels={"object": "none", "function": "background", "stance": "unclear"},
            category="unclear",
            quote=votes[0].quote,
            reason=f"多次采样投票并列: {dict(counts)}",
            source="llm",
            quote_verified=votes[0].quote_verified,
            extra={
                **votes[0].extra,
                "low_confidence": True,
                "vote_counts": dict(counts),
                "classify_cached": all(
                    bool(v.extra.get("classify_cached")) for v in votes
                ),
            },
        )
    winner = winners[0]
    chosen = next(vote for vote in votes if vote.category == winner)
    if len(counts) > 1:
        chosen.extra = {
            **chosen.extra,
            "low_confidence": True,
            "vote_counts": dict(counts),
        }
    return chosen


def _sample_judgments(
    bundle: ContextBundle,
    llm: Any,
    verify_text: str | None,
    count: int,
    *,
    prefetch_key: tuple[str, str, int] | None = None,
) -> tuple[list[Judgment], Judgment | None]:
    """采样 count 次；单次 LLM 异常立即返回 heuristic 兜底（与旧行为一致）。

    只有首票的第一次尝试允许用批量预取答案：多票采样本来就是"再看一遍"，
    后面的票必须真发请求，否则投票等于自己跟自己对。
    """
    from ..ingestion.budget import BudgetExceeded

    votes: list[Judgment] = []
    for sample in range(max(1, count)):
        for _attempt in range(2):
            try:
                judgment = _llm_judgment(
                    bundle,
                    llm,
                    verify_text,
                    prefetch_key=(
                        prefetch_key if (sample == 0 and _attempt == 0) else None
                    ),
                )
            except BudgetExceeded:
                raise
            except Exception as exc:  # LLM 不可用时降级为 heuristic，而不是让整条流水线崩溃
                fallback = heuristic_classify(bundle)
                if verify_text is not None:
                    fallback.quote_verified = verify_quote(fallback.quote, verify_text)
                fallback.reason += f"；LLM 调用失败({type(exc).__name__})，已降级"
                fallback.extra = {
                    **fallback.extra,
                    "classify_cached": False,
                    "low_confidence": True,
                }
                return votes, fallback
            if judgment is not None:
                votes.append(judgment)
                break
    return votes, None


def classify(
    bundle: ContextBundle,
    llm: Any | None = None,
    verify_text: str | None = None,
    *,
    vote_samples: int = 1,
    positive_vote_samples: int = 1,
    target_terms: list[str] | None = None,
    prefetch_key: tuple[str, str, int] | None = None,
) -> Judgment:
    """优先 LLM 判定；短引必须能在原文中找到，否则判 unclear（重试一次）。

    vote_samples > 1 时对同一语境多次采样并多数投票，票数并列记 unclear。
    positive_vote_samples > 1 时，首票为正向类别的条目自动追加采样并多数投票，
    避免对全部背景证据都多花调用，同时降低正向证据的判强风险。
    prefetch_key 指向批量判定提前拿到的答案：命中且校验通过就用它当首票，
    否则这里会照常发一次真实请求。
    预算耗尽（BudgetExceeded）必须向上抛，由编排层收口，不能静默降级。
    """
    if llm is None or not getattr(llm, "available", False):
        judgment = heuristic_classify(bundle)
        if verify_text is not None:
            judgment.quote_verified = verify_quote(judgment.quote, verify_text)
            if not judgment.quote_verified:
                judgment.labels = {"object": "none", "function": "background", "stance": "unclear"}
                judgment.category = "unclear"
                judgment.reason += "；短引未通过原文子串校验"
        return judgment

    from ..ingestion.budget import BudgetExceeded

    requested = max(1, int(vote_samples or 1))
    votes, fallback = _sample_judgments(
        bundle, llm, verify_text, requested, prefetch_key=prefetch_key
    )
    if fallback is not None:
        return fallback

    if not votes:
        # 第三次降级：放宽 quote 要求，只校验三维标签
        try:
            relaxed = _llm_judgment(bundle, llm, verify_text, relaxed_quote=True)
            if relaxed is not None:
                return relaxed
        except BudgetExceeded:
            raise
        except Exception:
            pass
        return Judgment(
            labels={"object": "none", "function": "background", "stance": "unclear"},
            category="unclear",
            quote=bundle.point.sentence,
            reason="LLM 输出不合法或短引无法回原文，降级为 unclear",
            source="llm",
            # 退回来的短引就是语境原句，仍可回查；标 False 会让报告层把整条证据剔除，
            # 反而丢掉一个真实存在的支持单元（run22 的 E43 就是这样没的）。
            quote_verified=(
                verify_quote(bundle.point.sentence, verify_text)
                if verify_text is not None
                else False
            ),
            extra={"cited_object": "", "quote_complete": True, "classify_cached": False},
        )

    if len(votes) < requested:
        votes[0].extra = {**votes[0].extra, "low_confidence": True}

    # 正向条目追加多票：只有首票已经是正向类别才加采样，背景类不付额外调用成本。
    if (
        requested == 1
        and positive_vote_samples > 1
        and votes[0].category in POSITIVE_CATEGORIES
    ):
        extra_votes, fallback2 = _sample_judgments(
            bundle, llm, verify_text, positive_vote_samples - 1
        )
        if fallback2 is not None:
            votes[0].extra = {**votes[0].extra, "low_confidence": True}
        else:
            votes.extend(extra_votes)
            if len(votes) < positive_vote_samples:
                votes[0].extra = {**votes[0].extra, "low_confidence": True}

    if len(votes) > 1:
        result = _majority(votes) or votes[0]
    else:
        result = votes[0]
    demote_third_party_praise(result, target_terms)
    return result


# 目标论文只作为"任务/基准"出现时的介词前缀。句子主语是另一个系统时，
# 这句夸的是那个系统，不是本文对目标论文的评价（E207：ScreenAI 在 WebSRC
# 等任务上取得 SOTA，WebSRC 是评测集，不是被夸的对象）。
_BENCHMARK_PREPOSITION = re.compile(
    r"(?:\bon|\bin|\bsuch as|\bincluding|\bamong|\bvia|\busing|\bwith|\bacross|"
    r"\bbenchmarks? such as|\bevaluated on|\btested on|\bresults on)\s+"
    r"(?:the\s+|a\s+|an\s+)?$",
    re.IGNORECASE,
)


def _mention_is_benchmark(quote: str, term: str) -> bool:
    flat = " ".join((quote or "").split())
    if not flat or not term:
        return False
    for match in re.finditer(re.escape(term), flat, re.IGNORECASE):
        prefix = flat[max(0, match.start() - 40) : match.start()]
        if _BENCHMARK_PREPOSITION.search(prefix):
            return True
    return False


def demote_third_party_praise(judgment: Judgment, target_terms: list[str] | None) -> bool:
    """正向类别里，目标只作基准/任务名出现时，降为 data_reuse。

    只在两个条件同时成立时改判：类别是正向（result_positive 等），且短引里目标
    标题紧跟 on / such as / including / evaluated on 一类介词。短引与标签原样
    保留，供复核；改判原因写进 reason，报告里能看出"为什么不是正面评价"。
    """
    if not target_terms or judgment.category not in POSITIVE_CATEGORIES:
        return False
    if not any(_mention_is_benchmark(judgment.quote, term) for term in target_terms):
        return False
    before = judgment.category
    judgment.category = "data_reuse"
    judgment.labels = {"object": "data", "function": "use", "stance": "neutral"}
    judgment.reason = (
        f"{judgment.reason}（目标论文只作为基准/任务名出现，"
        f"{before} 改判 data_reuse）"
    )
    return True


# 主语规则：句子在介绍"被引论文自己做了什么"，还是"本文对它做了什么"。
# 引用标记（作者-年份 / 编号）出现在句首主语位置，且整句没有任何第一人称或
# 本文指向时，按描述处理——这类句子不能算引用者的方法采用或扩展。
_CITED_WORK_MARKERS = (
    re.compile(r"\bet\s+al\.?\s*\(?\s*(?:19|20)\d{2}", re.IGNORECASE),
    re.compile(r"\bin\s*\[\d+(?:\s*[,，]\s*\d+)*\]", re.IGNORECASE),
    re.compile(r"^\s*\[\d+\]", re.IGNORECASE),
)
_SELF_MARKERS = re.compile(
    r"\b(we|our|ours|us|this paper|this work|this study|the proposed|we propose|"
    r"we present|we build|we adopt|we extend|we use|we follow)\b"
    r"|本文|我们|本研究|该文提出",
    re.IGNORECASE,
)


def demote_cited_work_description(judgment: Judgment) -> bool:
    """把"描述被引论文自身"的句子从 method_adopt / method_extend 改为 background。

    实例：`Cao et al. (2021) further improve relations modeling by line graph
    neural networks.` 与 `In [69], multidimensional attention is used to extend
    graph attention networks for dialogue state tracking.`——两句的主语都是被引
    论文，是相关工作介绍，不是引用者在采用或扩展它的方法。

    只在同时满足三条时改判，避免误伤"our model extends X""the proposed method
    adopts X"这类真正的正向表述：类别属于 method 类正向、句子没有第一人称/本文
    标记、句子带被引论文的引用标记。改判只降类别，短引与标签原样保留，供复核。
    """
    if judgment.category not in {"method_adopt", "method_extend"}:
        return False
    quote = " ".join((judgment.quote or "").split())
    if not quote or _SELF_MARKERS.search(quote):
        return False
    if not any(pattern.search(quote) for pattern in _CITED_WORK_MARKERS):
        return False
    before = judgment.category
    judgment.category = "background"
    judgment.labels = {**judgment.labels, "function": "background"}
    judgment.reason = f"{judgment.reason}；主语是被引论文而非本文，{before} 改为 background"
    judgment.extra = {
        **judgment.extra,
        "subject_rule": "cited_work_description",
        "subject_rule_from": before,
    }
    return True
