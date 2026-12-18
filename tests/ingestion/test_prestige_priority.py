from __future__ import annotations

from types import SimpleNamespace

from citation_agent.ingestion.incoming import (
    promote_prestige_sources,
    sort_sources,
)
from citation_agent.ingestion.prestige import attach_prestige
from citation_agent.schemas import CitationSource


class FakeClient:
    def __init__(self, records):
        self.records = records
        self.calls = []

    def lookup_author_by_id(self, author_id):
        self.calls.append(author_id)
        if author_id not in self.records:
            raise LookupError(author_id)
        return dict(self.records[author_id])


def _source(source_id, *, authors=None, details=None, intents=(), influential=False):
    return CitationSource(
        source_id=source_id,
        title=f"Paper {source_id}",
        year=2024,
        dedup_key=source_id,
        authors=list(authors or []),
        author_details=list(details or []),
        s2_intents=list(intents),
        s2_influential=influential,
    )


REGISTRY = {
    "jie tang": [
        {
            "title": "AAAI Fellow",
            "source": "Wikidata 奖项目录",
            "url": "https://www.wikidata.org/entity/Q18748042",
            "person_qid": "Q123",
            "year": "2023",
            "affiliation_at_election": "Tsinghua University",
        }
    ],
    "li ming": [
        {
            "title": "IEEE Fellow",
            "source": "Wikidata 奖项目录",
            "url": "https://www.wikidata.org/entity/Q111734",
            "person_qid": "Q456",
            "year": "2020",
            "affiliation_at_election": "Example University",
        }
    ],
}


def test_attach_prestige_scores_priority_title_hindex_and_orders():
    s_low = _source(
        "s-low",
        authors=["Nobody Special"],
        intents=["methodology"],
        influential=True,
    )
    s_fellow = _source(
        "s-fellow",
        authors=["Jie Tang"],
        details=[{"name": "Jie Tang", "id": "A-fellow", "source": "OA"}],
    )
    s_priority = _source("s-priority", authors=["Priority Person"])
    s_high_h = _source(
        "s-high-h",
        authors=["High H"],
        details=[{"name": "High H", "id": "A-high", "source": "S2"}],
        intents=["result"],
    )
    s_wrong_person = _source(
        "s-wrong-h",
        authors=["Li Ming"],
        details=[{"name": "Li Ming", "id": "A-wrong", "source": "OA"}],
    )
    pairs = [
        (
            object(),
            [s_low, s_fellow, s_priority, s_high_h, s_wrong_person],
        )
    ]
    openalex = FakeClient(
        {
            "A-fellow": {
                "display_name": "Jie Tang",
                "h_index": 103,
                "orcid": "0000-0001",
                "affiliation": "Tsinghua University",
            },
            "A-wrong": {"display_name": "Different Person", "h_index": 99},
        }
    )
    s2 = FakeClient({"A-high": {"display_name": "High H", "h_index": 60}})
    profile = SimpleNamespace(priority_citers=["Priority Person"])
    stats = attach_prestige(
        pairs,
        profile=profile,
        registry=REGISTRY,
        openalex=openalex,
        s2=s2,
        offline=False,
        config={"retrieval.prestige_enabled": True, "retrieval.author_lookup_max": 10},
    )

    assert s_priority.prestige_score == 4
    assert any(b.startswith("priority_citer:") for b in s_priority.prestige_basis)
    assert s_fellow.prestige_score == 3  # 头衔分高于 h-index 分
    assert any("title_hit:Jie Tang=AAAI Fellow" in b for b in s_fellow.prestige_basis)
    assert s_high_h.prestige_score == 2
    assert any("h_index>=40:High H=60" in b for b in s_high_h.prestige_basis)
    # 同名但作者 ID 指到另一个 display_name：h-index 不能挂上；头衔命中仍是 3 分
    assert s_wrong_person.prestige_score == 3
    assert s_wrong_person.author_prestige["max_h_index"] == 0
    assert stats["priority_candidates"] == 1
    assert stats["titled_candidates"] == 2
    assert stats["high_h_candidates"] == 2  # Jie Tang 103 + High H 60
    assert stats["prestige_lookups"] == 3  # 三个不同作者 ID，各查一次
    assert openalex.calls.count("A-wrong") == 1

    # 声望分 0 时与原排序一致；priority 永远最前
    sort_sources(pairs[0][1])
    ids = [s.source_id for s in pairs[0][1]]
    assert ids[0] == "s-priority"
    # 具影响力/方法结果桶内按声望降序：s-high-h(2) 在 s-low(0) 前
    assert ids.index("s-high-h") < ids.index("s-low")
    # 配额前置：把高声望来源稳定提到最前，不丢其他来源
    sources = pairs[0][1]
    promote_prestige_sources(sources, 3)
    promoted_ids = [s.source_id for s in sources]
    assert promoted_ids[:3] == ["s-priority", "s-high-h", "s-fellow"]
    assert promoted_ids[-1] == "s-low" or "s-wrong-h" in promoted_ids


def test_attach_prestige_disabled_and_lookup_limit():
    s1 = _source(
        "s1",
        authors=["Jie Tang"],
        details=[{"name": "Jie Tang", "id": "A-1", "source": "OA"}],
    )
    pairs = [(object(), [s1])]
    stats = attach_prestige(
        pairs,
        profile=SimpleNamespace(priority_citers=[]),
        registry=REGISTRY,
        openalex=FakeClient({"A-1": {"display_name": "Jie Tang", "h_index": 50}}),
        s2=None,
        offline=False,
        config={"retrieval.prestige_enabled": False},
    )
    assert stats["prestige_candidates"] == 0
    assert s1.prestige_score == 0

    s2 = _source(
        "s2",
        authors=["Jie Tang"],
        details=[{"name": "Jie Tang", "id": "A-1", "source": "OA"}],
    )
    client = FakeClient({"A-1": {"display_name": "Jie Tang", "h_index": 50}})
    stats2 = attach_prestige(
        [(object(), [s2])],
        profile=SimpleNamespace(priority_citers=[]),
        registry=REGISTRY,
        openalex=client,
        s2=None,
        offline=False,
        config={"retrieval.prestige_enabled": True, "retrieval.author_lookup_max": 0},
    )
    assert client.calls == []
    assert stats2["prestige_lookup_limit_reached"] == 1
    # 没查计量也能靠本地头衔命中得分
    assert s2.prestige_score == 3


def test_sort_sources_without_prestige_keeps_old_priority():
    plain_influential = _source("influential", influential=True)
    plain_plain = _source("plain")
    sources = [plain_plain, plain_influential]
    sort_sources(sources)
    assert sources[0].source_id == "influential"
    assert promote_prestige_sources(sources, 5) == sources
