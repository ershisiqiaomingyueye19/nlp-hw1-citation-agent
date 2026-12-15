"""证据复核：只对四类正向/复用证据做二次审查，判断短引是否支持该结论。

与判定分离：同一模型、两次不同角色的调用。复核否决会降级为 unclear 并写入决策日志。
"""

from __future__ import annotations

from typing import Any

from ..schemas import ContextBundle
from .classifier import POSITIVE_CATEGORIES, Judgment

REVIEWABLE_CATEGORIES = POSITIVE_CATEGORIES | {"data_reuse"}


def apply_review(
    judgment: Judgment,
    bundle: ContextBundle,
    llm: Any,
    *,
    source_id: str = "",
    record_fn: Any = None,
) -> Judgment:
    """复核正向/复用证据。background 等过滤类不做复核（它们本就是"没采用也没比较"，无需二次确认）。"""
    if judgment.category not in REVIEWABLE_CATEGORIES:
        judgment.extra["review_status"] = "not_applicable"
        return judgment
    if llm is None or not getattr(llm, "available", False):
        judgment.extra["review_status"] = "not_run"
        return judgment

    from ..agent.prompts import REVIEW_SYSTEM, review_user_prompt
    from ..ingestion.budget import BudgetExceeded

    try:
        payload = llm.chat_json(
            REVIEW_SYSTEM,
            review_user_prompt(judgment.quote, judgment.category, bundle.text),
        )
    except BudgetExceeded:
        raise
    except Exception as exc:
        # 复核失败不能默认通过：标记 skipped 并留痕
        judgment.extra["review_status"] = "skipped"
        if record_fn:
            record_fn(
                trigger="复核未执行",
                observation=f"{source_id} 的 {judgment.category} 证据复核调用失败：{type(exc).__name__}",
                action="标记 review_status=skipped，报告与 CSV 可见，不静默当作通过",
                before="待复核",
                after="复核未执行",
                phase="review",
            )
        return judgment

    if payload.get("supported") is not False:
        judgment.extra["review_status"] = "passed"
        return judgment

    judgment.extra["review_status"] = "rejected"
    if record_fn:
        record_fn(
            trigger="复核否决",
            observation=f"{source_id} 的短引未能支持类别 {judgment.category}：{payload.get('reason', '')}",
            action="降级为 unclear，不计入正向统计",
            before=judgment.category,
            after="unclear",
            phase="review",
        )
    return Judgment(
        labels={"object": "none", "function": "background", "stance": "unclear"},
        category="unclear",
        quote=judgment.quote,
        reason=f"{judgment.reason}；复核否决：{payload.get('reason', '')}",
        source=judgment.source,
        quote_verified=judgment.quote_verified,
        extra={"review_status": "rejected"},
    )
