"""fresh 口径：不复用任何已有快照，"这次真抓了"要能被证明。

背景：默认 network 会优先复用本轮或共享库里的旧快照（live_1218 那轮
snapshot_live_fetches=0、snapshot_reused=87），报告却只写"联网优先"，
读的人容易当成"每个请求都当场发出"。fresh 是给这种场合的显式口径。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.ingestion.snapshots import SnapshotClient  # noqa: E402
from citation_agent.utils.cache import CACHE_MODES, MODE_LABEL, normalize_mode  # noqa: E402


class _Budget:
    limits = {"max_searches": 100, "max_wall_seconds": 60}

    def check_wall_clock(self):
        return None

    def remaining(self, name):
        return 10

    def spend(self, name, amount=1):
        return None

    def elapsed_seconds(self):
        return 0.0


class _Http:
    timeout = 5
    max_retries = 0
    backoff_base = 1.0

    def __init__(self, mode):
        self.mode = mode
        self.live = 0
        self.session = self  # request() 直接用

    def _throttle(self, url):
        return None

    def request(self, method, url, params=None, json=None, headers=None, timeout=None):
        self.live += 1

        class _Resp:
            status_code = 200
            headers = {}
            content = b'{"ok": true}'

            def json(self):
                return {"ok": True}

        return _Resp()


def test_fresh_is_a_known_mode():
    assert "fresh" in CACHE_MODES
    assert normalize_mode("refresh") == "fresh"
    assert MODE_LABEL["fresh"]


def test_fresh_ignores_existing_snapshot(tmp_path):
    cache = tmp_path / "cache"
    shared = tmp_path / "shared"
    cache.mkdir()
    shared.mkdir()

    warm_http = _Http("network")
    warm = SnapshotClient(warm_http, _Budget(), cache=cache, shared=shared)
    warm.get("https://api.example.org/x", {"q": "1"})
    assert warm_http.live == 1

    # network：每次都真发请求，不再拿上一轮响应顶替（2026-12-20 起的口径）
    again_http = _Http("network")
    again = SnapshotClient(again_http, _Budget(), cache=cache, shared=shared)
    again.get("https://api.example.org/x", {"q": "1"})
    assert again_http.live == 1
    assert again.reused == 0

    # prefer-cache：命中已有快照就不发请求，复用的计入 reused
    prefer_http = _Http("prefer-cache")
    prefer = SnapshotClient(prefer_http, _Budget(), cache=cache, shared=shared)
    prefer.get("https://api.example.org/x", {"q": "1"})
    assert prefer_http.live == 0
    assert prefer.reused == 1

    # fresh：同样的请求必须重新发出去
    fresh_http = _Http("fresh")
    fresh = SnapshotClient(fresh_http, _Budget(), cache=cache, shared=shared)
    fresh.get("https://api.example.org/x", {"q": "1"})
    assert fresh_http.live == 1
    assert fresh.reused == 0
    assert fresh.live_fetches == 1


def test_fresh_still_writes_snapshot(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    http = _Http("fresh")
    client = SnapshotClient(http, _Budget(), cache=cache)
    client.get("https://api.example.org/y", {"q": "2"})
    files = list(cache.glob("*.json"))
    assert files, "fresh 也要把这一轮的响应落盘，供下一次重放"
    assert json.loads(files[0].read_text(encoding="utf-8"))["attempts"] == [200]
