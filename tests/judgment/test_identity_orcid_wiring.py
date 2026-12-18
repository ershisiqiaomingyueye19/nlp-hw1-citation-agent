"""身份核验接线：书目 ORCID 必须能一路传到 verify_identity，并判成 orcid_confirmed。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.agent.stages.judge import _verify_identity_cached  # noqa: E402
from citation_agent.judgment.identity import registry_orcid_index  # noqa: E402
from citation_agent.schemas import CitationSource  # noqa: E402

REGISTRY = {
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


def make_source() -> CitationSource:
    return CitationSource(
        source_id="src-1",
        title="Some citing paper",
        year=2023,
        authors=["Mohit Bansal", "Xin Wang"],
        authors_from="bibliographic_metadata",
        author_details=[
            {"name": "Mohit Bansal", "institution": "UNC", "orcid": "0000-0001-5522-1351"},
            {"name": "Xin Wang", "institution": "", "orcid": ""},
        ],
    )


def test_authorship_orcid_reaches_verify_identity():
    result = _verify_identity_cached(
        make_source(),
        offline=True,
        openalex=None,
        registry=REGISTRY,
        registry_by_orcid=registry_orcid_index(REGISTRY),
        orcid_title_lookup=None,
    )
    assert result.name == "Mohit Bansal"
    assert result.titles == ["ACL Fellow"]
    assert result.titles_match == "orcid_confirmed"


def test_orcid_lookup_is_only_called_for_registry_name_hits():
    calls: list[str] = []

    def lookup(orcid: str):
        calls.append(orcid)
        return "", []

    source = make_source()
    source.author_details = [
        {"name": "Nobody Atall", "institution": "", "orcid": "0000-0009-0009-0009"},
    ]
    source.authors = ["Nobody Atall", "Xin Wang"]
    _verify_identity_cached(
        source,
        offline=True,
        openalex=None,
        registry=REGISTRY,
        registry_by_orcid={},
        orcid_title_lookup=lookup,
    )
    # 没命中名册就不该消耗 ORCID 反查预算
    assert calls == []
