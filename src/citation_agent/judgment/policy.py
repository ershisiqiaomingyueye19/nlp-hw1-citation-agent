"""显式策略机：条件 → 动作 → 结论变化。

规则集中在这里，便于答辩时逐条解释“为什么系统下一步这么走”。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ..schemas import DecisionRecord


class DecisionLog:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # 每次运行重写，避免多次运行把旧决策累积进同一次交付物
        self.path.write_text("", encoding="utf-8")
        self.records: list[DecisionRecord] = []

    def append(self, record: DecisionRecord) -> None:
        self.records.append(record)
        with open(self.path, "a", encoding="utf-8") as handle:
            import json

            handle.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")


@dataclass
class PolicyState:
    processed: int = 0
    no_fulltext: int = 0
    no_new_positive_streak: int = 0
    budget_exhausted: bool = False


class PolicyEngine:
    def __init__(self, config: dict) -> None:
        self.ladder = list(config.get("window_ladder", [1, 3, "paragraph"]))
        self.max_streak = int(
            config.get("max_consecutive_no_evidence")
            or config.get("max_consecutive_no_new", 10)
        )
        self.no_fulltext_ratio_stop = float(config.get("no_fulltext_ratio_stop", 0.8))

    def next_window(self, current: int | str) -> int | str | None:
        try:
            index = self.ladder.index(current)
        except ValueError:
            return None
        return self.ladder[index + 1] if index + 1 < len(self.ladder) else None

    def should_stop_paper(self, streak: int) -> bool:
        return streak >= self.max_streak

    def should_stop_all(self, state: PolicyState) -> tuple[bool, str]:
        if state.budget_exhausted:
            return True, "预算耗尽"
        if state.processed >= 5 and state.no_fulltext / state.processed >= self.no_fulltext_ratio_stop:
            return True, "无全文比例超过阈值，继续核查的边际收益过低"
        return False, ""

    @staticmethod
    def record(
        index: int,
        trigger: str,
        observation: str,
        action: str,
        before: str,
        after: str,
        phase: str,
    ) -> DecisionRecord:
        return DecisionRecord(
            decision_id=f"D{index:02d}",
            trigger=trigger,
            observation=observation,
            action=action,
            before=before,
            after=after,
            phase=phase,
            timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        )
