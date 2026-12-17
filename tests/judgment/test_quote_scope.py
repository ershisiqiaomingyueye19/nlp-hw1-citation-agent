from __future__ import annotations

from types import SimpleNamespace

from citation_agent.agent.stages.judge import _quote_names_target, _quote_touches_trigger

TARGET = SimpleNamespace(
    title="LGESQL: Line Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local Relations",
    year=2021,
    authors=["Lu Chen"],
)

POINT = SimpleNamespace(
    sentence="Since LGESQL is originally developed for single-turn setting, we extend LGESQL to "
    "context-dependent setting."
)


def test_cross_sentence_quote_is_accepted():
    quote = (
        "we choose LGESQL (Cao et al., 2021) as our base model given its superior performance. "
        "Since LGESQL is originally developed for single-turn setting, we extend LGESQL to "
        "contextdependent setting"
    )
    assert _quote_touches_trigger(quote, POINT, TARGET) is True


def test_unrelated_quote_is_rejected():
    quote = "we retain knowledge application and scientific calculation subsets, capping each task"
    assert _quote_touches_trigger(quote, POINT, TARGET) is False


def test_quote_with_target_title_is_accepted():
    quote = "The model is built on the Line Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local Relations"
    assert _quote_touches_trigger(quote, POINT, TARGET) is True


# ---------------------------------------------------- 正向短引必须点名目标


def _document_with_marker():
    """触发句里并排引了两篇：目标（Cao et al., 2021）与 RAT-SQL（Wang et al., 2020）。"""
    sentence = SimpleNamespace(
        sentence_id=7,
        text="(Cao et al., 2021), we employ RAT-SQL (Wang et al., 2020) architecture.",
        refs=[
            SimpleNamespace(target_ref_id="b2", marker="(Cao et al., 2021)"),
            SimpleNamespace(target_ref_id="b23", marker="(Wang et al., 2020)"),
        ],
    )
    return SimpleNamespace(sentences=[sentence])


def test_quote_naming_the_target_is_kept():
    point = SimpleNamespace(sentence_id=7, target_ref_id="b2", sentence="")
    quote = "In the experiments, we choose LGESQL (Cao et al., 2021) as our base model."
    assert _quote_names_target(quote, point, TARGET, _document_with_marker()) is True


def test_quote_naming_only_the_neighbour_is_flagged():
    """只摘到同一句里 RAT-SQL 那半段：位置对，但这句话夸的不是目标论文。"""
    point = SimpleNamespace(sentence_id=7, target_ref_id="b2", sentence="")
    quote = (
        "we employ RAT-SQL (Wang et al., 2020) architecture and pre-trained ELECTRA "
        "(Clark et al., 2020) for all text-to-SQL experiments in this paper."
    )
    assert _quote_names_target(quote, point, TARGET, _document_with_marker()) is False


def test_quote_with_numeric_marker_counts_as_naming_the_target():
    point = SimpleNamespace(sentence_id=3, target_ref_id="b9", sentence="")
    document = SimpleNamespace(
        sentences=[
            SimpleNamespace(
                sentence_id=3,
                text="In [69], multidimensional attention is used.",
                refs=[SimpleNamespace(target_ref_id="b9", marker="[69]")],
            )
        ]
    )
    assert _quote_names_target("In [69], multidimensional attention is used.", point, TARGET, document)


def test_table_row_cannot_serve_as_citation_context():
    """表格行和正文粘成一段时，不能把整行当引用语境（会扩出"数值+半句话"的引文）。"""
    from citation_agent.agent.stages.judge import _table_numbers
    from citation_agent.fulltext.anchor import _looks_like_table

    row = "GAZP + BERT (Zhong et al., 2020) 48.9 29.7 45.9  (Cao et al., 2021), we employ RAT-SQL"
    prose = (
        "In the experiments, we choose LGESQL (Cao et al., 2021) as our base model "
        "given its superior performance."
    )
    assert _looks_like_table(row) is True
    assert _looks_like_table(prose) is False
    # 数值比例不到 _looks_like_table 的门槛，但三个非年份数值同样是表格行的特征
    long_row = (
        "GAZP + BERT (Zhong et al., 2020) 48.9 29.7 45.9  (Cao et al., 2021), we employ "
        "RAT-SQL (Wang et al., 2020) architecture and pre-trained ELECTRA (Clark et al., 2020) "
        "for all text-to-SQL experiments in this paper."
    )
    assert _looks_like_table(long_row) is False
    assert _table_numbers(long_row) >= 3
