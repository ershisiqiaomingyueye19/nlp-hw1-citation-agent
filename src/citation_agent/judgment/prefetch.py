"""批量判定：把同一篇代表作的多条候选合并进一次模型请求。

为什么要单独一层：逐条判定的后处理（短引回查、unclear 扩窗、benchmark 降级、
四类证据复核）一条都不能省，所以这里只干一件事——**提前把首轮的模型答案拿到手**。
答案按 (来源, 引用句, 窗口档位) 存起来，真正的 `classify` 命中就用；没命中、
解析不全、标签非法、短引回查不过，一律照常逐条请求。

于是批量的最坏结果只是"多花了一次合并请求"，绝不会让某条证据因为批量而消失：
每条仍然走原来的校验与降级路径。
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from typing import Any

# key = (source_id, 引用句标识, 窗口档位)
_STORE: dict[tuple[str, str, int], dict[str, Any]] = {}
_LOCK = threading.Lock()

_STATS = {
    "batches": 0,      # 发出的合并请求数
    "submitted": 0,    # 提交进合并请求的候选条数
    "answered": 0,     # 合并请求里解析成功、写进表里的条数
    "used": 0,         # 真正被 classify 取走并采信的条数
    "failed": 0,       # 合并请求整体失败（回退逐条）
}

_BATCH_RULE = """
本次是批量标注：一次给多条引用句，每条独立按上面的规则判。
只输出一个 JSON 对象，形如
{"items":[{"id":1,"object":"method","function":"use","stance":"positive",
"quote":"逐字取自该条上下文的最短片段","cited_object":"method","quote_complete":true,
"reason":"一句话"}]}
必须与输入条数一一对应，id 就是输入里的编号；quote 只能取自该条自己的上下文，
不得跨条拼接、不得改写。某条判不了就给 object=none、function=background、stance=unclear。"""


def _point_id(point: Any) -> str:
    """引用句的稳定标识：优先用句子 id，没有就按句子文本取摘要。"""
    sid = str(getattr(point, "sentence_id", "") or "").strip()
    if sid:
        return sid
    text = str(getattr(point, "sentence", "") or "")
    return "s-" + hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def point_key(source_id: str, point: Any, level: int | str) -> tuple[str, str, int]:
    try:
        lvl = int(level)
    except (TypeError, ValueError):
        # "paragraph" 这类档位统一记成 -1，与数字档位区分开
        lvl = -1
    return (str(source_id), _point_id(point), lvl)


def store(key: tuple[str, str, int], payload: dict[str, Any]) -> None:
    with _LOCK:
        _STORE[key] = payload


def peek(key: tuple[str, str, int]) -> dict[str, Any] | None:
    """看一眼预取答案但不取走：调用方校验通过后才 take。"""
    with _LOCK:
        return _STORE.get(key)


def take(key: tuple[str, str, int]) -> dict[str, Any] | None:
    """取走一条预取答案（取过即删，避免同一答案被两次采样重复采信）。"""
    with _LOCK:
        payload = _STORE.pop(key, None)
    if payload is not None:
        with _LOCK:
            _STATS["used"] += 1
    return payload


def clear() -> None:
    with _LOCK:
        _STORE.clear()


def pending() -> int:
    with _LOCK:
        return len(_STORE)


def stats() -> dict[str, int]:
    with _LOCK:
        return dict(_STATS)


def _reset_for_tests() -> None:
    with _LOCK:
        _STORE.clear()
        for key in _STATS:
            _STATS[key] = 0


def _parse_items(payload: Any) -> dict[int, dict[str, Any]]:
    """把模型回复整理成 {id: 条目}；结构不对就当没答。"""
    items: Any = None
    if isinstance(payload, dict):
        items = payload.get("items")
        # 单条回复被当成批量答回来时也接受，按 id=1 处理
        if items is None and {"object", "function", "stance"} <= set(payload):
            items = [payload]
    elif isinstance(payload, list):
        items = payload
    if not isinstance(items, list):
        return {}
    parsed: dict[int, dict[str, Any]] = {}
    for order, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        raw_id = item.get("id", order)
        try:
            index = int(raw_id)
        except (TypeError, ValueError):
            match = re.search(r"\d+", str(raw_id))
            if not match:
                continue
            index = int(match.group())
        parsed[index] = item
    return parsed


def request_batch(
    bundles: list[Any],
    keys: list[tuple[str, str, int]],
    llm: Any,
) -> int:
    """对一批 bundle 发一次合并请求，成功的条目写进表里，返回写入条数。

    任何异常（端点抖动、回复不是 JSON）都只记一次失败并返回 0：调用方照常用
    逐条判定补齐，批量只是加速，不是必经路径。预算耗尽仍然向上抛，由编排层收口。
    """
    if len(bundles) < 2 or len(bundles) != len(keys):
        return 0
    from ..agent.prompts import CLASSIFY_SYSTEM, classify_user_prompt
    from ..ingestion.budget import BudgetExceeded

    blocks = []
    for order, bundle in enumerate(bundles, start=1):
        blocks.append(f"### 第 {order} 条\n{classify_user_prompt(bundle)}")
    user = "\n\n".join(blocks) + f"\n\n共 {len(bundles)} 条，请一次输出 {len(bundles)} 条结果。"

    with _LOCK:
        _STATS["batches"] += 1
        _STATS["submitted"] += len(bundles)
    try:
        chat_meta = getattr(llm, "chat_json_meta", None)
        if callable(chat_meta):
            payload = chat_meta(CLASSIFY_SYSTEM + _BATCH_RULE, user)[0]
        else:
            payload = llm.chat_json(CLASSIFY_SYSTEM + _BATCH_RULE, user)
    except BudgetExceeded:
        raise
    except Exception:  # noqa: BLE001 - 批量失败不遮挡主流程
        with _LOCK:
            _STATS["failed"] += 1
        return 0

    parsed = _parse_items(payload)
    if not parsed:
        with _LOCK:
            _STATS["failed"] += 1
        return 0
    stored = 0
    for order, key in enumerate(keys, start=1):
        item = parsed.get(order)
        if not item:
            continue
        store(key, item)
        stored += 1
    with _LOCK:
        _STATS["answered"] += stored
    return stored


def describe() -> str:
    """给日志用的一行摘要。"""
    state = stats()
    return (
        f"批量判定 {state['batches']} 次、提交 {state['submitted']} 条，"
        f"命中 {state['answered']} 条，采信 {state['used']} 条，失败 {state['failed']} 次"
    )


def as_json() -> str:
    return json.dumps(stats(), ensure_ascii=False)
