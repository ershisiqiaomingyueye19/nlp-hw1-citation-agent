"""Stage 1 采集：逐篇代表作采集被引来源，返回"代表作 × 来源列表"成对结构。

接口：selected + profile → list[tuple[PaperRecord, list[CitationSource]]]
修掉缺陷 1：不再用全局单值表 source→paper，改为按 (source, target) 成对传递。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ...ingestion.incoming import collect_incoming
from ...ingestion.snapshots import SnapshotClient
from ...judgment.dedup import dedup_sources
from ...schemas import CitationSource, PaperRecord, RepresentativePaper, ScholarProfile

PROJECT_ROOT = Path(__file__).resolve().parents[4]
DEMO_DIR = PROJECT_ROOT / "examples" / "demo"


def _load_sources_offline() -> list[CitationSource]:
    rows = json.loads((DEMO_DIR / "citations.json").read_text(encoding="utf-8"))
    return [CitationSource.from_dict(row) for row in rows]


def stage_collect(
    selected: list[RepresentativePaper],
    profile: ScholarProfile,
    coverage: dict[str, int],
    *,
    offline: bool = False,
    client: SnapshotClient | None = None,
    config: Any = None,
    record_fn: Any = None,
) -> tuple[list[tuple[PaperRecord, list[CitationSource]]], bool]:
    """保持按代表作分组的下游接口，在线和快照模式共用采集逻辑。"""
    if offline:
        pairs = []
        for representative in selected:
            sources = _load_sources_offline()
            coverage["candidate_total"] += len(sources)
            sources = dedup_sources(sources)
            coverage["after_dedup"] += len(sources)
            pairs.append((representative.paper, sources))
        return pairs, False
    if client is None:
        raise ValueError("真实采集需要元数据客户端")
    pairs = collect_incoming(
        client, [r.paper for r in selected], config.get("collection", {}), profile, coverage, record_fn
    )
    return pairs, bool(client.stopped)
