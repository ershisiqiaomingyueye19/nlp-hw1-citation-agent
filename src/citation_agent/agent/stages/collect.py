"""Stage 1 采集：逐篇代表作采集被引来源，返回"代表作 × 来源列表"成对结构。

接口：selected + profile → list[tuple[PaperRecord, list[CitationSource]]]
修掉缺陷 1：不再用全局单值表 source→paper，改为按 (source, target) 成对传递。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...ingestion.incoming import collect_incoming
from ...ingestion.snapshots import SnapshotClient
from ...ingestion.sources import source_policy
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
    clarivate: Any = None,
    progress: Any = None,
) -> tuple[list[tuple[PaperRecord, list[CitationSource]]], bool]:
    """保持按代表作分组的下游接口，在线和快照模式共用采集逻辑。"""
    if offline:
        # 不再有"本地引文清单"这条线：离线只能通过 --replay 重放同一次运行写下的快照，
        # 由 SnapshotClient 读出原始响应，而不是从仓库里的 JSON 里读引文。
        raise ValueError("离线模式只能配合 --replay 重放快照；仓库内不存在任何预置引文语料")
    if client is None:
        raise ValueError("真实采集需要元数据客户端")
    policy = source_policy(config)
    # WoS 走的是带 API Key 头的请求，不进入快照库（快照键只由 URL 决定，塞不下请求头）。
    # 因此重放轮一律跳过 WoS，避免"重放时偷偷联网"。
    if clarivate is not None and getattr(client, "replay", None):
        if record_fn:
            record_fn(
                trigger="重放模式跳过 WoS",
                observation="Clarivate 请求带密钥头，不进入快照库，无法重放",
                action="只用快照里已有的来源出证据；WoS 不参与本轮",
                before="含 WoS 的施引枚举",
                after="快照内来源",
                phase="collect",
            )
        clarivate = None
    options = {
        **config.get("collection", {}),
        "_sources": policy,
        # 施引查询模板来自 configs 的 clarivate 段，不写进 collection（那份会被原样写进产物）
        "clarivate_citing_query": config.get("clarivate.citing_query"),
        "clarivate_citing_query_doi": config.get("clarivate.citing_query_doi"),
    }
    pairs = collect_incoming(
        client,
        [r.paper for r in selected],
        options,
        profile,
        coverage,
        record_fn,
        clarivate=clarivate,
        progress=progress,
    )
    return pairs, bool(client.stopped)
