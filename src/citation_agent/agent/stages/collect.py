"""Stage 1 采集：逐篇代表作采集被引来源，返回"代表作 × 来源列表"成对结构。

接口：selected + profile → list[tuple[PaperRecord, list[CitationSource]]]
修掉缺陷 1：不再用全局单值表 source→paper，改为按 (source, target) 成对传递。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...ingestion.incoming import collect_incoming
from ...ingestion.snapshots import SnapshotClient
from ...schemas import CitationSource, PaperRecord, RepresentativePaper, ScholarProfile

PROJECT_ROOT = Path(__file__).resolve().parents[4]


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
        # 不再有"本地引文清单"这条线：离线只能通过 --replay 重放同一次运行写下的快照，
        # 由 SnapshotClient 读出原始响应，而不是从仓库里的 JSON 里读引文。
        raise ValueError("离线模式只能配合 --replay 重放快照；仓库内不存在任何预置引文语料")
    if client is None:
        raise ValueError("真实采集需要元数据客户端")
    pairs = collect_incoming(
        client, [r.paper for r in selected], config.get("collection", {}), profile, coverage, record_fn
    )
    return pairs, bool(client.stopped)
