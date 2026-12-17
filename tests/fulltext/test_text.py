from citation_agent.fulltext.anchor import expand_citation_ranges
from citation_agent.utils.text import (
    ends_sentence,
    is_bibliography_evidence,
    is_title_only_quote,
    normalize_title,
    snap_to_sentence,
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


def test_ends_sentence_ignores_trailing_quote():
    assert ends_sentence('We use RAT-SQL [51].') is True
    assert ends_sentence('…as in "(Chen et al., 2021)"') is False
    assert ends_sentence("we utilize GPQA [71], MMLU [42]") is False


def test_snap_to_sentence_restores_full_sentence():
    """模型只摘半句时，证据表里就是缺主语的片段；能还原就还原。"""
    sentence = (
        "In this work, we integrate high-quality scientific inquiries from three distinct "
        "sources, including SciEval (Sun et al., 2024), SciBench (Wang et al., 2024) and others."
    )
    half = (
        "we integrate high-quality scientific inquiries from three distinct sources, "
        "including SciEval (Sun et al., 2024), SciBench (Wang et al., 2024)"
    )
    assert snap_to_sentence(half, sentence) == sentence


def test_snap_to_sentence_refuses_small_fragment_and_rewrites():
    long_sentence = "A" * 40 + " we report RAT-SQL [51] and LGESQL [5] on Spider. " + "B" * 200
    # 既不是句首也不是句尾、覆盖率又低：不替换成整句，避免把一条证据放大成一整段
    assert snap_to_sentence("we report RAT-SQL [51] and LGESQL [5] on Spider.", long_sentence) is None
    # 不是原文：一个词被改过就拒绝
    changed = (
        "In this work, we integrate high-quality scientific inquiries from two distinct "
        "sources, including SciEval (Sun et al., 2024), SciBench (Wang et al., 2024) and others."
    )
    half = (
        "we integrate high-quality scientific inquiries from two distinct sources, "
        "including SciEval (Sun et al., 2024), SciBench (Wang et al., 2024)"
    )
    assert snap_to_sentence(half, changed) == changed
    assert snap_to_sentence("we integrate scientific inquiries from three sources", changed) is None


def test_snap_to_sentence_completes_prefix_even_if_short():
    """句首被截断时，哪怕只截到三成也要补全——不补就是一句没有宾语的话。"""
    sentence = (
        "We choose LGESQL (Cao et al., 2021) as the downstream parser in all settings, "
        "and keep its hyper-parameters unchanged across datasets."
    )
    assert snap_to_sentence("We choose LGESQL (Cao et al., 2021) as the downstream", sentence) == sentence
    # 句中被截断、且只覆盖三成：宁可不补，也不把一条短引放大成整句
    middle = (
        "For a fair comparison, we choose the LGESQL (Cao et al., 2021) as the downstream "
        "parser in all settings, and keep its hyper-parameters unchanged across datasets."
    )
    assert snap_to_sentence("we choose the LGESQL (Cao et al., 2021) as the downstream", middle) is None


