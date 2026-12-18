"""证据复核：只对四类正向/复用证据做二次审查，判断短引是否支持该结论。

与判定分离：同一模型、两次不同角色的调用。复核否决会降级为 unclear 并写入决策日志。
"""

from __future__ import annotations

from typing import Any

from ..schemas import ContextBundle
from .classifier import POSITIVE_CATEGORIES, Judgment

REVIEWABLE_CATEGORIES = POSITIVE_CATEGORIES | {"data_reuse"}
ALLOWED_CITED_OBJECT = {
    "method_adopt": {"method"},
    "method_extend": {"method"},
    "result_positive": {"result"},
    "data_reuse": {"data"},
}


def _truthy(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() not in {"false", "0", "no", "否"}
    return bool(value)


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
        # 并发复核时不能用共享的 last_cache_hit 判断本次是否命中缓存
        chat_meta = getattr(llm, "chat_json_meta", None)
        if callable(chat_meta):
            payload, _review_cached = chat_meta(
                REVIEW_SYSTEM,
                review_user_prompt(judgment.quote, judgment.category, bundle.text, getattr(bundle, "target_hint", "")),
            )
        else:
            payload = llm.chat_json(
                REVIEW_SYSTEM,
                review_user_prompt(judgment.quote, judgment.category, bundle.text, getattr(bundle, "target_hint", "")),
            )
            _review_cached = bool(getattr(llm, "last_cache_hit", False))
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

    cached = _review_cached
    cited_object = str(payload.get("cited_object", "") or "").strip().lower()
    relation_check = _truthy(payload.get("relation_check"), default=True)
    quote_complete = _truthy(payload.get("quote_complete"), default=True)
    reason = str(payload.get("reason", "") or "")
    allowed = ALLOWED_CITED_OBJECT.get(judgment.category, set())

    # 旧响应只有 supported 字段时保持兼容；有结构化字段时按“被引对象/关系/短引完整”三重闸门。
    reject_reason = ""
    if payload.get("supported") is False:
        reject_reason = reason or "复核判定 short quote 不支持该类别"
    elif cited_object and allowed and cited_object not in allowed:
        reject_reason = (
            f"被引对象为 {cited_object}，而类别 {judgment.category} 需要 "
            f"{'/'.join(sorted(allowed))}（{reason or '对象不一致'}）"
        )
    elif not relation_check:
        reject_reason = f"被引对象与结论关系不成立（{reason or 'relation_check=false'}）"
    elif not quote_complete:
        reject_reason = f"短引不完整，无法构成可独立阅读的命题（{reason or 'quote_complete=false'}）"

    review_meta = {
        "review_cited_object": cited_object,
        "review_relation_check": relation_check,
        "review_quote_complete": quote_complete,
        "review_reason": reason,
        "review_cached": cached,
    }
    if not reject_reason:
        judgment.extra = {**judgment.extra, "review_status": "passed", **review_meta}
        return judgment

    judgment.extra["review_status"] = "rejected"
    if record_fn:
        record_fn(
            trigger="复核否决",
            observation=f"{source_id} 的短引未能支持类别 {judgment.category}：{reject_reason}",
            action="降级为 unclear，不计入正向统计",
            before=judgment.category,
            after="unclear",
            phase="review",
        )
    return Judgment(
        labels={"object": "none", "function": "background", "stance": "unclear"},
        category="unclear",
        quote=judgment.quote,
        reason=f"{judgment.reason}；复核否决：{reject_reason}",
        source=judgment.source,
        quote_verified=judgment.quote_verified,
        extra={"review_status": "rejected", **review_meta, "low_confidence": True},
    )
