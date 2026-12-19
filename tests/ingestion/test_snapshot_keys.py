"""重放快照的键：脱敏规则变了，历史快照仍然要能读到。"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from citation_agent.ingestion.budget import Budget
from citation_agent.ingestion.clients import OpenAlexClient, oa_params
from citation_agent.ingestion.snapshots import SnapshotClient
from citation_agent.utils.http import HttpClient, HttpError, redact_keys_only

URL = "https://api.openalex.org/authors/https://orcid.org/0000-0001-8687-4806"
PARAMS = {"mailto": "me@sjtu.edu.cn", "api_key": "secret"}


def _client(tmp_path, replay=True):
    budget = Budget(limits={"max_searches": 10, "max_wall_seconds": 600})
    return SnapshotClient(HttpClient(min_interval=0, max_retries=0), budget, tmp_path, replay=replay)


def _write_legacy_snapshot(cache_dir, payload):
    import requests

    raw = requests.Request("GET", URL, params=PARAMS).prepare().url
    name = hashlib.sha256((redact_keys_only(raw) + json.dumps(None, sort_keys=True)).encode()).hexdigest()
    (cache_dir / f"{name}.json").write_text(
        json.dumps({"url": redact_keys_only(raw), "request_body": None, "attempts": [], "data": payload}),
        encoding="utf-8",
    )
    return name


def test_replay_reads_snapshot_keyed_before_email_masking(tmp_path):
    name = _write_legacy_snapshot(tmp_path, {"display_name": "Chen Lu"})
    stored = json.loads((tmp_path / f"{name}.json").read_text(encoding="utf-8"))["url"]
    # 旧规则只遮 api_key，邮箱以 URL 编码原样留在键与记录里
    assert "mailto=me%40sjtu.edu.cn" in stored
    data = _client(tmp_path).get(URL, PARAMS)
    assert data == {"display_name": "Chen Lu"}


def test_snapshot_index_never_exposes_email(tmp_path):
    _write_legacy_snapshot(tmp_path, {"ok": 1})
    client = _client(tmp_path)
    client.get(URL, PARAMS)
    shown = json.dumps(client.manifest, ensure_ascii=False)
    assert "me@sjtu.edu.cn" not in shown and "secret" not in shown


@pytest.mark.parametrize("variable", ["OPENALEX_MAILTO", "OPENALEX_API_KEY", "both"])
def test_replay_ignores_changed_openalex_credentials(tmp_path, monkeypatch, variable):
    for name in ("OPENALEX_MAILTO", "OPENALEX_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    online = _client(tmp_path, replay=False)
    monkeypatch.setattr(
        online.http.session, "request", lambda *a, **kw: SimpleNamespace(status_code=200, json=lambda: {"ok": 1})
    )
    assert online.get(URL, {"select": "id"}) == {"ok": 1}
    for name, value in (("OPENALEX_MAILTO", "new@example.invalid"), ("OPENALEX_API_KEY", "test-key")):
        if variable in (name, "both"):
            monkeypatch.setenv(name, value)
    replay = _client(tmp_path)
    assert replay.get(URL, oa_params({"select": "id"})) == {"ok": 1}
    assert replay.get(URL, {"select": "id"}) == {"ok": 1}
    assert replay.manifest == online.manifest
    assert replay.network_calls == 0
    with pytest.raises(FileNotFoundError):
        replay.get(URL, {"select": "id", "page": 2})


def test_incoming_openalex_credentials_only_on_wire(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENALEX_MAILTO", "new@example.invalid")
    monkeypatch.setenv("OPENALEX_API_KEY", "test-key")
    client = _client(tmp_path, replay=False)

    def request(method, url, **kwargs):
        params = kwargs["params"]
        assert params["mailto"] == "new@example.invalid" and params["api_key"] == "test-key"
        return SimpleNamespace(status_code=200, json=lambda: {"results": [1], "meta": {"count": 1}})

    monkeypatch.setattr(client.http.session, "request", request)
    url = "https://api.openalex.org/works"
    assert list(client.pages("OA", url, {"filter": "cites:W1"}, {}, "test")) == [1]
    saved = next(tmp_path.glob("*.json")).read_text(encoding="utf8")
    assert "mailto" not in saved and "api_key" not in saved
    for key in ("OPENALEX_MAILTO", "OPENALEX_API_KEY"):
        monkeypatch.delenv(key)
    assert list(_client(tmp_path).pages("OA", url, {"filter": "cites:W1"}, {}, "test")) == [1]


def test_legacy_index_resolves_changed_credentials_and_still_checks_hash(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    name = _write_legacy_snapshot(cache, {"ok": 1}) + ".json"
    path = cache / name
    entry = {"file": name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
             "url": URL + "?mailto=***&api_key=***", "request_body": None}
    (tmp_path / "source_snapshot.json").write_text(json.dumps([entry]), encoding="utf8")
    replay = _client(cache)
    assert replay.get(URL, {"mailto": "different@example.invalid"}) == {"ok": 1}
    assert "mailto" not in json.dumps(replay.manifest)
    path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="快照清单"):
        _client(cache).get(URL)


def test_shared_cache_is_archived_and_never_fills_a_replay_hole(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    online = _client(shared, replay=False)
    monkeypatch.setattr(
        online.http.session, "request", lambda *a, **kw: SimpleNamespace(status_code=200, json=lambda: {"ok": 1})
    )
    online.get(URL)
    cache = tmp_path / "run" / "cache"
    http = HttpClient(cache_mode="cache-only")
    monkeypatch.setattr(http.session, "request", lambda *a, **kw: pytest.fail("unexpected network"))
    client = SnapshotClient(http, Budget(), cache, shared=shared)
    assert client.get(URL) == {"ok": 1}
    assert client.get(URL + "/missing") is None
    assert (client.reused, client.misses, client.network_calls) == (1, 1, 0)
    index = cache.parent / "source_snapshot.json"
    index.write_text(json.dumps(list(client.manifest.values())), encoding="utf8")
    # 即使后来共享库补齐缺页，原轮次的“未命中”也不得被改写。
    online.get(URL + "/missing")
    replay = SnapshotClient(HttpClient(cache_mode="off"), Budget(), cache, replay=True, shared=shared)
    assert replay.get(URL) == {"ok": 1}
    assert replay.get(URL + "/missing") is None
    assert replay.manifest == client.manifest
    with pytest.raises(FileNotFoundError):
        SnapshotClient(http, Budget(), tmp_path / "empty", replay=True, shared=shared).get(URL)


def test_identity_opt_in_never_extends_to_collection_or_replay(tmp_path, monkeypatch):
    http = HttpClient(cache_mode="cache-only", min_interval=0, max_retries=0)
    sent = []

    def request(method, url, **kwargs):
        sent.append(url)
        return SimpleNamespace(status_code=200, json=lambda: {"id": "A1"})

    monkeypatch.setattr(http.session, "request", request)
    budget = Budget({"max_identity_calls": 1, "max_searches": 0})
    client = SnapshotClient(http, budget, tmp_path / "run")
    author = "https://api.openalex.org/authors/A1"
    assert client.get(author) is None
    with pytest.raises(HttpError, match="cache-only"):
        http.get_json(author)
    http.allow_live_hosts = client.allow_live_hosts = {"api.openalex.org"}
    assert client.get("https://api.openalex.org/works") is None
    assert client.get("https://api.openalex.org/authors", {"search": "Chen"}) is None
    assert client.get(author) == client.get(author) == {"id": "A1"}
    assert client.get(author + "2") is None
    assert client.identity_live_calls == budget.used["max_identity_calls"] == 1
    replay = SnapshotClient(http, Budget(), tmp_path / "empty", replay=True, shared=tmp_path / "run")
    replay.allow_live_hosts = http.allow_live_hosts
    with pytest.raises(FileNotFoundError):
        replay.get(author)
    assert sent == [author]


def test_openalex_circuit_breaker_sees_http_client_status(monkeypatch):
    http = HttpClient(min_interval=0, max_retries=0)
    calls = []

    def limited(*args, **kwargs):
        calls.append(429)
        return SimpleNamespace(status_code=429, headers={"Retry-After": "0"})

    monkeypatch.setattr(http.session, "request", limited)
    client = OpenAlexClient(http, Budget())
    for i in range(6):
        with pytest.raises(LookupError, match="429"):
            client.lookup_author_by_id(f"A{i}")
    with pytest.raises(LookupError, match="已停用"):
        client.lookup_author_by_id("A7")
    assert client.exhausted and len(calls) == 6
