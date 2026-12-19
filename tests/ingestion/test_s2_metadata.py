"""S2 引用级元数据（片段 / 意图 / 是否具影响力）的采集与消费。

这块以前是死代码：字段没在 fields 里请求，contexts 永远为空，兜底逻辑从未生效。
测试直接锁住"解析得到、合并保留、排序优先、按标签交叉核验"四件事。
"""

from __future__ import annotations

from citation_agent.agent.stages.aggregate import identity_eminence, intent_agreement
from citation_agent.ingestion.clients import SemanticScholarClient
from citation_agent.ingestion.versions import as_source, merge_papers
from citation_agent.schemas import CitationSource, EvidenceItem, PaperRecord


def _s2_item(paper_id: str = "p1", title: str = "A paper", year: int = 2023) -> dict:
    return {
        "paperId": paper_id,
        "title": title,
        "year": year,
        "externalIds": {"DOI": "10.1234/demo"},
        "authors": [{"name": "Alice"}, {"name": "Bob"}],
        "citationCount": 5,
    }


def test_to_source_keeps_contexts_intents_and_flag():
    item = _s2_item()
    source = SemanticScholarClient._to_source(
        item,
        contexts=["We adopt the graph encoder of [12].", "Second span."],
        intents=["methodology", "result"],
        influential=True,
    )
    assert source is not None
    assert source.s2_contexts == ["We adopt the graph encoder of [12].", "Second span."]
    assert source.s2_intents == ["methodology", "result"]
    assert source.s2_influential is True


def test_to_source_defaults_are_empty_not_shared():
    first = SemanticScholarClient._to_source(_s2_item())
    second = SemanticScholarClient._to_source(_s2_item())
    assert first.s2_contexts == [] and first.s2_intents == [] and first.s2_influential is False
    first.s2_contexts.append("mutated")
    assert second.s2_contexts == []


def test_merge_keeps_s2_metadata_across_versions():
    left = PaperRecord(
        paper_id="p1",
        title="Same Paper",
        year=2023,
        doi="10.1234/demo",
        s2_contexts=["span from OA-side record"],
        s2_intents=["background"],
        s2_influential=False,
    )
    right = PaperRecord(
        paper_id="p2",
        title="Same Paper",
        year=2023,
        doi="10.1234/demo",
        s2_contexts=["span from S2 record", "span from OA-side record"],
        s2_intents=["methodology"],
        s2_influential=True,
    )
    merged = merge_papers([left, right])[0]
    assert merged.s2_contexts == ["span from OA-side record", "span from S2 record"]
    assert merged.s2_intents == ["background", "methodology"]
    assert merged.s2_influential is True

    source = as_source(merged, {"S2"})
    assert source.s2_influential is True
    assert len(source.s2_contexts) == 2


def _evidence(**kwargs) -> EvidenceItem:
    base = dict(
        evidence_id="E01",
        source_id="src-1",
        target_paper_id="W1",
        read_version="published",
        location={},
        quote="We use it.",
        labels={},
        category="method_adopt",
        identity={},
        verification_source="",
        link="",
        status="judged",
    )
    base.update(kwargs)
    return EvidenceItem(**base)


def test_intent_agreement_uses_intersection_and_skips_unmapped():
    agree = _evidence(s2_intents=["methodology", "result"])
    disagree = _evidence(evidence_id="E02", source_id="src-2", s2_intents=["background"])
    unmapped = _evidence(evidence_id="E03", category="negative", s2_intents=["background"])
    no_s2 = _evidence(evidence_id="E04", source_id="src-3", category="background", s2_intents=[])

    result = intent_agreement([agree, disagree, unmapped, no_s2])
    assert result["compared"] == 2
    assert result["agree"] == 1
    assert result["rate"] == 0.5
    assert {row["evidence_id"] for row in result["detail"]} == {"E01", "E02"}


def test_identity_eminence_requires_anchor_and_title_confirmation():
    high = _evidence(
        identity={
            "relation": "individual_positive",
            "titles": ["IEEE Fellow"],
            "titles_match": "confirmed_manual",
            "h_index": 55,
            "confidence": "high",
        }
    )
    unconfirmed = _evidence(
        evidence_id="E02",
        source_id="src-2",
        identity={
            "relation": "individual_positive",
            "titles": ["IEEE Fellow"],
            "titles_match": "unconfirmed",
            "h_index": 12,
            "confidence": "high",
        },
    )
    weak_anchor = _evidence(
        evidence_id="E03",
        source_id="src-3",
        identity={"relation": "unverified", "h_index": 90, "confidence": "low"},
    )
    counts = identity_eminence([high, unconfirmed, weak_anchor])
    assert counts == {
        "titled_sources": 1,
        # 机构对不上的同名者要单列成"疑似"，不能悄悄消失，也不能算已确认
        "titled_name_only": 1,
        "titled_orcid_confirmed": 0,
        "highly_cited_sources": 1,
        # 覆盖统计：这两项用来回答"多少篇真的查到了人和计量"
        "identity_with_metrics": 2,
        "identity_hard_anchor": 0,
    }


def test_citation_source_roundtrip_keeps_s2_fields():
    source = CitationSource(
        source_id="src-x",
        title="T",
        year=2024,
        s2_contexts=["a"],
        s2_intents=["background"],
        s2_influential=True,
    )
    restored = CitationSource.from_dict(source.to_dict())
    assert restored.s2_influential is True
    assert restored.s2_intents == ["background"]