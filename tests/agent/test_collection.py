"""A 的自动验收。合成 HTTP 响应只用于验证流程，测试不走公网。"""

import json
from types import SimpleNamespace

import pytest
import yaml

from citation_agent.agent.orchestrator import CitationAgent
from citation_agent.config import load_config
from citation_agent.ingestion.budget import Budget
from citation_agent.ingestion.clients import OpenAlexClient, SemanticScholarClient
from citation_agent.ingestion.disambiguation import check_pending, disambiguate
from citation_agent.ingestion.discovery import _orcid_pool, discover, enrich
from citation_agent.ingestion.incoming import collect_incoming, compare_recall
from citation_agent.ingestion.representative import fill_features, select_across_sources
from citation_agent.ingestion.snapshots import SnapshotClient
from citation_agent.ingestion.versions import as_source, mark_read_version, merge_papers
from citation_agent.paths import PROJECT_ROOT
from citation_agent.schemas import CitationSource, PaperRecord, ScholarProfile
from citation_agent.tools.check_collection import compare
from citation_agent.utils.http import HttpClient

ROOT = PROJECT_ROOT


def _profile():
    return ScholarProfile(
        name="Lu Chen",
        homepage="https://campus.edu/chen",
        affiliation="SJTU",
        orcid="0000",
        year_from=2015,
        year_to=2026,
        collaborators=["Kai Yu"],
        whitelist_titles=["Target"],
    )


def _work(pid="W1", title="Target", year=2020, doi="10.1/target"):
    return {
        "id": "https://openalex.org/" + pid,
        "doi": "https://doi.org/" + doi,
        "title": title,
        "publication_year": year,
        "cited_by_count": 55,
        "authorships": [
            {
                "author": {"id": "A1", "display_name": "Chen Lü"},
                "raw_author_name": "Lu Chen",
                "institutions": [{"display_name": "SJTU"}],
            },
            {"author": {"id": "A2", "display_name": "Kai Yu"}},
        ],
    }


def _s2(pid="T1", title="Target", year=2020, doi="10.1/target"):
    return {
        "paperId": pid,
        "year": year,
        "title": title,
        "citationCount": 50,
        "authors": [{"name": "Lu Chen", "authorId": "111"}, {"name": "Kai Yu", "authorId": "222"}],
        "externalIds": {"DOI": doi},
    }


def _page(*rows):
    return {"results": list(rows), "meta": {"count": len(rows)}}


def _ignore(**kwargs):
    return None


def test_raw_signature_and_per_author_affiliation():
    item = _work(title="New Paper")
    p = OpenAlexClient._to_paper(item)
    assert p.authors[0] == "Lu Chen"
    p.focus_match = 1.0
    assert disambiguate(_profile(), [p], collaborators=["Kai Yu"])[0].state == "confirmed"
    item["authorships"][1]["institutions"] = item["authorships"][0].pop("institutions")
    p = OpenAlexClient._to_paper(item)
    p.focus_match = 1.0
    assert disambiguate(_profile(), [p], collaborators=["Kai Yu"])[0].state == "pending"


def test_off_topic_title_without_evidence_stays_pending():
    """同名混淆挡板：题名不沾研究主题、又没有 ORCID/清单证据时不得确认。"""
    from citation_agent.ingestion.disambiguation import score_candidate

    paper = PaperRecord("x", "A branch-and-cut algorithm for vehicle routing", 2022, authors=["Lu Chen"])
    paper.focus_match = 0.0
    decision = score_candidate(_profile(), paper, [], collaborators=[])
    assert decision.state == "pending"


def test_orcid_work_id_is_preserved_without_inventing_author_order():
    xml = """<works><work-summary put-code="732">
        <title><title>Article</title></title>
        <publication-date><year>2023</year></publication-date>
        <external-id><external-id-type>doi</external-id-type>
        <external-id-value>10.1/x</external-id-value></external-id>
    </work-summary></works>"""
    paper, = _orcid_pool(SimpleNamespace(get=lambda *a, **k: xml), _profile())
    assert paper.source_ids == {"ORCID": ["732"]} and paper.authors == []
    published = PaperRecord("1", "Article", 2023, doi="10.1/x", authors=["First", "Lu Chen"])
    merged, = merge_papers([paper, published])
    assert merged.authors == published.authors and merged.source_ids["ORCID"] == ["732"]
    decision, = disambiguate(_profile(), [merged], collaborators=[])
    assert decision.state == "confirmed" and decision.score > 1
    assert not decision.orcid_confirmed and not merged.is_whitelist
    assert any("ORCID 档案" in reason for reason in decision.reasons)
    assert not any("无 ORCID" in reason for reason in decision.reasons)


@pytest.mark.parametrize("authors", [[], ["Other"], ["Lu Chen", "Lu Chen"]])
def test_orcid_work_does_not_replace_unique_signature(authors):
    paper = PaperRecord("x", "Article", 2024, authors=authors, source_ids={"ORCID": ["123"]})
    assert disambiguate(_profile(), [paper])[0].state != "confirmed"


def test_orcid_fallback_does_not_whitelist_same_title_with_other_doi():
    xml = """<works><work-summary put-code="732">
        <title><title>Article</title></title>
        <publication-date><year>2023</year></publication-date>
        <external-id><external-id-type>doi</external-id-type>
        <external-id-value>10.1/x</external-id-value></external-id>
    </work-summary></works>"""
    client = SimpleNamespace(get=lambda url, **k: xml if "pub.orcid.org" in url else "", traces=[])
    profile = _profile()
    profile.whitelist_titles = []
    policy = {"openalex": False, "semantic_scholar": False, "crossref": False}
    rows, titles = discover(client, profile, {}, _ignore, policy)
    assert not titles
    other = PaperRecord("other", "Article", 2023, doi="10.1/y", authors=["Lu Chen"])
    assert len(merge_papers([*rows, other])) == 2
    assert disambiguate(profile, [other])[0].state == "pending"


@pytest.mark.parametrize("second_titles,expected", [
    (["Third", "Fourth"], ["a", "b"]),
    (["Third", "New title from a"], ["a"]),
])
def test_fallback_verifies_s2_profiles_against_original_dois_only(second_titles, expected):
    profile = _profile()
    profile.whitelist_titles = []
    titles = ["First", "Second", "Third", "Fourth"]
    ids = []

    def request(url, *args, **kwargs):
        assert "openalex" not in url
        if url == profile.homepage:
            return ""
        if "crossref.org" in url:
            return {"message": {"items": [
                {"title": [title], "DOI": f"10.1/{i}", "issued": {"date-parts": [[2021]]}}
                for i, title in enumerate(titles)
            ]}}
        if "/paper/DOI:" in url:
            return {"authors": [{"name": "Lu Chen", "authorId": "a" if url.endswith("/0") else "b"}]}
        found = titles[:2] if "/author/a/" in url else second_titles
        return {"data": [{"title": title} for title in found]}

    def pages(src, url, *args):
        ids.append(url.split("/")[-2])
        yield _s2(title="New title from a")

    client = SimpleNamespace(get=request, pages=pages, traces=[], stopped="", enrichment_plan="orcid_work")
    policy = {"openalex": False, "orcid": False}
    discover(client, profile, {}, _ignore, policy)
    assert ids == expected


@pytest.mark.parametrize("legacy", [False, True])
def test_orcid_enrichment_plan_preserves_original_doi_queries(tmp_path, monkeypatch, legacy):
    from citation_agent.ingestion import pipeline

    config = load_config(ROOT / "configs" / "chenlu.yaml")
    config.set("collection.crossref_checks", 0)
    profile = _profile()
    if legacy:
        (tmp_path / "scope.json").write_text("{}", encoding="utf-8")
    client = SnapshotClient(None, Budget(), tmp_path / "cache", replay=True)
    papers = [
        PaperRecord("x", "Article", 2023, doi="10.1/x", authors=["Lu Chen"], source_ids={"ORCID": ["732"]}),
        PaperRecord("y", "Dialogue", 2023, doi="10.1/y", authors=["Lu Chen"], source_ids={"ORCID": ["733"]}),
    ]
    queries = []
    monkeypatch.setattr(pipeline, "discover", lambda *a, **kw: (papers, set()))

    def capture(client, candidates, options, policy):
        queries.extend(p.doi for p in candidates)
        return []

    monkeypatch.setattr(pipeline, "enrich", capture)
    decisions, _, _ = pipeline.prepare(client, profile, config, _ignore)
    assert queries == (["10.1/y"] if legacy else ["10.1/x", "10.1/y"])
    assert all(d.state == "confirmed" for d in decisions)


def test_orcid_work_yields_to_conflicting_crossref_signature():
    p = PaperRecord("x", "Article", 2023, doi="10.1/x", authors=["Lu Chen"], source_ids={"ORCID": ["732"]})
    decisions = disambiguate(_profile(), [p])
    assert decisions[0].state == "confirmed"
    item = {"DOI": p.doi, "author": [{"given": "Lu", "family": "Chen", "ORCID": "https://orcid.org/9999"}]}
    client = SimpleNamespace(stopped="", get=lambda *a: {"message": {"items": [item]}})
    check_pending(client, _profile(), decisions, 1, _ignore)
    assert decisions[0].state == "excluded"


def test_affiliation_alias_must_belong_to_the_target_author():
    def state(name):
        paper = PaperRecord(
            "p", "Dialogue", 2022, authors=["Lu Chen", "Kai Yu"],
            author_details=[{"name": name, "institutions": ["Shanghai Jiao Tong University"]}],
        )
        return disambiguate(
            _profile(), [paper], topic_gate=False, affiliation_aliases=("Shanghai Jiao Tong University",)
        )[0].state

    assert state("Lu Chen") == "confirmed"
    assert state("Kai Yu") == "pending"


def test_enrichment_skips_sources_with_counts_even_if_zero():
    paper = PaperRecord("1", "Known", 2020, doi="10.1/x", citation_counts={"OA": 0, "S2": 1})
    client = SimpleNamespace(stopped=False, get=lambda *a, **k: pytest.fail("重复补查"))
    assert enrich(client, [paper], {}) == []


@pytest.mark.parametrize("disabled,enabled", [("openalex", "S2"), ("semantic_scholar", "OA")])
def test_disabled_source_does_not_consume_single_lookup_slot(disabled, enabled):
    papers = [
        PaperRecord("1", "Known", 2020, doi="10.1/x", citation_counts={enabled: 0}),
        PaperRecord("2", "New", 2022, doi="10.1/y", citation_counts={"WOS": 5}),
    ]
    urls = []
    client = SimpleNamespace(stopped=False, get=lambda url, *a, **kw: urls.append(url))
    enrich(client, papers, {"single_lookups": 1}, {disabled: False})
    assert len(urls) == 2 and urls[-1].endswith("10.1/y")
    assert all(("openalex" in url) == (enabled == "OA") for url in urls)


def test_name_and_year_are_required_even_for_whitelisted_titles():
    papers = [
        PaperRecord("a", "Target", 2014, authors=["Lu Chen"]),
        PaperRecord("b", "Target", 2015, authors=["Someone Else"]),
        PaperRecord("c", "Target", 0, authors=["Lu Chen"]),
    ]
    states = [d.state for d in disambiguate(_profile(), papers)]
    assert states == ["excluded", "pending", "pending"]


def test_doi_specific_conflict_and_unknown_remain_separate():
    papers = [PaperRecord(id_, id_, 2020, doi="10.1/" + id_, authors=["Lu Chen"]) for id_ in ("a", "b", "c")]
    decisions = disambiguate(_profile(), papers)
    items = [
        {
            "DOI": "10.1/" + key,
            "author": [{"given": "Lu", "family": "Chen", "ORCID": "https://orcid.org/" + oid}],
        }
        for key, oid in [("a", "9999"), ("b", "0000")]
    ]
    client = SimpleNamespace(stopped="", get=lambda *args: {"message": {"items": items}})
    check_pending(client, _profile(), decisions, 3, _ignore)
    assert [d.state for d in decisions] == ["excluded", "confirmed", "pending"]


def test_doi_conflict_cannot_be_bridged_by_weak_title():
    rows = [
        PaperRecord(str(i), "Same", 2022, doi=doi, authors=["First"])
        for i, doi in enumerate(["10.1/a", "", "10.1/b"])
    ]
    assert {p.doi for p in merge_papers(rows)} == {"10.1/a", "10.1/b"}


def test_submitted_version_and_companion_record_keep_all_ids():
    paper = _work()
    paper["locations"] = [
        {"landing_page_url": "https://doi.org/10.1/target", "version": "publishedVersion"},
        {"landing_page_url": "https://doi.org/10.1/pre", "version": "submittedVersion"},
    ]
    preprint = {
        **_work("W2", "Early title", 2019, "10.1/pre"),
        "type": "preprint",
        "locations": [{"landing_page_url": "https://doi.org/10.1/pre"}],
    }
    (item,) = merge_papers([OpenAlexClient._to_paper(row) for row in (preprint, paper)])
    assert item.doi == "10.1/target"
    assert set(item.source_ids["OA"]) == {"W1", "W2"}
    assert {v["doi"] for v in item.locations} == {"10.1/pre", "10.1/target"}


def test_preprints_with_conflicting_teams_stay_separate():
    def article(pid, authors):
        return PaperRecord(
            pid, "Title", 2023, authors=authors, doi="10.1/" + pid, locations=[{"work_type": "preprint"}]
        )

    a = article("a", ["Lee", "Kim"])
    b = article("b", ["Lee", "Li"])
    c = article("c", ["Lee", "Kim"])
    assert len(merge_papers([a, b, c])) == 2


@pytest.mark.parametrize("first", ["A. Lee", "Lee Amy"])
def test_long_team_preprint_name_variants_need_supporting_authors(first):
    peers = ["Beth", "Chris", "Dan", "Ellie"]
    pre = PaperRecord("p", "Same title", 2022, doi="10.48550/arxiv.2201.12345", authors=[first, *peers])
    paper = PaperRecord("c", "Same title", 2023, doi="10.1/final", authors=["Amy Lee", *peers])
    merged, = merge_papers([pre, paper])
    assert merged.doi == "10.1/final"
    pre.authors = [first, "Other", "Team", "Group", "Ellie"]
    assert len(merge_papers([pre, paper])) == 2
    pre.authors, pre.doi = paper.authors, "10.1/different"
    assert len(merge_papers([pre, paper])) == 2


def test_merged_versions_keep_links_and_wait_for_successful_read():
    raw = _work()
    raw["locations"] = [{"pdf_url": "https://author.edu/final.pdf", "version": "publishedVersion"}]
    oa = OpenAlexClient._to_paper(raw)
    preprint = _s2(year=2019, doi="10.48550/arXiv.2001.00000")
    preprint["externalIds"]["ArXiv"] = "2001.00000v3"
    s2 = SemanticScholarClient._to_paper(preprint)
    (item,) = merge_papers([oa, s2])
    assert item.doi == "10.1/target" and item.citation_counts == {"OA": 55, "S2": 50}
    source = as_source(item, {"OA", "S2"})
    assert not source.read_version and source.arxiv_url.endswith("2001.00000")
    assert "/" not in source.source_id and ":" not in source.source_id
    mark_read_version(source, "https://arxiv.org/pdf/2001.00000.pdf")
    assert source.read_version == "preprint"
    mark_read_version(source, "https://author.edu/final.pdf")
    assert source.read_version == "published"
    mark_read_version(source, "https://author.edu/unknown.pdf")
    assert source.read_version == "unknown"


def test_dual_rankings_use_all_weights_and_drop_unstable_leaders():
    cfg = load_config(ROOT / "configs" / "chenlu.yaml")
    docs = [
        PaperRecord(
            key,
            "Language survey",
            2022,
            dedup_key=key,
            venue="ACL",
            citation_count=oa,
            citation_counts={"OA": oa, "S2": s2},
        )
        for key, oa, s2 in [("a", 500, 1), ("b", 1, 500)]
    ]
    for p in docs:
        fill_features(p, cfg.get("collection"))
        assert p.venue_tier == p.focus_match == 1 and p.is_review
    reps, audit = select_across_sources(docs, cfg)
    assert all(not r.selected for r in reps)
    assert len(audit["weights"]) == 13 and set(audit["rankings"]) == {"OA", "S2"}
    assert audit["weights"]["citations+"]["citations"] == pytest.approx(1.2)
    assert audit["citations_mode"] == "log"
    assert audit["definition_sensitivity"]["alternate_mode"] == "log_per_year"


def test_pagination_including_filtered_rows_and_repeated_next(tmp_path, monkeypatch):
    c = SnapshotClient(HttpClient(), Budget(), tmp_path)
    pages = iter(
        [
            {"meta": {"count": 3}, "results": [1, 2]},
            {"meta": {"count": 3}, "results": [3]},
            {"data": [{"citingPaper": None}], "next": 1},
            {"data": [4], "next": 1},
        ]
    )
    calls = []

    def fake_get(url, params):
        calls.append(params)
        return next(pages)

    monkeypatch.setattr(c, "get", fake_get)
    assert list(c.pages("OA", "u", {}, {"page_size": 2}, "p")) == [1, 2, 3]
    assert [row["page"] for row in calls] == [1, 2]
    assert list(c.pages("S2", "u", {}, {}, "p"))[-1] == 4
    assert c.traces[0]["stop"] == "end" and c.traces[1]["stop"] == "repeated_cursor"


def test_preserve_cross_target_edges_and_source_provenance(tmp_path, monkeypatch):
    targets = [
        PaperRecord(i, i, 2021, doi="10.1/" + i, source_ids={"OA": [i], "S2": [i]}, dedup_key=i)
        for i in ("a", "b")
    ]

    def pages(src, url, params, options, label):
        if src == "OA" and label == "a":
            yield _work("W2", "Citing", 2022, "10.1/shared")
            yield _work("W3", "Too early", 2019, "10.1/early")
        if src == "S2":
            yield {"citingPaper": _s2("S2", "Citing", 2022, "10.1/SHARED")}
            yield {"citingPaper": _s2("S3", "Too late", 2027, "10.1/late")}
            yield {"citingPaper": None}

    coverage = {}
    c = SnapshotClient(HttpClient(), Budget(), tmp_path)
    monkeypatch.setattr(c, "pages", pages)
    pairs = collect_incoming(c, targets, {}, _profile(), coverage, _ignore)
    left, right = [sources[0] for _, sources in pairs]
    assert left.source_id == right.source_id
    assert left.observed_in == ["OA", "S2"] and right.observed_in == ["S2"]
    assert coverage == {"candidate_total": 3, "after_dedup": 2, "unique_sources": 1}
    baseline = [
        {"citing": f"doi:10.1/{key}", "creation": str(y)}
        for key, y in [("shared", 2022), ("shared", 2022), ("missing", 2022), ("out", 2019)]
    ]
    monkeypatch.setattr(c, "get", lambda url: baseline)
    results = compare_recall(c, pairs, {}, _profile())
    assert results[0]["recall"] == 0.5 and results[0]["missing"] == ["10.1/missing"]
    monkeypatch.setattr(c, "get", lambda url: [])
    assert compare_recall(c, pairs, {}, _profile())[0]["recall"] is None


def test_budget_stops_next_page_and_credential_free_cache(tmp_path, monkeypatch):
    c = SnapshotClient(HttpClient(max_retries=0, min_interval=0), Budget({"max_searches": 1}), tmp_path)
    url = "https://api.openalex.org/works"
    monkeypatch.setenv("OPENALEX_API_KEY", "private-demo-key")

    def request(method, address, **kwargs):
        assert kwargs["params"]["api_key"] == "private-demo-key"
        return SimpleNamespace(status_code=200, json=lambda: {"meta": {"count": 2}, "results": [1]})

    monkeypatch.setattr(c.http.session, "request", request)
    assert list(c.pages("OA", url, {}, {"page_size": 1}, "x")) == [1]
    assert c.stopped and c.network_calls == 1 and c.traces[0]["stop"] == "budget"
    assert "private-demo-key" not in next(tmp_path.glob("*.json")).read_text(encoding="utf-8")


def test_zero_budget_returns_auditable_stop_without_network(tmp_path, monkeypatch):
    agent = CitationAgent(ROOT / "configs" / "chenlu.yaml", output_dir=tmp_path)
    monkeypatch.setattr(agent.llm, "api_key", "")
    agent.budget.limits["max_searches"] = 0
    monkeypatch.setattr(agent.http.session, "request", lambda *a, **k: pytest.fail("网络请求超出预算"))
    summary = agent.run(collect_only=True)
    assert summary["budget_stop"] and summary["network_calls"] == 0 and summary["pairs"] == 0
    assert "预算耗尽" in (tmp_path / "decisions.jsonl").read_text(encoding="utf-8")
    with pytest.raises(RuntimeError, match="未配置 LLM"):
        agent.run()
    agent.config.set("scholar.homepage", "https://example.org")
    with pytest.raises(RuntimeError, match="scholar.homepage"):
        agent.run(collect_only=True)


def test_recall_unions_verified_version_dois_and_deduplicates_shared_citers():
    target = PaperRecord(
        "p", "Long title", 2022, doi="10.48550/arxiv.2201.01234", dedup_key="t",
        locations=[{"version": "publishedVersion", "doi": "10.1/main"}] * 2,
    )
    shared = {"creation": "2023", "citing": "doi:10.1/shared"}
    extra = {"creation": "2024", "citing": "doi:10.1/extra"}
    client = SimpleNamespace(
        stopped=False, get=lambda url: [shared, extra] if url.endswith("/main") else [shared]
    )
    source = as_source(PaperRecord("p2", "Citing", 2023, doi="10.1/shared", dedup_key="s"), {"OA"})
    result, = compare_recall(client, [(target, [source])], {}, _profile())
    assert result["recall"] == 0.5
    assert result["missing"] == ["10.1/extra"]
    assert [v["count"] for v in result["versions"]] == [1, 2]


def test_cache_only_never_sends_missing_or_retryable_requests(tmp_path, monkeypatch):
    http = HttpClient(max_retries=0, min_interval=0)
    monkeypatch.setattr(
        http.session, "request", lambda *a, **k: SimpleNamespace(status_code=429, headers={})
    )
    url = "https://api.openalex.org/works"
    SnapshotClient(http, Budget(), tmp_path).get(url)
    offline = HttpClient(cache_mode="cache-only")
    monkeypatch.setattr(offline.session, "request", lambda *a, **k: pytest.fail("仅缓存模式触发联网"))
    client = SnapshotClient(offline, Budget(), tmp_path)
    assert client.get(url) is None
    assert client.get(url + "/missing") is None
    assert client.network_calls == 0 and offline.cache_misses == 1
    assert {r["error"] for r in client.manifest.values()} == {"HTTP 429", "cache-only miss"}


def test_retry_resumes_without_losing_attempt_history(tmp_path, monkeypatch):
    http = HttpClient(max_retries=0, min_interval=0)
    outcomes = iter([429, 200])
    monkeypatch.setattr(
        http.session,
        "request",
        lambda *a, **k: SimpleNamespace(status_code=next(outcomes), headers={}, json=lambda: {"ok": 1}),
    )
    url = "https://api.openalex.org/works"
    assert SnapshotClient(http, Budget(), tmp_path).get(url) is None
    second = SnapshotClient(http, Budget(), tmp_path)
    assert second.get(url) == {"ok": 1}
    assert second.network_calls == 1 and second.budget.used["max_searches"] == 2
    assert next(iter(second.manifest.values()))["attempts"] == [429, 200]
    replay = SnapshotClient(http, Budget(), tmp_path, replay=True)
    assert replay.get(url) == {"ok": 1} and replay.network_calls == 0
    with pytest.raises(FileNotFoundError):
        replay.get(url + "/missing")


@pytest.mark.parametrize("disabled", [None, "semantic_scholar", "openalex"])
def test_integrated_metadata_and_replay(tmp_path, monkeypatch, disabled):
    cfg = {
        "scholar": {**_profile().to_dict(), "budget": {"max_searches": 20}},
        "collection": {"anchor_doi": "10.1/target"},
        "http": {"min_interval": 0},
        "selection": {"scenarios": 13, "cutoff": "band"},
        "fulltext": {"download_dir": str(tmp_path / "pdfs")},
        # 快照库必须指到临时目录：默认的 data/snapshots 是跨轮共享库，
        # 测试往里写会把假 DOI 混进真实数据，也会让本测试第二轮直接"复用"而不落本轮快照。
        "snapshots_dir": str(tmp_path / "snapshots"),
    }
    file = tmp_path / "test.yaml"
    file.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    def request(method, url, **kwargs):
        params = kwargs.get("params") or {}
        if disabled == "openalex":
            assert "api.openalex.org" not in url
        elif disabled == "semantic_scholar":
            assert "api.semanticscholar.org" not in url
        if url.endswith("/paper/search/match"):
            return SimpleNamespace(status_code=200, json=lambda: {"data": [_s2()]})
        if url.endswith("/chen"):
            return SimpleNamespace(status_code=200, content=b"<html></html>")
        if "pub.orcid.org" in url:
            return SimpleNamespace(status_code=200, content=b"<works/>")
        if "crossref.org" in url:
            return SimpleNamespace(status_code=200, json=lambda: {"message": {"items": []}})
        if "/authors/https://orcid.org/" in url:
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "id": "https://openalex.org/A1",
                    "orcid": "https://orcid.org/0000",
                    "display_name": "Lu Chen",
                },
            )
        if url.endswith("/authors"):
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "results": [
                        {
                            "id": "https://openalex.org/A1",
                            "display_name": "Lu Chen",
                            "orcid": "https://orcid.org/0000",
                            "last_known_institutions": [{"display_name": "SJTU"}],
                        }
                    ]
                },
            )
        if url.endswith("/paper/batch"):
            return SimpleNamespace(status_code=200, json=lambda: [_s2()])
        if "/works/https://doi.org/" in url:
            data = _work()
        elif "/paper/DOI:" in url:
            data = _s2()
        elif url.endswith("/papers"):
            data = {"data": [_s2()]}
        elif url.endswith("/works"):
            if "cites:" in str(params.get("filter", "")):
                data = _page(_work("W2", "Citing", 2021, "10.1/citing"))
            else:
                data = _page(_work())
        elif url.endswith("/citations"):
            data = {"data": [{"citingPaper": _s2("S2", "Citing", 2021, "10.1/citing")}]}
        elif "opencitations.net" in url:
            data = [{"creation": "2021", "citing": "doi:10.1/citing"}]
        else:
            pytest.fail(f"unexpected request {url}")
        return SimpleNamespace(status_code=200, json=lambda: data)

    first = tmp_path / "online"
    overrides = {disabled: False} if disabled else None
    agent = CitationAgent(file, output_dir=first, sources=overrides)
    monkeypatch.setattr(agent.http.session, "request", request)
    summary = agent.run(collect_only=True)
    assert summary["pairs"] == summary["unique_sources"] == 1
    assert summary["raw"] == (1 if disabled else 2)
    assert summary["relative_recall"] == 1
    assert summary["enrichment_plan"] == "orcid_work"
    progress = json.loads((first / "progress.json").read_bytes())
    assert progress["status"] == "done"
    assert progress["counters"]["累计候选施引"] == summary["raw"]
    assert progress["counters"]["累计独立来源"] == summary["unique_sources"]
    assert summary["budget"]["limits"]["max_searches"] == 20
    (target,) = json.loads((first / "citing_papers.json").read_bytes())
    assert PaperRecord.from_dict(target["target"]).doi == "10.1/target"
    source = CitationSource.from_dict(target["sources"][0])
    expected = {None: ["OA", "S2"], "openalex": ["S2"], "semantic_scholar": ["OA"]}[disabled]
    assert source.observed_in == expected and source.dedup_key == "doi:10.1/citing"
    ranking = json.loads((first / "ranking.json").read_bytes())
    assert ranking["scored"] == {src: 1 for src in expected}
    assert ranking["sources_scored"] == {"doi:10.1/target": len(expected)}
    second = tmp_path / "replay"
    replay = CitationAgent(file, output_dir=second, sources=overrides).run(collect_only=True, replay=first)
    assert replay["network_calls"] == 0 and replay["budget"]["used"] == summary["budget"]["used"]
    assert compare(second, file)["checks"]["full"]["different_files"] == []
    check = compare(first, file)
    assert check["checks"]["full"]["different_files"] == []
    assert check["version_review"] == []
    assert "review-" in check["selection_controls"]["all_weights"]["scenarios"]
    for name in ("disambiguation.json", "ranking.json", "handoff.csv", "citing_papers.json", "recall.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
    next((first / "cache").glob("*.json")).write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="快照清单"):
        CitationAgent(file, output_dir=tmp_path / "invalid", sources=overrides).run(collect_only=True, replay=first)


