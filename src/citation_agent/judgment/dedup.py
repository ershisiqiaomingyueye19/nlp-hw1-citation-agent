"""来源版本归一：同一论文的 published / preprint 只算一个支持单元。

归一键：DOI、arXiv id、归一化标题+年份。三个键同时参与并查集，
因此“有 DOI 的正式版”和“只有 arXiv id 的预印本”只要共享任一键就会合并。
"""

from __future__ import annotations

from ..ingestion.citations import merge_versions
from ..schemas import CitationSource, EvidenceItem
from ..utils.text import is_bibliography_evidence, normalize_title


def _arxiv_id(url: str) -> str:
    if not url:
        return ""
    return url.rstrip("/").rsplit("/", 1)[-1].lower()


def _keys(source: CitationSource) -> list[str]:
    keys: list[str] = []
    if source.doi:
        keys.append(f"doi:{source.doi.lower().strip()}")
    if source.arxiv_url:
        keys.append(f"arxiv:{_arxiv_id(source.arxiv_url)}")
    keys.append(f"title:{normalize_title(source.title)}:{source.year}")
    return keys


def source_key(source: CitationSource) -> str:
    """主键：DOI 优先，其次 arXiv id，最后标题 + 年份。"""
    keys = _keys(source)
    source.dedup_key = source.dedup_key or keys[0]
    return source.dedup_key


def dedup_sources(sources: list[CitationSource]) -> list[CitationSource]:
    """按 DOI / arXiv / 标题 三维并查集合并同一论文的不同版本，保持首次出现顺序。"""
    if not sources:
        return []
    parent = list(range(len(sources)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        root_left, root_right = find(left), find(right)
        if root_left != root_right:
            parent[root_right] = root_left

    key_to_index: dict[str, int] = {}
    for index, source in enumerate(sources):
        source.dedup_key = source_key(source)
        for key in _keys(source):
            if key in key_to_index:
                union(index, key_to_index[key])
            else:
                key_to_index[key] = index

    groups: dict[int, list[CitationSource]] = {}
    order: list[int] = []
    for index, source in enumerate(sources):
        root = find(index)
        if root not in groups:
            groups[root] = []
            order.append(root)
        groups[root].append(source)

    merged: list[CitationSource] = []
    for root in order:
        group = groups[root]
        primary = group[0]
        for secondary in group[1:]:
            primary = merge_versions(primary, secondary)
        merged.append(primary)
    return merged


def support_units(evidence: list[EvidenceItem]) -> int:
    """一个来源（已版本归一）× 一篇代表作 = 一个支持单元；多处引用只算 1。

    参考文献条目不算单元：那里没有引用语境，只有"确实被引过"这一条信息，
    计入会让 run_meta 的单元数比 coverage.judged（正文口径）多出一截。
    """
    keys = {
        (e.source_id, e.target_paper_id)
        for e in evidence
        if not is_bibliography_evidence(e.location.get("section_title"), e.quote)
    }
    return len(keys)


def unique_source_ids(evidence: list[EvidenceItem]) -> list[str]:
    return list(dict.fromkeys(e.source_id for e in evidence))
