"""Stage 1 采集：逐篇代表作采集被引来源，返回"代表作 × 来源列表"成对结构。

接口：selected + profile → list[tuple[PaperRecord, list[CitationSource]]]
修掉缺陷 1：不再用全局单值表 source→paper，改为按 (source, target) 成对传递。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...ingestion.budget import BudgetExceeded
from ...ingestion.citations import collect_citations
from ...judgment.dedup import dedup_sources
from ...schemas import CitationSource, PaperRecord, RepresentativePaper, ScholarProfile

PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEMO_DIR = PROJECT_ROOT / "examples" / "demo"


def _load_sources_offline() -> list[CitationSource]:
    rows = json.loads((DEMO_DIR / "citations.json").read_text(encoding="utf-8"))
    return [CitationSource.from_dict(row) for row in rows]


def _load_sources_online(
    target: PaperRecord,
    s2: Any,
    max_records: int,
) -> list[CitationSource]:
    return collect_citations(
        lambda offset, limit: s2.citations(target.paper_id, offset=offset, limit=limit),
        max_records=max_records,
    )


def stage_collect(
    selected: list[RepresentativePaper],
    profile: ScholarProfile,
    coverage: dict[str, int],
    *,
    offline: bool = False,
    s2: Any = None,
    budget: Any = None,
    config: Any = None,
    record_fn: Any = None,
) -> tuple[list[tuple[PaperRecord, list[CitationSource]]], bool]:
    """采集阶段：逐篇代表作采集被引来源。

    返回 (pairs, budget_interrupted)，pairs 是 (代表作, 来源列表) 的成对结构。
    预算中断时提前收口。
    """
    pairs: list[tuple[PaperRecord, list[CitationSource]]] = []
    budget_interrupted = False

    max_records = int(config.get("citations.max_records", 500)) if config else 500

    for representative in selected:
        target = representative.paper
        # 预算检查
        if budget_interrupted or _budget_stopped(budget, config):
            break
        try:
            if offline:
                sources = _load_sources_offline()
            else:
                assert s2 is not None, "在线模式必须提供 s2 客户端"
                sources = _load_sources_online(target, s2, max_records)
        except BudgetExceeded:
            budget_interrupted = True
            if record_fn:
                record_fn(
                    trigger="墙钟/额度预算耗尽",
                    observation=f"elapsed={budget.elapsed_seconds():.0f}s, used={budget.used}",
                    action="提前收口，仅对已核查来源出报告并标注覆盖受限",
                    before="继续核查",
                    after="收口",
                    phase="stop",
                )
            break

        coverage["candidate_total"] += len(sources)
        # 版本归一：published 与 preprint 等不同版本合并为一个来源，避免重复计支持单元
        sources = dedup_sources(sources)
        coverage["after_dedup"] += len(sources)
        pairs.append((target, sources))

        if len(sources) < 20 and record_fn:
            record_fn(
                trigger="材料不足：代表作被引稀疏（< 20 条）",
                observation=f"{target.title} 版本归一后仅 {len(sources)} 条",
                action="材料不足就停手：停止对该代表作扩大检索，仅用现有来源出报告",
                before="计划完整覆盖",
                after="覆盖受限，报告中说明",
                phase="collect",
            )

    if budget_interrupted and record_fn:
        record_fn(
            trigger="墙钟/额度预算耗尽",
            observation=f"elapsed={budget.elapsed_seconds():.0f}s, used={budget.used}",
            action="提前收口，仅对已核查来源出报告并标注覆盖受限",
            before="继续核查",
            after="收口",
            phase="stop",
        )

    return pairs, budget_interrupted


def _budget_stopped(budget: Any, config: Any) -> bool:
    if budget is None:
        return False
    wall_limit = float(config.get("budget.max_wall_seconds", 0)) if config else 0
    return bool(wall_limit and budget.elapsed_seconds() >= wall_limit)
