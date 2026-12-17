"""LLM 侧的"仅用缓存"：判定也属于网络请求，不能只对 HTTP 生效。

不加这个开关时，`cache-only` 会让 HTTP 一个请求都不发、LLM 却照发，
模式名与实际行为不一致；这里锁住"没缓存就报错、由上层降级为未核验"。
"""

from __future__ import annotations

import pytest

from citation_agent.agent.llm import LLMClient, LLMError
from citation_agent.utils.cache import DiskCache


def _client(tmp_path, cache_only: bool) -> LLMClient:
    return LLMClient(
        base_url="https://llm.invalid/v1",
        api_key="test-key-not-used",
        model="test-model",
        cache=DiskCache(tmp_path / "cache", ttl=-1),
        cache_only=cache_only,
    )


def test_cache_only_serves_cached_judgement_without_calling_out(tmp_path):
    client = _client(tmp_path, cache_only=True)
    client._cache.set(client._cache_key("sys", "user"), {"label": "positive"})
    assert client.chat_json("sys", "user")["label"] == "positive"
    assert client.cache_hits == 1
    assert client.live_calls == 0


def test_cache_only_raises_on_miss_instead_of_going_online(tmp_path):
    client = _client(tmp_path, cache_only=True)
    with pytest.raises(LLMError) as exc:
        client.chat_json("sys", "no-such-cached-call")
    assert "cache-only" in str(exc.value)
    assert client.live_calls == 0
