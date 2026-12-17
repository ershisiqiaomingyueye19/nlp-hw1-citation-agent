"""定位召回：社区简称反推 + 纯作者—年份通路。

对应两个真实缺陷（2026-12-16 审查）：
1. AAAI-2020 的 Schema-Guided DST 标题里没有简称，引用者只写 `SST [6]` /
   `(Chen et al., 2020)`，只按标题定位时 45 篇全文仅落 3 个来源；
2. 参考文献条目切分对排版怪的 PDF 很脆弱，`title_in_bib` 一律为假，
   把整条作者—年份通路关死。
"""

from citation_agent.fulltext.anchor import (
    derive_citation_aliases,
    locate_target_citations,
)
from citation_agent.fulltext.parser import ParsedDocument, SpanSentence

TITLE = "Schema-Guided Multi-Domain Dialogue State Tracking with Graph Attention Neural Networks"
AUTHOR = "Lu Chen"


def _doc(*sentences: str, with_bib: bool = True) -> ParsedDocument:
    spans = [
        SpanSentence(
            sentence_id=i + 1,
            text=text,
            section_title="2 Related Work" if i == 0 else "References",
            paragraph=0,
            page=3,
            char_start=0,
            char_end=len(text),
        )
        for i, text in enumerate(sentences)
    ]
    if with_bib:
        spans.append(
            SpanSentence(
                sentence_id=99,
                text=(
                    "References [1] A. Author. Something else. 2019. "
                    "[6] Lu Chen, et al. Schema-Guided Multi-Domain Dialogue State Tracking "
                    "with Graph Attention Neural Networks. AAAI, 2020."
                ),
                section_title="References",
                paragraph=0,
                page=9,
                char_start=0,
                char_end=10,
            )
        )
    return ParsedDocument(
        source_id="s1",
        sentences=spans,
        references={},
        structured=False,
        text=" ".join(s.text for s in spans),
    )


def test_alias_is_derived_from_citation_snippets():
    contexts = [
        "SST [6] builds a schema graph.",
        "Compared with SST (Chen et al., 2020), our model is simpler.",
        "We also report SST (Chen et al., 2020) as a baseline.",
        "Baselines include TRADE [13] and TripPy [11].",
    ]
    aliases = derive_citation_aliases(contexts, AUTHOR)
    assert aliases == ["SST"], "同段偶发出现的其他系统名不能当别名"


def test_alias_is_not_used_when_marker_points_elsewhere():
    doc = _doc("We follow TripPy [11] for the copy mechanism.")
    points = locate_target_citations(
        doc, TITLE, 2020, first_author=AUTHOR, aliases=("TripPy",)
    )
    assert points == [], "别名命中必须由“编号 → 目标参考文献条目”背书"


def test_bracket_alias_recovers_citation():
    doc = _doc("SST [6] constructs a schema graph to capture slot dependencies.")
    points = locate_target_citations(doc, TITLE, 2020, first_author=AUTHOR, aliases=("SST",))
    assert len(points) == 1
    assert points[0].match_method.startswith("keyword_alias")


def test_author_year_without_alias_is_recovered_by_bibliography_title():
    doc = _doc("Existing methods bolt slot heads onto the model (Chen et al., 2020).")
    points = locate_target_citations(doc, TITLE, 2020, first_author=AUTHOR, aliases=("SST",))
    assert len(points) == 1
    assert points[0].match_method.startswith("author_year_ref_title")


def test_author_year_with_other_year_is_rejected():
    doc = _doc("BERT (Chen et al., 2019) is used as the encoder.")
    assert locate_target_citations(doc, TITLE, 2020, first_author=AUTHOR) == []


def test_author_year_with_suffix_is_not_guessed():
    """同年后缀（2020b）无法判定是哪一篇，只靠作者—年份不能认。"""
    doc = _doc("Some work models the ontology explicitly (Chen et al., 2020b).")
    assert locate_target_citations(doc, TITLE, 2020, first_author=AUTHOR) == []


def test_author_year_requires_target_in_bibliography():
    doc = _doc("Existing methods bolt slot heads onto the model (Chen et al., 2020).", with_bib=False)
    assert locate_target_citations(doc, TITLE, 2020, first_author=AUTHOR) == []


def test_multi_citation_parenthetical_does_not_borrow_other_year():
    doc = _doc("Joint supervision is used in (Chen et al. 2019; Wang et al. 2020).")
    assert locate_target_citations(doc, TITLE, 2020, first_author=AUTHOR) == []
