from citation_agent.fulltext.venue import (
    acl_anthology_identifier,
    arxiv_identifier,
    venue_candidates,
)
from citation_agent.schemas import CitationSource


def _source(**kwargs) -> CitationSource:
    base = {"source_id": "s1", "title": "Some Paper", "year": 2022}
    base.update(kwargs)
    return CitationSource(**base)


def test_acl_doi_maps_to_anthology_pdf():
    source = _source(doi="10.18653/v1/2021.acl-long.123")
    assert acl_anthology_identifier(source) == "2021.acl-long.123"
    assert venue_candidates(source) == [
        ("acl_anthology", "https://aclanthology.org/2021.acl-long.123.pdf")
    ]


def test_acl_doi_is_case_insensitive_on_prefix():
    source = _source(doi="10.18653/V1/2023.emnlp-main.7")
    assert venue_candidates(source)[0][1] == "https://aclanthology.org/2023.emnlp-main.7.pdf"


def test_non_acl_doi_is_ignored():
    assert venue_candidates(_source(doi="10.1145/3292500.3330701")) == []


def test_arxiv_url_strips_version_and_pdf_suffix():
    source = _source(arxiv_url="https://arxiv.org/abs/2305.12345v2")
    assert arxiv_identifier(source) == "2305.12345"
    assert venue_candidates(source) == [("arxiv_pdf", "https://arxiv.org/pdf/2305.12345.pdf")]


def test_arxiv_pdf_url_is_normalised():
    source = _source(arxiv_url="https://arxiv.org/pdf/2305.12345.pdf")
    assert venue_candidates(source) == [("arxiv_pdf", "https://arxiv.org/pdf/2305.12345.pdf")]


def test_arxiv_doi_is_recognised():
    source = _source(doi="10.48550/arXiv.2305.12345")
    assert venue_candidates(source) == [("arxiv_pdf", "https://arxiv.org/pdf/2305.12345.pdf")]


def test_openreview_forum_link_becomes_pdf_endpoint():
    source = _source(url="https://openreview.net/forum?id=AbCdEf123")
    assert venue_candidates(source) == [
        ("openreview_pdf", "https://openreview.net/pdf?id=AbCdEf123")
    ]


def test_openreview_pdf_link_is_kept():
    source = _source(open_access_pdf="https://openreview.net/pdf?id=AbCdEf123")
    assert venue_candidates(source) == [
        ("openreview_pdf", "https://openreview.net/pdf?id=AbCdEf123")
    ]


def test_pmlr_link_is_kept():
    source = _source(url="https://proceedings.mlr.press/v202/foo23a/foo23a.pdf")
    assert venue_candidates(source) == [
        ("pmlr", "https://proceedings.mlr.press/v202/foo23a/foo23a.pdf")
    ]


def test_empty_metadata_yields_no_candidates():
    assert venue_candidates(_source()) == []


def test_duplicate_urls_are_deduplicated():
    """openalex_best_oa 与 url 指向同一地址时只保留一条。"""
    source = _source(
        doi="10.18653/v1/2021.acl-long.123",
        open_access_pdf="https://aclanthology.org/2021.acl-long.123.pdf",
    )
    urls = [url for _, url in venue_candidates(source)]
    assert len(urls) == len(set(urls)) == 1


def test_candidates_are_ordered_by_reliability():
    source = _source(
        doi="10.18653/v1/2021.acl-long.123",
        arxiv_url="https://arxiv.org/abs/2106.00001",
    )
    strategies = [strategy for strategy, _ in venue_candidates(source)]
    assert strategies == ["acl_anthology", "arxiv_pdf"]
