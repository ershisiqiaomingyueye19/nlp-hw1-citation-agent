"""重放快照的键：脱敏规则变了，历史快照仍然要能读到。"""

from __future__ import annotations

import hashlib
import json

from citation_agent.ingestion.budget import Budget
from citation_agent.ingestion.snapshots import SnapshotClient
from citation_agent.utils.http import HttpClient, redact_keys_only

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
