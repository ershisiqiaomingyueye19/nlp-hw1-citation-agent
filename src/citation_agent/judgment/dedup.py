"""支持单元去重：一个来源 × 一篇代表作 = 一个支持单元。"""

from __future__ import annotations

from ..schemas import CitationSource, EvidenceItem


def dedup_sources(sources: list[CitationSource]) -> list[CitationSource]:
    seen: set[str] = set()
    result: list[CitationSource] = []
    for source in sources:
        key = source.dedup_key or source.doi or f"{source.title.lower()}:{source.year}"
        if key in seen:
            continue
        seen.add(key)
        result.append(source)
    return result


def support_units(evidence: list[EvidenceItem]) -> int:
    """一个来源 × 一篇代表作 = 一个支持单元；多处引用、多个版本只算 1。"""
    keys = {(e.source_id, e.target_paper_id) for e in evidence}
    return len(keys)


def unique_source_ids(evidence: list[EvidenceItem]) -> list[str]:
    return list(dict.fromkeys(e.source_id for e in evidence))
