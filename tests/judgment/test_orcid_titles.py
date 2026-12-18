"""ORCID 通道：名册带 P496、按 ORCID 反查、姓名命中但缺机构时的核验。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.judgment.identity import (  # noqa: E402
    ExternalAuthor,
    registry_orcid_index,
    title_registry_from_payload,
    verify_identity,
)
from citation_agent.judgment.titles import parse_orcid_awards, parse_wikidata_rows  # noqa: E402

WIKIDATA_PAYLOAD = {
    "results": {
        "bindings": [
            {
                "person": {"value": "http://www.wikidata.org/entity/Q67386311"},
                "personLabel": {"value": "Mohit Bansal"},
                "awardLabel": {"value": "AAAI Fellow"},
                "employerLabel": {"value": "University of North Carolina"},
                "date": {"value": "2025-01-01T00:00:00Z"},
                "orcid": {"value": "0000-0001-5522-1351"},
            }
        ]
    }
}


def test_registry_rows_keep_orcid():
    records = parse_wikidata_rows(WIKIDATA_PAYLOAD)
    assert records[0]["orcid"] == "0000-0001-5522-1351"
    registry = title_registry_from_payload(records)
    assert registry["mohit bansal"][0]["orcid"] == "0000-0001-5522-1351"


def test_orcid_index_groups_records_by_orcid():
    registry = title_registry_from_payload(parse_wikidata_rows(WIKIDATA_PAYLOAD))
    index = registry_orcid_index(registry)
    assert "0000-0001-5522-1351" in index
    assert index["0000-0001-5522-1351"][0]["title"] == "AAAI Fellow"


def test_name_hit_without_affiliation_becomes_orcid_confirmed():
    """ACL Wiki 只有姓名 → 上一轮全落 name_only；ORCID 对上才算核验通过。

    这里用“名册条目本身没有机构”的 ACL 形状，验证 ORCID 通道能把它判成
    orcid_confirmed，并且 confidence 提到 high、证据里留得下 Wikidata 地址。
    """
    registry = {
        "mohit bansal": [
            {
                "title": "ACL Fellow",
                "source": "ACL Wiki Fellows 名单",
                "url": "https://aclweb.org/aclwiki/ACL_Fellows",
                "affiliation_at_election": "",
                "year": "2021",
                "orcid": "0000-0001-5522-1351",
            }
        ]
    }
    index = registry_orcid_index(registry)
    external = ExternalAuthor(
        source="oa_authorship",
        display_name="Mohit Bansal",
        affiliation="UNC Chapel Hill",
        orcid="0000-0001-5522-1351",
    )
    result = verify_identity(
        "Mohit Bansal",
        ["Mohit Bansal", "Xin Wang"],
        externals=[external],
        registry=registry,
        registry_by_orcid=index,
    )
    assert result.titles == ["ACL Fellow"]
    assert result.titles_match == "orcid_confirmed"
    assert result.confidence == "high"


def test_orcid_reverse_lookup_supplies_titles_when_registry_lacks_orcid():
    registry = {
        "mohit bansal": [
            {
                "title": "ACL Fellow",
                "source": "ACL Wiki Fellows 名单",
                "url": "https://aclweb.org/aclwiki/ACL_Fellows",
                "affiliation_at_election": "",
                "year": "2021",
                "orcid": "",
            }
        ]
    }
    external = ExternalAuthor(
        source="oa_authorship",
        display_name="Mohit Bansal",
        affiliation="",
        orcid="0000-0001-5522-1351",
    )

    def lookup(orcid: str):
        assert orcid == "0000-0001-5522-1351"
        return "Q67386311", parse_orcid_awards(WIKIDATA_PAYLOAD, orcid)[1]

    result = verify_identity(
        "Mohit Bansal",
        ["Mohit Bansal"],
        externals=[external],
        registry=registry,
        registry_by_orcid={},
        orcid_title_lookup=lookup,
    )
    assert "AAAI Fellow" in result.titles
    assert result.titles_match == "orcid_confirmed"
    assert any("wikidata.org" in str(ev.get("url", "")) for ev in result.title_evidence)


def test_orcid_lookup_without_award_keeps_name_only():
    registry = {
        "dan roth": [
            {
                "title": "ACL Fellow",
                "source": "ACL Wiki Fellows 名单",
                "url": "https://aclweb.org/aclwiki/ACL_Fellows",
                "affiliation_at_election": "",
                "year": "2012",
                "orcid": "",
            }
        ]
    }
    external = ExternalAuthor(
        source="oa_authorship", display_name="Dan Roth", affiliation="", orcid="0009-0002-1447-5173"
    )
    result = verify_identity(
        "Dan Roth",
        ["Dan Roth"],
        externals=[external],
        registry=registry,
        registry_by_orcid={},
        orcid_title_lookup=lambda _o: ("", []),
    )
    assert result.titles == ["ACL Fellow"]
    # 查不到奖项时不能升格成已核验，否则等于用姓名冒充 ORCID
    assert result.titles_match in {"name_only", "no_affiliation"}
