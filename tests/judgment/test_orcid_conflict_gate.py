"""身份口径收紧：署名 ORCID 与外部档案不一致时，不采用后者的头衔与计量。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.judgment.identity import ExternalAuthor, verify_identity  # noqa: E402

AUTHORSHIP = "0000-0002-7329-4738"
PROFILE = "0000-0003-2001-2474"


def externals() -> list[ExternalAuthor]:
    return [
        ExternalAuthor(source="oa_authorship", display_name="Jian Yang", orcid=AUTHORSHIP),
        ExternalAuthor(
            source="openalex",
            display_name="Jian Yang",
            affiliation="Pennsylvania State University",
            orcid=PROFILE,
            url=f"https://orcid.org/{PROFILE}",
            titles=["Fellow of the American Association for the Advancement of Science"],
            h_index=129,
            citation_count=122693,
        ),
    ]


def test_orcid_conflict_drops_titles_and_metrics():
    result = verify_identity(
        "Jian Yang",
        ["A One", "Jian Yang", "C Three", "D Four"],
        externals=externals(),
        registry={},
        registry_by_orcid={},
    )
    assert result.titles == []
    assert result.h_index == 0
    assert result.metric_source == ""
    assert result.anchor == "orcid:oa_authorship"
    assert "ORCID" in result.evidence_quote and "不一致" in result.evidence_quote
    assert result.relation in {"team_member", "team_work"}
    assert result.titles_verified is False


def test_matching_orcid_profile_is_still_used():
    profile = externals()[1]
    profile.orcid = AUTHORSHIP
    result = verify_identity(
        "Jian Yang",
        ["A One", "B Two", "C Three", "Jian Yang"],
        externals=[externals()[0], profile],
        registry={},
        registry_by_orcid={},
    )
    assert result.h_index == 129
    assert result.metric_source == "openalex"
    assert result.titles == ["Fellow of the American Association for the Advancement of Science"]


def test_without_authorship_orcid_name_profile_needs_affiliation_corroboration():
    """署名没有 ORCID 时，按姓名搜到的档案只能在机构核到后采信其计量。

    2026-12-19：旧口径把 S2/OpenAlex 首条同名档案的 h-index 直接记到引用者头上，
    实测把 STAR 论文的 Zefeng Cai 认成汕头大学医学院的同名者、Maosong Sun 认成
    江苏师范大学的那位。现在要求档案机构能在引用文献首页姓名附近找到。
    """
    # 首页与档案机构对不上：只能当同名候选，计量不许采信
    uncorroborated = verify_identity(
        "Jian Yang",
        ["A One", "B Two", "C Three", "Jian Yang"],
        externals=[externals()[1]],
        registry={},
        registry_by_orcid={},
        citer_page_text="Dept. of Computer Science, Demo University jianyang@demo.edu",
    )
    assert uncorroborated.h_index == 0
    assert uncorroborated.metric_confidence == "none"
    assert uncorroborated.confidence == "medium"
    assert "机构未在原文首页核到" in uncorroborated.evidence_quote

    # 首页能核到机构：仍按原口径回填计量
    corroborated = verify_identity(
        "Jian Yang",
        ["A One", "B Two", "C Three", "Jian Yang"],
        externals=[externals()[1]],
        registry={},
        registry_by_orcid={},
        citer_page_text=(
            "Pennsylvania State University, University Park, PA, USA "
            "Jian Yang is with the College of Information Sciences"
        ),
    )
    assert corroborated.h_index == 129
