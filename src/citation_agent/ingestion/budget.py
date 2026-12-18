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
    started_at: float = field(default_factory=time.monotonic)
    # 判定阶段会并发扣额度：`used[k] += n` 在多线程下不是原子操作，
    # 不加锁会少记，导致"额度用尽"晚判、实际请求数超过配置上限。
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def __post_init__(self) -> None:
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

    def spend(self, kind: str, amount: int = 1) -> None:
        self.check_wall_clock()
        # 判定与写盘可能同时扣同一类额度：检查与自增必须在同一把锁里，
        # 否则两个线程会同时看到"还剩 1"，一起通过检查后把额度用超。
        with self._lock:
            if int(self.limits.get(kind, 10**9)) - self.used.get(kind, 0) < amount:
                raise BudgetExceeded(f"预算耗尽: {kind} (已用 {self.used.get(kind, 0)})")
            self.used[kind] = self.used.get(kind, 0) + amount

    def snapshot(self) -> dict[str, Any]:
        return {
            "limits": dict(self.limits),
            "used": dict(self.used),
            "elapsed_seconds": round(self.elapsed_seconds(), 2),
        }
