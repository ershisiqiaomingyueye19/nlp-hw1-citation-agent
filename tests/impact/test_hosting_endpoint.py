"""托管平台（Hugging Face）端点回退。

直连 huggingface.co 在国内常被 DNS 拦（getaddrinfo 11002）。这里不做独立探测
（探测会被镜像偶发的 502 误伤），而是用真实查询探路：直连取不到就换 hf-mirror，
HF_ENDPOINT 仍最高优先级。
"""

from __future__ import annotations

import pytest

from citation_agent.impact import ecosystem as eco


class _Client:
    """按域名决定行为：blocked 里的域名抛异常，其余返回 table 里的列表。"""

    def __init__(self, table=None, blocked=()):
        self.table = table or {}
        self.blocked = set(blocked)
        self.calls: list[str] = []

    def get_json(self, url, params=None, **kwargs):
        self.calls.append(url)
        host = url.split("/api/")[0]
        if host in self.blocked:
            raise ConnectionError("getaddrinfo failed")
        kind = "datasets" if "/datasets" in url else "models"
        return self.table.get(kind, [])


@pytest.fixture(autouse=True)
def _clear(monkeypatch):
    monkeypatch.delenv("HF_ENDPOINT", raising=False)
    eco.reset_hosting_cache()
    yield
    eco.reset_hosting_cache()


def test_falls_back_to_mirror_when_direct_blocked():
    client = _Client({"models": [{"id": "x/y", "downloads": 3}]}, blocked=[eco.HF_ENDPOINT_DEFAULT])
    out = eco._hosting(client, "LGESQL", 5)
    assert out["status"] == "ok"
    assert out["endpoint"] == eco.HF_ENDPOINT_MIRROR
    assert "镜像" in out["endpoint_note"]
    assert out["models"][0]["url"].startswith(eco.HF_ENDPOINT_MIRROR)


def test_working_endpoint_is_reused_for_next_paper():
    client = _Client({"models": []}, blocked=[eco.HF_ENDPOINT_DEFAULT])
    eco._hosting(client, "LGESQL", 5)
    before = len(client.calls)
    eco._hosting(client, "AgentGraph", 5)
    new_calls = client.calls[before:]
    assert len(new_calls) == 2
    assert all(eco.HF_ENDPOINT_MIRROR in c for c in new_calls)


def test_env_endpoint_takes_priority(monkeypatch):
    monkeypatch.setenv("HF_ENDPOINT", "https://hf.example.com/")
    client = _Client({"models": [{"id": "a/b"}]})
    out = eco._hosting(client, "LGESQL", 5)
    assert out["endpoint"] == "https://hf.example.com"
    assert "HF_ENDPOINT" in out["endpoint_note"]
    assert client.calls[0].startswith("https://hf.example.com")


def test_both_endpoints_down_marks_unavailable_and_short_circuits():
    client = _Client(blocked=[eco.HF_ENDPOINT_DEFAULT, eco.HF_ENDPOINT_MIRROR])
    out = eco._hosting(client, "LGESQL", 5)
    assert out["status"] == "unavailable"
    assert "hf-mirror" in out["reason"]
    calls = len(client.calls)
    again = eco._hosting(client, "AgentGraph", 5)
    assert again["status"] == "unavailable"
    assert len(client.calls) == calls  # 不再重试


def test_zero_hits_is_ok_not_unavailable():
    out = eco._hosting(_Client({"models": [], "datasets": []}), "LGESQL", 5)
    assert out["status"] == "ok"
    assert out["models"] == [] and out["datasets"] == []
    assert out["endpoint"] == eco.HF_ENDPOINT_DEFAULT


def test_partial_success_keeps_models_when_datasets_fail():
    class Half(_Client):
        def get_json(self, url, params=None, **kwargs):
            if "/datasets" in url:
                raise TimeoutError("slow")
            return [{"id": "m/1", "downloads": 7}]

    out = eco._hosting(Half(), "AgentGraph", 5)
    assert out["status"] == "ok"
    assert out["models"][0]["id"] == "m/1"
    assert out["datasets"] == []