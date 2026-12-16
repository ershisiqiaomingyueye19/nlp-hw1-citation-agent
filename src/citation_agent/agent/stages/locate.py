"""Stage 2 定位：接"来源 + 全文"返回引用点列表。

接口：(source, target, document) → list[CitationPoint]
只负责定位，不做判定。
"""

from __future__ import annotations

from threading import Lock
from typing import Any

from ...fulltext.anchor import locate_target_citations
from ...schemas import CitationPoint, PaperRecord


def stage_locate(
    document: Any,
    target: PaperRecord,
    coverage: dict[str, int],
    *,
    min_similarity: float = 0.85,
    year_tolerance: int = 1,
    aliases: tuple[str, ...] | list[str] = (),
    lock: Lock | None = None,
) -> list[CitationPoint]:
    """定位一篇全文中所有命中目标论文的引用语境（每句一处）。

    `aliases` 由调用方从 S2 引用片段反推（如三字母缩写），补上“标题里没有简称”那类论文的召回。
    """
    points = locate_target_citations(
        document,
        target.title,
        target.year,
        min_similarity=min_similarity,
        year_tolerance=year_tolerance,
        first_author=target.authors[0] if target.authors else "",
        aliases=aliases,
    )
    if not points:
        if lock:
            with lock:
                coverage["cited_but_no_context"] += 1
        else:
            coverage["cited_but_no_context"] += 1
        return []
    if lock:
        with lock:
            coverage["located"] += 1
    else:
        coverage["located"] += 1
    return points
