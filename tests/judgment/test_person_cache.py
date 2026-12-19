"""按人缓存：同一个人一轮只查一次（OpenAlex 作者 id → ORCID → 归一化姓名）。

缓存单位是"人"而不是"篇"：830 篇施引去重后作者数远小于篇数，
同一个人出现在多少篇里也只发一次作者档案请求。
"""

from __future__ import annotations

from citation_agent.agent.stages import judge


class _FakeOpenAlex:
    def __init__(self, records: dict[str, dict] | None = None) -> None:
        self.calls: list[str] = []
        self.records = records or {}

    def lookup_author_by_id(self, author_id: str) -> dict:
        self.calls.append(author_id)
        return self.records[author_id]

    def lookup_author(self, name: str) -> dict:
        self.calls.append(f"name:{name}")
        return {"display_name": name, "affiliation": "SJTU", "orcid": "", "h_index": 7}


class _FakeS2:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def lookup_author(self, name: str) -> dict:
        self.calls.append(name)
        return {"display_name": name, "affiliation": "UIUC", "orcid": "", "h_index": 42}


def test_same_author_id_only_fetched_once() -> None:
    judge.reset_online_cache()
    client = _FakeOpenAlex(
        {"A1": {"display_name": "Qinggang Zhang", "affiliation": "SJTU", "orcid": "0000-0002-1111", "h_index": 20}}
    )

    first = judge._author_by_id(client, "A1", "Qinggang Zhang")
    second = judge._author_by_id(client, "https://openalex.org/A1", "Q. Zhang")

    assert client.calls == ["A1"], "同一个人只该发一次请求"
    assert first is not None and second is not None
    assert first.h_index == second.h_index == 20
    stats = judge.person_cache_stats()
    assert stats["identity_person_cache_misses"] == 1
    assert stats["identity_person_cache_hits"] == 1


def test_orcid_reuses_profile_loaded_by_author_id() -> None:
    judge.reset_online_cache()
    client = _FakeOpenAlex(
        {"A2": {"display_name": "Dan Roth", "affiliation": "UIUC", "orcid": "0000-0003-9999", "h_index": 80}}
    )

    judge._author_by_id(client, "A2", "Dan Roth")
    reused = judge._cached_author_by_orcid("0000-0003-9999")

    assert reused is not None and reused.h_index == 80
    assert client.calls == ["A2"], "只带 ORCID 的那篇不该再发请求"


def test_cached_profile_is_copied_before_per_paper_rewrite() -> None:
    judge.reset_online_cache()
    client = _FakeOpenAlex(
        {"A3": {"display_name": "X", "affiliation": "SJTU", "orcid": "", "h_index": 5}}
    )

    paper_a = judge._author_by_id(client, "A3", "X")
    paper_a.affiliation = "这篇论文的署名机构"
    paper_b = judge._author_by_id(client, "A3", "X")

    assert paper_b.affiliation == "SJTU", "前一篇的机构改写不能串到后一篇"


def test_online_externals_cached_by_normalized_name() -> None:
    judge.reset_online_cache()
    s2 = _FakeS2()
    client = _FakeOpenAlex()

    judge._online_externals("Dan Roth", s2, client)
    judge._online_externals("Dan   Roth", s2, client)

    assert s2.calls == ["Dan Roth"], "同名（含空格差异）第二次直接命中缓存"
    assert judge.person_cache_stats()["identity_person_cache_hits"] >= 1
