"""抓取口径与判定口径分开：省搜索配额不等于把判定也锁死。

2026-12-17 用 ``--cache-mode cache-only`` 复跑时，判定缓存 0 命中（提示词当天改过，
缓存键是提示词哈希），于是 127 篇已解析全文一条证据都没判出来，整轮只剩 4 条。
这里的用例锁住"两种口径可以各选各的"。
"""

from __future__ import annotations

import pytest

from citation_agent.utils.cache import LLM_MODES, normalize_llm_mode


def test_normalize_llm_mode_accepts_three_values_and_rejects_junk():
    assert normalize_llm_mode(None) == "auto"
    assert normalize_llm_mode("") == "auto"
    assert normalize_llm_mode("AUTO") == "auto"
    assert normalize_llm_mode("live") == "live"
    assert normalize_llm_mode("no-cache") == "live"
    assert normalize_llm_mode("cache-only") == "cache-only"
    assert set(LLM_MODES) == {"auto", "live", "cache-only"}
    with pytest.raises(ValueError):
        normalize_llm_mode("prefer-cache")


def test_agent_wires_llm_mode_independently_from_cache_mode(tmp_path, monkeypatch):
    from citation_agent.agent.orchestrator import CitationAgent

    monkeypatch.setenv("LLM_API_KEY", "test-key-not-used")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    # 抓取离线、判定允许真调模型：这正是"省搜索配额、仍要判出证据"的用法
    agent = CitationAgent(
        "configs/chenlu.yaml",
        output_dir=tmp_path / "a",
        cache_mode="cache-only",
        llm_mode="auto",
    )
    assert agent.cache_mode == "cache-only"
    assert agent.llm.cache_only is False

    # 两边都锁死：不联网、也不调模型
    strict = CitationAgent(
        "configs/chenlu.yaml",
        output_dir=tmp_path / "b",
        cache_mode="cache-only",
        llm_mode="cache-only",
    )
    assert strict.llm.cache_only is True

    # 论文数据全走缓存，但每条判定都真调模型：缓存不参与读取
    live = CitationAgent(
        "configs/chenlu.yaml",
        output_dir=tmp_path / "c",
        cache_mode="cache-only",
        llm_mode="live",
    )
    assert live.cache_mode == "cache-only"
    assert live.llm.cache_only is False
    assert live.llm.bypass_cache is True
    assert agent.llm.bypass_cache is False


def test_live_mode_ignores_existing_llm_cache(tmp_path, monkeypatch):
    """判定不缓存：缓存里预置的旧判定不得被采用，也不会被写回。"""
    from citation_agent.agent.llm import LLMClient, LLMError
    from citation_agent.utils.cache import DiskCache

    cache = DiskCache(tmp_path / "cache")
    monkeypatch.setenv("LLM_API_KEY", "test-key-not-used")
    # 指向本地一个必然拒绝连接的端口：要断得干脆，不能让用例挂在 DNS 或退避上
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    seed = LLMClient(cache=cache, max_retries=0, timeout=1)
    key = seed._cache_key("sys", "user")
    cache.set(key, {"label": "背景提及"})

    auto = LLMClient(cache=cache, max_retries=0, timeout=1)
    with pytest.raises(LLMError):  # 端点不可达 → 说明它确实去请求了，而不是回缓存
        auto.chat_json_meta("sys", "user")
    assert auto.cache_hits == 0
    # 预置的那条仍在原地，但不参与任何判定；客户端也不会往里写新判定
    assert cache.get(key) == {"label": "背景提及"}
    assert cache.get(auto._cache_key("sys2", "user2")) is None

    live = LLMClient(cache=cache, max_retries=0, timeout=1, bypass_cache=True)
    with pytest.raises(LLMError):
        live.chat_json_meta("sys", "user")
    assert live.cache_hits == 0

def test_agent_wires_split_cache_scopes(tmp_path, monkeypatch):
    """个人信息与全文各走各的口径，且都写进 run_meta 的缓存段。"""
    from citation_agent.agent.orchestrator import CitationAgent

    monkeypatch.setenv("LLM_API_KEY", "test-key-not-used")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")

    agent = CitationAgent(
        "configs/chenlu.yaml",
        output_dir=tmp_path / "split",
        cache_mode="cache-only",
        cache_mode_profile="network",
        llm_mode="cache-only",
    )
    assert agent.cache_mode == "cache-only"
    assert agent.profile_cache_mode == "network"
    assert agent.fulltext_cache_mode == "cache-only"  # 没单独指定 → 跟随总口径
    assert agent.http.mode_for("profile") == "network"
    assert agent.http.mode_for("fulltext") == "cache-only"
    assert agent.http.mode_for(None) == "cache-only"
    assert agent.resolver.local_only is True
    meta = agent._cache_meta({})
    assert meta["cache_mode_profile"] == "network"
    assert meta["cache_mode_fulltext"] == "cache-only"
