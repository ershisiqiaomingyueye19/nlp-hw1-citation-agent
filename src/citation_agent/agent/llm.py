"""统一 LLM 客户端（OpenAI 兼容接口）。

复用 HttpClient 的 DiskCache 做请求级缓存：同参数复跑近乎瞬时。
带指数退避重试：429/5xx 自动退避重试，不掀掉整个 run。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from typing import Any, Callable

import requests

from ..utils.cache import DiskCache

logger = logging.getLogger(__name__)

# 不设默认端点与默认模型：缺 LLM_BASE_URL / LLM_MODEL 时宁可当作"未配置"走规则兜底，
# 也不要把请求（以及评审环境里可能存在的 key）发到第三方服务上。
DEFAULT_BASE_URL = ""
DEFAULT_MODEL = ""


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
        max_retries: int = 3,
        backoff_base: float = 2.0,
        budget_spend: Callable[[str, int], None] | None = None,
        cache: DiskCache | None = None,
        cache_only: bool = False,
    ) -> None:
        self.base_url = (base_url or os.environ.get("LLM_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        # 只认 LLM_API_KEY：不再兜底读通用的 API_KEY，避免把别的服务的密钥误发到 LLM 端点
        self.api_key = api_key or os.environ.get("LLM_API_KEY") or ""
        self.model = model or os.environ.get("LLM_MODEL") or DEFAULT_MODEL
        self.timeout = timeout
        self.temperature = temperature
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.budget_spend = budget_spend
        self._cache = cache
        # 仅用缓存模式：判定结果只从缓存取，取不到就报错由上层降级为"未核验"。
        # 不加这个开关的话，"不联网"只对 HTTP 成立，LLM 请求照发，模式名就成了谎话。
        self.cache_only = cache_only
        # 本次进程内的缓存命中/真实调用计数（报告与 run_meta 用）
        self.cache_hits = 0
        self.live_calls = 0
        # 最近一次 chat_json 是否命中缓存：供判定阶段写进证据级 provenance
        self.last_cache_hit = False

    @property
    def available(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    def _cache_key(self, system: str, user: str) -> str:
        payload = f"{self.model}|{self.temperature}|{system}|{user}"
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
        return f"llm_{digest}"

    def _cached_get(self, key: str) -> dict[str, Any] | None:
        if self._cache is None:
            return None
        try:
            return self._cache.get(key)
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            return None

    def _cached_set(self, key: str, value: dict[str, Any]) -> None:
        if self._cache is None:
            return
        try:
            self._cache.set(key, value)
        except OSError:
            logger.debug("LLM 缓存写入失败（不影响运行）")

    def chat_json(
        self,
        system: str,
        user: str,
        *,
        use_cache: bool = True,
        skip_budget: bool = False,
    ) -> dict[str, Any]:
        if not self.available:
            raise LLMError("LLM 未配置（需要 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）")

        self.last_cache_hit = False
        # 缓存命中：不消耗预算
        cache_key = self._cache_key(system, user)
        if use_cache:
            cached = self._cached_get(cache_key)
            if cached is not None:
                logger.debug("LLM 缓存命中")
                self.cache_hits += 1
                self.last_cache_hit = True
                return cached
        if self.cache_only:
            raise LLMError("cache-only 模式：这条判定没有缓存可用，按未核验处理，不联网兜补")

        if not skip_budget and self.budget_spend is not None:
            self.budget_spend("max_llm_calls", 1)

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.api_key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": self.model,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                        "temperature": self.temperature,
                        "response_format": {"type": "json_object"},
                    },
                    timeout=self.timeout,
                )
                if response.status_code >= 400:
                    # 429/5xx 可重试；其他 4xx 不重试
                    if response.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                        wait = self.backoff_base ** (attempt + 1)
                        retry_after = response.headers.get("Retry-After")
                        if retry_after and retry_after.isdigit():
                            wait = min(float(retry_after), 60.0)
                        logger.warning(
                            "LLM HTTP %s，退避 %.1fs 后重试（%d/%d）",
                            response.status_code,
                            wait,
                            attempt + 1,
                            self.max_retries,
                        )
                        time.sleep(wait)
                        last_error = LLMError(f"LLM HTTP {response.status_code}: {response.text[:300]}")
                        continue
                    raise LLMError(f"LLM HTTP {response.status_code}: {response.text[:500]}")

                self.live_calls += 1
                self.last_cache_hit = False
                payload = response.json()
                content = payload["choices"][0]["message"]["content"]
                result = json.loads(content)
                if use_cache:
                    self._cached_set(cache_key, result)
                return result
            except requests.RequestException as exc:
                if attempt < self.max_retries:
                    wait = self.backoff_base ** (attempt + 1)
                    logger.warning("LLM 网络错误，退避 %.1fs 后重试（%d/%d）: %s", wait, attempt + 1, self.max_retries, exc)
                    time.sleep(wait)
                    last_error = exc
                    continue
                raise LLMError(f"LLM 请求失败（重试 {self.max_retries} 次后仍失败）: {exc}") from exc
            except (json.JSONDecodeError, KeyError, IndexError) as exc:
                raise LLMError(f"LLM 响应解析失败: {exc}") from exc

        # 理论上不会到达这里（循环内 return 或 raise），保险起见
        raise LLMError(f"LLM 请求失败: {last_error}")
