"""OpenAI 兼容 LLM 客户端。没有密钥时 available=False，调用方自动降级。"""

from __future__ import annotations

import json
import os
from typing import Any

import requests


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: int = 60,
        temperature: float = 0.0,
        budget_spend: Any | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.getenv("LLM_API_KEY", "")
        self.model = model or os.getenv("LLM_MODEL", "")
        self.timeout = timeout
        self.temperature = temperature
        self.budget_spend = budget_spend

    @property
    def available(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    def chat_json(self, system: str, user: str) -> dict[str, Any]:
        if not self.available:
            raise LLMError("LLM 未配置：请设置 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL")
        if self.budget_spend is not None:
            self.budget_spend("max_llm_calls")
        response = requests.post(
            f"{self.base_url}/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={
                "model": self.model,
                "temperature": self.temperature,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
            timeout=self.timeout,
        )
        if response.status_code >= 400:
            raise LLMError(f"LLM HTTP {response.status_code}: {response.text[:300]}")
        content = response.json()["choices"][0]["message"]["content"]
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            raise LLMError(f"LLM 未返回合法 JSON: {content[:200]}") from exc
