from citation_agent.judgment.classifier import export_category
from citation_agent.judgment.dedup import dedup_sources
from citation_agent.schemas import CitationSource


def _source(source_id, title, year, **kwargs):
    return CitationSource(source_id=source_id, title=title, year=year, **kwargs)


def test_published_and_preprint_merge_by_arxiv():
    published = _source(
        "s1", "Long Context Compression", 2022,
        doi="10.1000/xyz", arxiv_url="https://arxiv.org/abs/2201.00001",
        read_version="published",
    )
    preprint = _source(
        "s2", "Long Context Compression", 2022,
        arxiv_url="https://arxiv.org/abs/2201.00001", read_version="preprint",
    )
    merged = dedup_sources([published, preprint])
    assert len(merged) == 1
    assert merged[0].read_version == "published"
    assert "preprint" in merged[0].alt_versions


def test_distinct_papers_are_not_merged():
    merged = dedup_sources([
        _source("s1", "Paper A", 2022),
        _source("s2", "Paper B", 2022),
    ])
    assert len(merged) == 2


def test_comparison_is_not_swallowed_by_unknown_object():
    # 对比类即使 object 判错为 none，也不能被压成 background
    labels = {"object": "none", "function": "compare", "stance": "neutral"}
    assert export_category(labels) == "comparison"


def test_unknown_object_with_use_returns_unclear():
    labels = {"object": "none", "function": "use", "stance": "neutral"}
    assert export_category(labels) == "unclear"
