"""抓取口径与判定口径分开：省搜索配额不等于把判定也锁死。

2026-12-17 用 ``--cache-mode cache-only`` 复跑时，判定缓存 0 命中（提示词当天改过，
缓存键是提示词哈希），于是 127 篇已解析全文一条证据都没判出来，整轮只剩 4 条。
这里的用例锁住"两种口径可以各选各的"。
"""

from __future__ import annotations

import pytest

from citation_agent.utils.cache import LLM_MODES, normalize_llm_mode


def test_normalize_llm_mode_accepts_two_values_and_rejects_junk():
    assert normalize_llm_mode(None) == "auto"
    assert normalize_llm_mode("") == "auto"
    assert normalize_llm_mode("AUTO") == "auto"
    assert normalize_llm_mode("cache-only") == "cache-only"
    assert set(LLM_MODES) == {"auto", "cache-only"}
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

    # 两边都锁死：完全断网演示
    strict = CitationAgent(
        "configs/chenlu.yaml",
        output_dir=tmp_path / "b",
        cache_mode="cache-only",
        llm_mode="cache-only",
    )
    assert strict.llm.cache_only is True
