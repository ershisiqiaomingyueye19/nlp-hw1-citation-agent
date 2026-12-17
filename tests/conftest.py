"""测试环境隔离：没有开发者本机的 .env 也必须能跑。

`CitationAgent` 的 preflight 要求配置了模型（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL），
否则拒绝启动。过去这个条件由开发者本机的 .env 满足，CI 上没有 .env，
`tests/test_collection.py` 的两个用例就必然失败（2026-12-14 起 CI 全红）。

这里统一注入占位值：

- `load_env()` 不覆盖已存在的环境变量，因此占位值优先于本地 .env；
- 这些用例只跑采集（collect_only），不会调用模型，占位值不产生任何网络请求。

副作用是"本地能过、CI 过不了"这条路径被切断：任何依赖真实密钥的新用例，
在本地也会按 CI 的条件失败。
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _stub_llm_env(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "test-key-not-used")
    monkeypatch.setenv("LLM_BASE_URL", "https://llm.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "test-model")
