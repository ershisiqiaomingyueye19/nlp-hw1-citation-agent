from citation_agent.fulltext.anchor import expand_citation_ranges
from citation_agent.utils.text import (
    is_bibliography_evidence,
    is_title_only_quote,
    normalize_title,
    title_in_head,
    title_similarity,
    verify_quote,
    year_compatible,
)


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

def test_citation_string_detected_without_reference_section():
    """章节标题猜错（空或 Related Work）时，vol./pp./doi 形态仍应判为书目串。"""
    quote = ('Silver, and et al., “Human-level control through deep reinforcement learning,” '
             'Nature, vol. 518, pp. 529–533, 2015.')
    assert is_bibliography_evidence("", quote) is True
    assert is_bibliography_evidence("Related Work", quote) is True


def test_prose_without_volume_stays_in_text():
    quote = "LGESQL (Cao et al., 2021) introduced an edge-centric graph model."
    assert is_bibliography_evidence("", quote) is False

def test_title_in_head_tolerates_arxiv_stamp():
    head = "arXiv:2306.10759v1 [cs.CL] 19 Jun 2023 SGFormer: Simplifying and Empowering Transformers"
    assert title_in_head("SGFormer: Simplifying and Empowering Transformers for Graphs", head) is True


def test_title_in_head_detects_wrong_paper():
    head = "Semantic Parsing with Dual Learning Tao Yu Rui Zhang"
    assert title_in_head("AgentGraph: Toward Universal Dialogue Management", head) is False


def test_title_only_quote_is_bibliography_fragment():
    title = "A heterogeneous graph to abstract syntax tree framework for text-to-sql"
    quote = "A heterogeneous graph to abstract syntax tree framework for text-to-sql"
    assert is_title_only_quote(quote, title) is True


def test_prose_mentioning_title_is_not_title_only():
    title = "A heterogeneous graph to abstract syntax tree framework for text-to-sql"
    quote = (
        "We follow the heterogeneous graph to abstract syntax tree framework for text-to-sql "
        "and reuse its encoder in all our experiments on Spider."
    )
    assert is_title_only_quote(quote, title) is False

def test_short_caption_not_title_only():
    assert is_title_only_quote("Table 3: results", "Some very long paper title about parsing") is False


