"""运行级缓存留痕：cache_usage.json 必须能单独翻，不必先读一长串 run_meta。

这一份文件是答辩时的"当场抓的还是上次的"证据入口，字段缺一个都说不清。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from citation_agent.agent.orchestrator import CitationAgent


def _agent(tmp_path) -> CitationAgent:
    """只造出写文件需要的那几个属性，不跑构造函数（那要建预算、连 LLM）。"""
    agent = object.__new__(CitationAgent)
    agent.output_dir = tmp_path
    agent.config = SimpleNamespace(cache_dir=tmp_path / "cache")
    agent.http = SimpleNamespace(fallbacks=[{"url": "https://example.org/x", "age_hours": 3.0}])
    return agent


def test_cache_usage_file_lists_counters_and_fallbacks(tmp_path):
    agent = _agent(tmp_path)
    agent._write_cache_usage(
        {
            "mode": "network",
            "mode_label": "联网优先（失败时用缓存兜底）",
            "http_live_requests": 88,
            "http_cache_hits": 0,
            "http_stale_fallbacks": 2,
        }
    )
    payload = json.loads((tmp_path / "cache_usage.json").read_text(encoding="utf-8"))
    assert payload["mode"] == "network"
    assert payload["http_live_requests"] == 88
    assert payload["fallbacks"][0]["url"] == "https://example.org/x"
    assert payload["cache_dir"].endswith("cache")
