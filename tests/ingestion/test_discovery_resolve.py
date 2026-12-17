"""作者档案定位：给了机构就必须机构对得上，别把同名的别人当成目标学者。"""

from __future__ import annotations

from citation_agent.ingestion.discovery import resolve_author_ids
from citation_agent.schemas import ScholarProfile


class FakeClient:
    """按 URL 分流：/institutions 返回机构，/authors 返回同名作者候选。"""

    def __init__(self, authors, institutions=None):
        self.authors = authors
        self.institutions = institutions if institutions is not None else []
        self.stopped = False
        self.calls = 0

    def get(self, url, params=None, **kwargs):
        self.calls += 1
        if "/institutions" in url:
            return {"results": self.institutions}
        return {"results": self.authors}


TSINGHUA = [{"id": "https://openalex.org/I99006", "display_name": "Tsinghua University"}]


def _profile(**overrides) -> ScholarProfile:
    base = dict(
        name="张伟",
        year_from=2015,
        year_to=2026,
        homepage="",
        affiliation="清华大学",
        name_variants=["Wei Zhang"],
    )
    base.update(overrides)
    return ScholarProfile(**base)


def test_prefers_affiliation_match_over_merely_having_orcid():
    client = FakeClient(
        authors=[
            {
                "id": "https://openalex.org/A1",
                "display_name": "Wei Zhang",
                "orcid": "https://orcid.org/0000-0001-0000-0001",
                "last_known_institutions": [
                    {"id": "https://openalex.org/I1", "display_name": "Portland State University"}
                ],
            },
            {
                "id": "https://openalex.org/A2",
                "display_name": "Wei Zhang",
                "orcid": None,
                "last_known_institutions": [
                    {"id": "https://openalex.org/I99006", "display_name": "Tsinghua University"}
                ],
            },
        ],
        institutions=TSINGHUA,
    )
    ids = resolve_author_ids(client, _profile(), lambda **kwargs: None)
    assert ids == ["https://openalex.org/A2"]


def test_chinese_institution_matches_by_resolved_id():
    """机构名是中文时，靠机构接口返回的 ID / 英文名对上，而不是字符串包含。"""
    client = FakeClient(
        authors=[
            {
                "id": "https://openalex.org/A2",
                "display_name": "Wei Zhang",
                "orcid": None,
                "last_known_institutions": [
                    {"id": "https://openalex.org/I99006", "display_name": "Tsinghua University"}
                ],
            }
        ],
        institutions=TSINGHUA,
    )
    ids = resolve_author_ids(client, _profile(), lambda **kwargs: None)
    assert ids == ["https://openalex.org/A2"]


def test_rejects_homonym_when_no_institution_matches():
    client = FakeClient(
        authors=[
            {
                "id": "https://openalex.org/A1",
                "display_name": "Wei Zhang",
                "orcid": "https://orcid.org/0000-0001-0000-0001",
                "last_known_institutions": [
                    {"id": "https://openalex.org/I1", "display_name": "Portland State University"}
                ],
            }
        ],
        institutions=TSINGHUA,
    )
    decisions: list[dict] = []
    ids = resolve_author_ids(client, _profile(), lambda **kwargs: decisions.append(kwargs))
    assert ids == []
    assert any("未能定位" in d.get("trigger", "") for d in decisions)