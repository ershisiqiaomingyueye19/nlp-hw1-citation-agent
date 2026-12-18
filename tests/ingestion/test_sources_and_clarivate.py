"""数据源开关与 Clarivate 接入：关掉的源必须"一次请求都不发"，不是查完再丢。"""

from __future__ import annotations

import pytest

from citation_agent.config import DEFAULT_CONFIG, Config
from citation_agent.ingestion.clarivate import ClarivateClient, citation_count
from citation_agent.ingestion.incoming import collect_incoming
from citation_agent.ingestion.sources import (
    describe,
    is_enabled,
    policy_from_options,
    source_policy,
)
from citation_agent.schemas import PaperRecord, ScholarProfile


def _profile() -> ScholarProfile:
    return ScholarProfile(
        name="Lu Chen",
        name_variants=["陈露"],
        affiliation="Shanghai Jiao Tong University",
        year_from=2015,
        year_to=2026,
    )


def _target() -> PaperRecord:
    return PaperRecord(
        "W1", "Target", 2020, doi="10.1/target", source_ids={"OA": ["W1"], "S2": ["S1"]}, dedup_key="W1"
    )


def _ignore(**kwargs):
    return None


def test_default_policy_is_all_on_except_clarivate():
    policy = source_policy(Config(data=dict(DEFAULT_CONFIG)))
    assert policy == {
        "openalex": True,
        "semantic_scholar": True,
        "crossref": True,
        "orcid": True,
        "dblp": True,
        "opencitations": True,
        "clarivate": False,
    }


def test_config_can_turn_a_source_off():
    config = Config(data={"sources": {"semantic_scholar": {"enabled": False}}})
    policy = source_policy(config)
    assert policy["semantic_scholar"] is False
    assert policy["openalex"] is True
    assert is_enabled(policy, "openalex") and not is_enabled(policy, "semantic_scholar")


def test_policy_can_ride_inside_collection_options():
    policy = policy_from_options({"page_size": 100, "_sources": {"openalex": False}})
    assert policy["openalex"] is False and policy["crossref"] is True


def test_describe_marks_missing_credentials(monkeypatch):
    monkeypatch.delenv("CLARIVATE_API_KEY", raising=False)
    rows = {row["key"]: row for row in describe(None)}
    assert rows["clarivate"]["key_present"] is False
    assert rows["clarivate"]["default"] is False
    assert rows["openalex"]["role"]  # 每行都要说清"它负责什么"


def test_disabled_source_sends_no_request(tmp_path, monkeypatch):
    """关掉 OpenAlex / S2 后，施引枚举不能给这两个站点再发请求。"""
    from citation_agent.ingestion.budget import Budget
    from citation_agent.ingestion.snapshots import SnapshotClient
    from citation_agent.utils.http import HttpClient

    client = SnapshotClient(HttpClient(), Budget(), tmp_path)
    calls: list[str] = []

    def fake_pages(source, url, params, options, label):
        calls.append(source)
        yield from ()

    monkeypatch.setattr(client, "pages", fake_pages)
    options = {"page_size": 100, "max_pages": 2, "_sources": {"openalex": False, "semantic_scholar": False}}
    coverage: dict = {}
    pairs = collect_incoming(client, [_target()], options, _profile(), coverage, _ignore)
    assert calls == []
    assert pairs and pairs[0][1] == []


def test_only_enabled_source_is_queried(tmp_path, monkeypatch):
    from citation_agent.ingestion.budget import Budget
    from citation_agent.ingestion.snapshots import SnapshotClient
    from citation_agent.utils.http import HttpClient

    client = SnapshotClient(HttpClient(), Budget(), tmp_path)
    calls: list[str] = []

    def fake_pages(source, url, params, options, label):
        calls.append(source)
        yield from ()

    monkeypatch.setattr(client, "pages", fake_pages)
    options = {"page_size": 100, "max_pages": 2, "_sources": {"semantic_scholar": False}}
    collect_incoming(client, [_target()], options, _profile(), {}, _ignore)
    assert calls == ["OA"]


# ---------------------------------------------------------------- Clarivate


def _hit(**over):
    hit = {
        "uid": "WOS:000123456700001",
        "title": "A Paper About Dialogue",
        "names": {"authors": [{"displayName": "Chen, Lu"}, {"wosStandard": "Wang, X."}]},
        "source": {"sourceTitle": "ACL", "publishYear": 2021},
        "identifiers": {"doi": "10.18653/V1/2021.ACL-LONG.1"},
        "citations": [{"citingArticles": 42}],
    }
    hit.update(over)
    return hit


def test_hit_maps_to_paper_record():
    paper = ClarivateClient._to_paper(_hit())
    assert paper is not None
    assert paper.paper_id == "WOS:000123456700001"
    assert paper.source_ids == {"WOS": ["WOS:000123456700001"]}
    assert paper.citation_counts == {"WOS": 42}
    assert paper.citation_count == 42
    assert paper.year == 2021 and paper.venue == "ACL"
    assert paper.doi == "10.18653/v1/2021.acl-long.1"
    assert paper.authors == ["Chen, Lu", "Wang, X."]
    # 定位链接由 UID 拼出，不猜别的域名
    assert paper.locations[0]["landing_page_url"].endswith("WOS:000123456700001")


def test_hit_without_uid_or_title_is_dropped():
    assert ClarivateClient._to_paper(_hit(uid="")) is None
    assert ClarivateClient._to_paper(_hit(title="")) is None


@pytest.mark.parametrize(
    "citations,expected",
    [([{"count": 7}], 7), (5, 5), (None, None), ([{"other": 1}], None), ({"n": 1}, None)],
)
def test_citation_count_variants(citations, expected):
    assert citation_count({"citations": citations}) == expected


class _FakeHttp:
    def __init__(self, payload):
        self.payload = payload
        self.calls: list[tuple[str, dict]] = []

    def get_json(self, url, params=None, headers=None, **kw):
        self.calls.append((url, dict(params or {})))
        return self.payload


def test_client_without_key_never_requests(tmp_path):
    from citation_agent.ingestion.budget import Budget

    http = _FakeHttp({"hits": []})
    client = ClarivateClient(http, Budget(), api_key="")
    assert client.available is False
    with pytest.raises(LookupError):
        client.search("AU=(Chen)")
    assert http.calls == []


def test_citing_papers_uses_configured_template(tmp_path):
    from citation_agent.ingestion.budget import Budget

    http = _FakeHttp({"hits": [_hit()]})
    client = ClarivateClient(http, Budget(), api_key="k")
    papers = client.citing_papers(uid="WOS:1", template="CITING:({uid})")
    assert len(papers) == 1 and papers[0].paper_id.startswith("WOS:")
    url, params = http.calls[0]
    assert url.endswith("/documents")
    assert params["q"] == "CITING:(WOS:1)" and params["db"] == "WOS"

    # 只有 DOI 时走 DOI 模板
    http.calls.clear()
    client.citing_papers(doi="10.1/x", doi_template="CITING:(DOI:{doi})")
    assert http.calls[0][1]["q"] == "CITING:(DOI:10.1/x)"
    # 两个都没有：不发请求
    http.calls.clear()
    assert client.citing_papers() == []
    assert http.calls == []


def test_clarivate_is_not_queried_unless_enabled(tmp_path, monkeypatch):
    """默认关闭：即使给了密钥，也不该在施引枚举里被调用。"""
    from citation_agent.ingestion.budget import Budget
    from citation_agent.ingestion.snapshots import SnapshotClient
    from citation_agent.utils.http import HttpClient

    client = SnapshotClient(HttpClient(), Budget(), tmp_path)
    monkeypatch.setattr(client, "pages", lambda *a, **k: iter(()))
    clarivate = ClarivateClient(_FakeHttp({"hits": []}), Budget(), api_key="k")
    called: list[str] = []
    monkeypatch.setattr(clarivate, "citing_papers", lambda **kw: called.append("x") or [])
    collect_incoming(client, [_target()], {"_sources": {"clarivate": False}}, _profile(), {}, _ignore,
                     clarivate=clarivate)
    assert called == []
