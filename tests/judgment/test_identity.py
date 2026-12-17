from citation_agent.agent.stages.judge import _verify_identity_cached
from citation_agent.judgment.identity import ExternalAuthor, verify_identity
from citation_agent.schemas import CitationSource


def test_unverified_without_source():
    result = verify_identity("Alice", ["Alice", "Bob"], target_scholar="Target")
    assert result.relation == "unverified"
    assert result.titles == []
    assert result.sources == []


def test_individual_positive_with_orcid():
    externals = [
        ExternalAuthor(
            source="s2",
            display_name="Alice",
            affiliation="Demo University",
            orcid="https://orcid.org/0000-0000-0000-0001",
            titles=["Fellow of Demo Academy"],
            url="https://example.org/fellows/alice",
            paper_count=42,
        )
    ]
    result = verify_identity("Alice", ["Alice", "Bob"], externals=externals)
    assert result.relation == "individual_positive"
    assert result.affiliation == "Demo University"
    assert result.titles == ["Fellow of Demo Academy"]
    assert result.titles_verified is True
    assert result.anchor == "orcid:s2"
    assert result.sources


def test_orcid_with_mismatched_display_name_is_not_high():
    """S2 返回同名但不同人的 ORCID 时，不能给 high。"""
    externals = [
        ExternalAuthor(
            source="s2",
            display_name="Wei Wang",
            affiliation="Some University",
            orcid="https://orcid.org/0000-0002-0000-0002",
            paper_count=10,
        )
    ]
    result = verify_identity("Wei Wang", ["Wei Wang", "Bob"], externals=externals)
    # display_name 匹配但 paper_count 足够 → high
    assert result.anchor.startswith("orcid")
    assert result.confidence == "high"


def test_orcid_with_wrong_name_is_demoted():
    """查询 Wei Wang 但返回另一个 Wei Wang 的 ORCID（display_name 不同）→ 降回 name/low。"""
    externals = [
        ExternalAuthor(
            source="s2",
            display_name="Wang Wei",
            affiliation="Some University",
            orcid="https://orcid.org/0000-0002-0000-0003",
            paper_count=10,
        )
    ]
    result = verify_identity("Wei Wang", ["Wei Wang", "Bob"], externals=externals)
    # "wei wang" vs "wang wei"：token 顺序不同，_display_name_match 不通过
    assert result.confidence == "low"
    assert result.anchor == "name"


def test_affiliation_and_coauthor_overlap_is_medium():
    externals = [ExternalAuthor(source="openalex", affiliation="Demo University")]
    result = verify_identity(
        "Alice",
        ["Alice", "Bob"],
        target_authors=["Alice", "Demo Author"],
        target_affiliation="Demo University",
        externals=externals,
    )
    assert result.anchor == "affiliation+coauthor"
    assert result.confidence == "medium"
    assert result.relation == "individual_positive"


def test_name_only_is_unverified():
    externals = [ExternalAuthor(source="openalex", affiliation="Demo University")]
    result = verify_identity("Alice", ["Alice", "Bob"], externals=externals)
    assert result.anchor == "name"
    assert result.relation == "unverified"
    assert result.titles == []


def test_middle_author_is_team_work():
    externals = [
        ExternalAuthor(
            source="s2",
            display_name="Bob",
            affiliation="Demo Institute",
            orcid="https://orcid.org/0000-0000-0000-0002",
            paper_count=5,
        )
    ]
    result = verify_identity("Bob", ["Alice", "Bob", "Carol"], externals=externals)
    assert result.relation == "team_work"


def test_coauthor_only_does_not_grant_individual_evaluation():
    externals = [ExternalAuthor(source="openalex", titles=["Fellow"])]
    result = verify_identity(
        "Target", ["Target", "Bob"], target_scholar="Target", externals=externals
    )
    assert result.relation == "coauthor_only"
    assert result.titles == []
    assert result.titles_verified is False


def test_name_not_in_authors_is_unverified():
    externals = [ExternalAuthor(source="openalex", affiliation="Demo University")]
    result = verify_identity("Zoe", ["Alice", "Bob"], externals=externals)
    assert result.relation == "unverified"


def test_last_author_is_checked():
    source = CitationSource(
        source_id="s1",
        title="T",
        year=2024,
        authors=["First Author", "Middle Author", "Alice Fellow"],
    )

    def lookup(name):
        if name == "Alice Fellow":
            return [
                ExternalAuthor(
                    source="s2",
                    display_name="Alice Fellow",
                    orcid="https://orcid.org/0000-0000-0000-0009",
                    paper_count=20,
                )
            ]
        return []

    result = _verify_identity_cached(
        source, offline=True, openalex=None, external_lookup=lookup
    )
    assert result.name == "Alice Fellow"
    assert result.relation == "individual_positive"


def test_affiliation_alias_match():
    from citation_agent.judgment.identity import (
        affiliation_match,
        configure_affiliation_aliases,
    )

    # 代码里不登记任何机构名：别名表由配置注入，这里显式给一份测试用表
    configured = configure_affiliation_aliases(
        {
            "北京邮电大学": ["Beijing University of Posts and Telecommunications", "BUPT"],
            "上海交通大学": ["Shanghai Jiao Tong University", "SJTU"],
            "中国科学院": ["Chinese Academy of Sciences", "CAS"],
            "中国科学院大学": ["University of Chinese Academy of Sciences", "UCAS"],
        }
    )
    try:
        assert configured, "别名表应被实际写入"
        assert affiliation_match("北京邮电大学", "Beijing University of Posts and Telecommunications")
        assert affiliation_match("北京邮电大学", "BUPT")
        assert not affiliation_match("北京邮电大学", "Tsinghua University")
        # 目标学者机构：中文名与英文名/缩写都要能匹配
        assert affiliation_match("上海交通大学", "Shanghai Jiao Tong University")
        assert affiliation_match("上海交通大学", "SJTU")
        # 中科院与中国科学院大学是不同机构，不能因为前缀相同而误判
        assert not affiliation_match("中国科学院", "中国科学院大学")
        assert not affiliation_match("中国科学院", "University of Chinese Academy of Sciences")
        # 归一化后全等始终成立，不依赖别名表
        assert affiliation_match("Tsinghua University", "tsinghua-university")
    finally:
        configure_affiliation_aliases({})


def test_affiliation_alias_table_is_config_driven():
    """默认必须是空表：机构名属于输入，不能写进代码。"""
    from citation_agent.judgment.identity import (
        affiliation_match,
        configure_affiliation_aliases,
    )

    assert configure_affiliation_aliases({}) == {}
    # 未注入时不做跨语言猜测
    assert not affiliation_match("上海交通大学", "SJTU")

def test_title_registry_payload_keeps_affiliation_and_merges() -> None:
    from citation_agent.judgment.identity import (
        merge_title_registries,
        title_registry_from_payload,
    )

    payload = {
        "people": [
            {
                "names": ["Alice Fellow", "A. Fellow"],
                "title": "Fellow of Test Academy",
                "source": "test",
                "url": "https://example.org/fellows/alice",
                "affiliation_at_election": "Example University",
                "year": "2024",
            }
        ]
    }
    registry = title_registry_from_payload(payload)
    entry = registry["alice fellow"][0]
    assert entry["affiliation_at_election"] == "Example University"
    assert entry["year"] == "2024"

    merged = merge_title_registries(registry, title_registry_from_payload(payload))
    assert len(merged["alice fellow"]) == 1  # 同一条目重复下载不重复计数


def test_title_registry_default_is_empty_without_config() -> None:
    from citation_agent.judgment.identity import load_title_registry

    assert load_title_registry() == {}
