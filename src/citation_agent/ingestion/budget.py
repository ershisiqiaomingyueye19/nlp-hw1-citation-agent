"""预算计数器。任一额度用尽即抛出 BudgetExceeded，由上层落盘并停止。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


class BudgetExceeded(RuntimeError):
    pass


@dataclass
class Budget:
    limits: dict[str, int] = field(default_factory=dict)
    used: dict[str, int] = field(default_factory=dict)
    # 由缓存承担、没有真发出去的那部分调用单独计：纯缓存运行时它等于全部调用。
    # 这类调用照样计数（报告要看得到"查过多少次"），但不参与额度判定——
    # 额度管的是外部请求，命中缓存并没有花掉任何配额。
    cached_free: dict[str, int] = field(default_factory=dict)
    started_at: float = field(default_factory=time.monotonic)
    # 判定阶段会并发扣额度：`used[k] += n` 在多线程下不是原子操作，
    # 不加锁会少记，导致"额度用尽"晚判、实际请求数超过配置上限。
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def __post_init__(self) -> None:
        # `null` / 缺省 = 不设上限：默认配置里四个额度都留空，意味着"能检索到多少就取多少"。
        # 这里把 None 直接摘掉，后续所有 remaining/spend 都按"没有这一项"处理，
        # 不会因为 `int(None)` 或"上限 0 篇"这种歧义把一轮运行掐死。
        self.limits = {
            str(key): int(value)
            for key, value in dict(self.limits).items()
            if value is not None
        }
        for kind in ("max_searches", "max_downloads", "max_llm_calls"):
            self.used.setdefault(kind, 0)

    def elapsed_seconds(self) -> float:
        return time.monotonic() - self.started_at

    def halve(self) -> None:
        """减半实验保持原先未启用的额度为零。"""
        self.limits = {key: max(1, value // 2) if value else 0 for key, value in self.limits.items()}

    def remaining(self, kind: str) -> int:
        with self._lock:
            return int(self.limits.get(kind, 10**9)) - self.used.get(kind, 0)

    def check_wall_clock(self) -> None:
        limit = self.limits.get("max_wall_seconds", 0)
        if limit and self.elapsed_seconds() >= limit:
            raise BudgetExceeded(f"墙钟预算耗尽: {limit}s")

    def spend(self, kind: str, amount: int = 1, *, free: bool = False) -> None:
        """扣一次额度。

        `free=True` 表示这次调用由本地缓存承担、没有发出外部请求：照样计入
        `used` 与 `cached_free`，但不检查额度上限。纯缓存运行时若不这样分账，
        会被"身份查询 1200 次"这类本来没有花配额的上限提前掐断，覆盖率数字
        反映的就成了缓存水位而不是调查能力。
        """
        self.check_wall_clock()
        # 判定与写盘可能同时扣同一类额度：检查与自增必须在同一把锁里，
        # 否则两个线程会同时看到"还剩 1"，一起通过检查后把额度用超。
        with self._lock:
            if free:
                self.used[kind] = self.used.get(kind, 0) + amount
                self.cached_free[kind] = self.cached_free.get(kind, 0) + amount
                return
            if int(self.limits.get(kind, 10**9)) - self.used.get(kind, 0) < amount:
                raise BudgetExceeded(f"预算耗尽: {kind} (已用 {self.used.get(kind, 0)})")
            self.used[kind] = self.used.get(kind, 0) + amount

    def snapshot(self) -> dict[str, Any]:
        return {
            "limits": dict(self.limits),
            "used": dict(self.used),
            "cached_free": dict(self.cached_free),
            "elapsed_seconds": round(self.elapsed_seconds(), 2),
        }


def spend_call(budget: Budget, http: Any, kind: str, amount: int = 1) -> None:
    """按“这次调用真的会发出去吗”决定是否检查额度。

    缓存命中同样是"查了一次"，但没花外部配额：纯缓存模式下一律记 free，
    额度上限因此不会把覆盖率压成缓存水位。
    """
    free = getattr(http, "budget_free", None)
    if free is None:
        free = getattr(http, "mode", "") == "cache-only"
    # 测试里的假预算器只有 spend(kind, amount)：没有分账能力就退回普通扣费。
    if free and hasattr(budget, "cached_free"):
        budget.spend(kind, amount, free=True)
        return
    budget.spend(kind, amount)
