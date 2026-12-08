from citation_agent.fulltext.anchor import expand_citation_ranges
from citation_agent.utils.text import normalize_title, title_similarity, verify_quote, year_compatible


def test_normalize_title_ignores_punctuation_and_case():
    assert normalize_title("A Simple Method!") == normalize_title("a simple  method")


def test_title_similarity_exact():
    assert title_similarity("Hello World", "hello   world") == 1.0


def test_verify_quote_allows_whitespace_only():
    assert verify_quote("we  adopt the method", "We adopt the method in our pipeline.")
    assert not verify_quote("we adapt the method", "We adopt the method in our pipeline.")


def test_expand_citation_ranges():
    assert expand_citation_ranges("[3]-[5]") == "[3][4][5]"
    assert expand_citation_ranges("[3-5]") == "[3][4][5]"
    assert expand_citation_ranges("see [2] and [8]") == "see [2] and [8]"


def test_year_tolerance():
    assert year_compatible(2022, 2023, 1)
    assert not year_compatible(2022, 2024, 1)
