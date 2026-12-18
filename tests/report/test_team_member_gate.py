"""报告口径：中间作者即使 h-index 很高，也只能单列"仅团队参与"。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.report.render.markdown import _high_impact_citers  # noqa: E402
from citation_agent.schemas import EvidenceItem  # noqa: E402


def item(name: str, relation: str, position: int, *, h_index: int, titles=None) -> EvidenceItem:
    return EvidenceItem(
        evidence_id="E001",
        source_id="src-test",
        target_paper_id="p1",
        read_version="published",
        location={},
        quote="we extend LGESQL to the contextual setting.",
        labels={},
        category="method_extend",
        identity={
            "name": name,
            "relation": relation,
            "anchor": "orcid:oa_authorship",
            "titles": titles or [],
            "titles_match": "orcid_confirmed" if titles else "",
            "h_index": h_index,
            "position": position,
        },
        verification_source="oa_authorship",
        link="https://example.org/p.pdf",
        status="judged",
        judge_method="llm",
    )


def test_team_member_never_enters_verified_list():
    body = _high_impact_citers([item("Wei Liu", "team_member", 2, h_index=124)])
    verified_part = body.split("仅团队参与")[0]
    assert "Wei Liu" not in verified_part
    assert "仅团队参与" in body and "Wei Liu" in body.split("仅团队参与")[1]


def test_first_author_with_h_index_is_verified():
    body = _high_impact_citers([item("Solo Author", "individual_positive", 1, h_index=88)])
    assert "Solo Author" in body.split("仅团队参与")[0]
    assert "已核验的正面引用者" in body
