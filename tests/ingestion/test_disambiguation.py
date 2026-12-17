from citation_agent.ingestion.disambiguation import disambiguate
from citation_agent.schemas import PaperRecord, ScholarProfile


def _profile() -> ScholarProfile:
    return ScholarProfile(
        name="Lu Chen",
        homepage="https://example.org",
        affiliation="Demo University",
        year_from=2018,
        year_to=2026,
        whitelist_titles=["A Simple Long-Context Compression Method"],
        collaborators=["Alice Fellow"],
    )


def test_whitelist_title_is_confirmed():
    paper = PaperRecord(
        paper_id="p1",
        title="A Simple Long-Context Compression Method",
        year=2022,
        authors=["Lu Chen"],
        institutions=["Demo University"],
    )
    decisions = disambiguate(_profile(), [paper])
    assert decisions[0].state == "confirmed"


def test_unrelated_paper_is_excluded():
    paper = PaperRecord(paper_id="p2", title="High Energy Physics", year=2010)
    decisions = disambiguate(_profile(), [paper])
    assert decisions[0].state == "excluded"


def test_pending_can_be_resolved_by_llm_only_when_asked():
    paper = PaperRecord(
        paper_id="p3",
        title="Another Paper",
        year=2020,
        authors=["Lu Chen"],
        institutions=["Other University"],
    )
    decisions = disambiguate(_profile(), [paper])
    assert decisions[0].state == "pending"

    resolved = disambiguate(_profile(), [paper], llm_judge=lambda p: True)
    assert resolved[0].state == "confirmed"


def test_bind_author_credit_recomputes_after_late_enrichment():
    """打分后才补进 authorship 明细的论文，排序前要重算一次通讯标记。"""
    from citation_agent.ingestion.disambiguation import bind_author_credit

    paper = PaperRecord(
        paper_id="p5",
        title="Late Enriched Paper",
        year=2023,
        authors=["A One", "Lu Chen", "B Two"],
        author_details=[
            {"name": "A One"},
            {"name": "Lu Chen"},
            {"name": "B Two"},
        ],
    )
    paper.author_position = "middle"
    # 回查补进了带 corresponding 的明细
    paper.author_details += [
        {"name": "A One", "corresponding": False},
        {"name": "Lu Chen", "corresponding": True},
        {"name": "B Two", "corresponding": False},
    ]
    bind_author_credit(_profile(), [paper])
    assert paper.is_corresponding is True
    assert paper.author_position == "middle"


def test_corresponding_flag_survives_misaligned_merged_author_lists():
    """合并后 author_details 会同时含 S2 与 OpenAlex 两份作者表，下标不对齐。

    通讯标记只出现在 OpenAlex 那份里，必须按姓名匹配所有同名条目才能取到。
    """
    paper = PaperRecord(
        paper_id="p4",
        title="A Simple Long-Context Compression Method",
        year=2022,
        authors=["Ruisheng Cao", "Lu Chen", "Zhi Chen", "Kai Yu"],
        author_details=[
            {"name": "Ruisheng Cao"},
            {"name": "Lu Chen"},
            {"name": "Zhi Chen"},
            {"name": "Kai Yu"},
            {"name": "Ruisheng Cao", "corresponding": False},
            {"name": "Lu Chen", "corresponding": True},
            {"name": "Zhi Chen", "corresponding": False},
            {"name": "Kai Yu", "corresponding": False},
        ],
    )
    decision = disambiguate(_profile(), [paper])[0]
    assert decision.paper.author_position == "middle"
    assert decision.paper.is_corresponding is True
