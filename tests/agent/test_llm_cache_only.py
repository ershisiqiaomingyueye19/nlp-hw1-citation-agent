"""判定结果一律不进缓存。

2026-12-20 的口径：缓存只保存从网络取回的真实响应与全文，
模型给出的判定／打分属于对材料的解读，不能缓存，也不能读历史判定充数。
这里锁住两件事：写不进缓存、读到缓存也不采用。
"""

from __future__ import annotations

import pytest

from citation_agent.agent.llm import LLMClient, LLMError
from citation_agent.utils.cache import DiskCache


def _client(tmp_path, cache_only: bool = False) -> LLMClient:
    return LLMClient(
        base_url="http://127.0.0.1:1/v1",
        api_key="test-key-not-used",
        model="test-model",
        cache=DiskCache(tmp_path / "cache", ttl=-1),
        cache_only=cache_only,
        max_retries=0,
        timeout=1,
    )


def test_judgement_is_never_written_to_cache(tmp_path):
    client = _client(tmp_path)
    key = client._cache_key("sys", "user")
    client._cached_set(key, {"label": "positive"})
    assert client._cache.get(key) is None


def test_cached_judgement_is_never_served(tmp_path):
    client = _client(tmp_path)
    key = client._cache_key("sys", "user")
    # 直接往底层缓存里塞一条"上次的判定"，读判定时也必须视同没有
    client._cache.set(key, {"label": "positive"})
    assert client._cached_get(key) is None
    # 于是它会去真调模型；端点不可达 → 报错，而不是把旧判定返回
    with pytest.raises(LLMError):
        client.chat_json_meta("sys", "user")
    assert client.cache_hits == 0
