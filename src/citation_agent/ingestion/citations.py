"""被引采集：分页抓取 + 来源级去重 + 版本合并。"""

from __future__ import annotations

from collections.abc import Callable

from ..schemas import CitationSource
from ..utils.text import normalize_title


def dedup_key(doi: str, title: str, year: int) -> str:
    """DOI 优先；否则用归一化标题 + 年份。"""
    if doi:
        return f"doi:{doi.lower()}"
    return f"title:{normalize_title(title)}:{year}"


def merge_versions(existing: CitationSource, incoming: CitationSource) -> CitationSource:
    """合并同一来源的不同版本：优先保留有 DOI / 有 venue 的正式版为所读版本。"""
    primary, secondary = existing, incoming
    if incoming.doi and not existing.doi:
        primary, secondary = incoming, existing
    alt = list(dict.fromkeys([*primary.alt_versions, *secondary.alt_versions, secondary.read_version]))
    primary.alt_versions = [v for v in alt if v and v != primary.read_version]
    primary.open_access_pdf = primary.open_access_pdf or secondary.open_access_pdf
    primary.best_oa_location = primary.best_oa_location or secondary.best_oa_location
    primary.arxiv_url = primary.arxiv_url or secondary.arxiv_url
    primary.homepage = primary.homepage or secondary.homepage
    primary.s2_id = primary.s2_id or secondary.s2_id
    primary.openalex_id = primary.openalex_id or secondary.openalex_id
    if not primary.authors:
        primary.authors = secondary.authors
    if not primary.venue:
        primary.venue = secondary.venue
    return primary


def collect_citations(
    fetch_page: Callable[[int, int], list[CitationSource]],
    max_records: int = 500,
    page_size: int = 100,
) -> list[CitationSource]:
    """翻页抓取，按 dedup_key 合并。fetch_page(offset, limit) 由具体数据源提供。"""
    merged: dict[str, CitationSource] = {}
    offset = 0
    while offset < max_records:
        page = fetch_page(offset, min(page_size, max_records - offset))
        if not page:
            break
        for source in page:
            source.dedup_key = source.dedup_key or dedup_key(source.doi, source.title, source.year)
            if source.dedup_key in merged:
                merged[source.dedup_key] = merge_versions(merged[source.dedup_key], source)
            else:
                merged[source.dedup_key] = source
        offset += len(page)
        if len(page) < page_size:
            break
    return list(merged.values())
