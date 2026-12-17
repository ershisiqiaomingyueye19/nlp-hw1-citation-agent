"""头衔核验的机构比对：不能靠 "south"/"tech" 这类通用词把同名的人认成 Fellow。"""

from __future__ import annotations

from citation_agent.judgment.identity import (
    affiliation_confirmed,
    declared_affiliations,
    gate_common_name,
)

REGISTRY = {
    "jie tang": [
        {"title": "AAAI Fellow", "affiliation_at_election": "Tsinghua University", "source": "wikidata"}
    ],
    "wei wang": [
        {"title": "ACM Fellow", "affiliation_at_election": "University of California, Los Angeles", "source": "wikidata"},
        {"title": "ACM Fellow", "affiliation_at_election": "Nanjing Tech University", "source": "wikidata"},
    ],
}

PAGE_WRONG = "Jie Tang, Wei Wang\nSouth China University of Technology, Nanjing Tech University\nAbstract ..."


def test_generic_words_alone_do_not_confirm():
    assert affiliation_confirmed("Jie Tang", [], REGISTRY, PAGE_WRONG) == "unconfirmed"


def test_common_surname_with_multiple_people_is_downgraded():
    """Wei Wang 的机构能撞上名册，但名册里这个姓名对应两个单位 → 只算疑似。"""
    assert affiliation_confirmed("Wei Wang", [], REGISTRY, PAGE_WRONG) == "confirmed"
    assert gate_common_name("confirmed", "Wei Wang", [], REGISTRY, "common") == "name_only"
    # 罕见姓名不受这条影响
    assert gate_common_name("confirmed", "Jie Tang", [], REGISTRY, "rare") == "confirmed"


def test_distinctive_single_token_confirms():
    page = "Jie Tang\nTsinghua University, Beijing, China\nAbstract"
    assert affiliation_confirmed("Jie Tang", [], REGISTRY, page) == "confirmed"


def test_affiliation_far_from_the_name_does_not_confirm():
    """同一页上有 Tsinghua，但离 Jie Tang 十万八千里（别的单位/脚注）→ 不能确认。"""
    page = "Jie Tang\nSouth China University of Technology\n" + "filler " * 60 + "\nTsinghua University"
    assert affiliation_confirmed("Jie Tang", [], REGISTRY, page) == "unconfirmed"


def test_reference_section_affiliation_is_ignored():
    """参考文献里出现 Tsinghua 不算该作者的单位：只看首页前 1500 字符。"""
    page = "Jie Tang\nSouth China University of Technology\n" + "x " * 700 + "\nTsinghua University"
    assert affiliation_confirmed("Jie Tang", [], REGISTRY, page) == "unconfirmed"


def test_multi_token_match_confirms():
    page = "Wei Wang\nUniversity of California, Los Angeles\nAbstract"
    assert affiliation_confirmed("Wei Wang", [], REGISTRY, page) == "confirmed"


def test_declared_affiliations_dedupes():
    assert declared_affiliations("Wei Wang", [], REGISTRY) == [
        "University of California, Los Angeles",
        "Nanjing Tech University",
    ]


def test_no_affiliation_registry_is_reported_as_such():
    assert affiliation_confirmed("Dan Roth", [], {"dan roth": [{"title": "ACL Fellow"}]}, PAGE_WRONG) == "no_affiliation"

def test_registry_ambiguity_is_a_caveat_not_a_downgrade():
    """名册里同名者挂靠多个机构 ≠ 不能确认：首页机构窗口命中仍有定位信息。"""
    from citation_agent.judgment.identity import name_rarity

    # 两个词的名字 + 名册里同名两人 → ambiguous（提示复核），不是 common（不让确认）
    assert name_rarity("Wei Wang", REGISTRY) == "ambiguous"
    assert gate_common_name("confirmed", "Wei Wang", [], REGISTRY, "ambiguous") == "confirmed"
    # 单词姓名仍然按“极度歧义”处理（名册里有同名多机构时也只给疑似）
    one_word_registry = {"zhang": [
        {"title": "ACL Fellow", "affiliation_at_election": "Peking University", "source": "wikidata"},
        {"title": "ACM Fellow", "affiliation_at_election": "Tsinghua University", "source": "wikidata"},
    ]}
    assert name_rarity("Zhang", one_word_registry) == "common"
    assert gate_common_name("confirmed", "Zhang", [], one_word_registry, "common") == "name_only"
