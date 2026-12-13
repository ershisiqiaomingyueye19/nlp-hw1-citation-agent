"""带限流、退避重试与缓存的 HTTP 客户端。"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests

from .cache import DiskCache

logger = logging.getLogger(__name__)


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class _HostLimiter:
    min_interval: float
    last_called: float = 0.0


class HttpClient:
    """同步 HTTP 客户端。默认 1.1 秒/域名，匹配 S2 匿名池的 1 RPS 约束。"""

    def __init__(
        self,
        cache: DiskCache | None = None,
        timeout: int = 30,
        max_retries: int = 4,
        backoff_base: float = 1.5,
        min_interval: float = 1.1,
        user_agent: str = "citation-agent/0.1",
        max_retry_wait: float = 20.0,
    ) -> None:
        self.cache = cache
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        # 服务端 Retry-After 可能是几万秒（当日配额耗尽）。超过该上限即硬失败，
        # 由调用方降级为“未核验/不可用”，不允许整轮阻塞。
        self.max_retry_wait = max_retry_wait
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": user_agent})
        self._limiters: dict[str, _HostLimiter] = {}
        self._min_interval = min_interval

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        limiter = self._limiters.setdefault(host, _HostLimiter(self._min_interval))
        wait = limiter.min_interval - (time.monotonic() - limiter.last_called)
        if wait > 0:
            time.sleep(wait)
        limiter.last_called = time.monotonic()

    def _request(self, method: str, url: str, **kwargs: Any) -> requests.Response:
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            self._throttle(url)
            try:
                response = self.session.request(method, url, timeout=self.timeout, **kwargs)
            except requests.RequestException as exc:
                last_error = exc
                logger.warning("HTTP 请求失败 (%s/%s): %s", attempt + 1, self.max_retries + 1, exc)
            else:
                if response.status_code < 400:
                    return response
                if response.status_code not in (429, 500, 502, 503, 504):
                    raise HttpError(
                        f"HTTP {response.status_code}: {response.text[:200]}",
                        status=response.status_code,
                    )
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else self.backoff_base ** (attempt + 1)
                if delay > self.max_retry_wait:
                    # 服务端给的 Retry-After 可能是几万秒（配额耗尽），不能真的睡
                    raise HttpError(
                        f"HTTP {response.status_code}，Retry-After={delay:.0f}s 超过上限 "
                        f"{self.max_retry_wait:.0f}s，按硬失败处理: {response.text[:120]}",
                        status=response.status_code,
                    )
                logger.warning("HTTP %s，%.1fs 后重试", response.status_code, delay)
                time.sleep(delay)
                continue
            time.sleep(self.backoff_base ** (attempt + 1))
        raise HttpError(f"重试耗尽: {url} ({last_error})")

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: int | None = None,
    ) -> Any:
        if self.cache is not None:
            key = DiskCache.make_key("http", url=url, params=params or {})
            cached = self.cache.get(key)
            if cached is not None:
                return cached
        response = self._request("GET", url, params=params, headers=headers)
        data = response.json()
        if self.cache is not None:
            self.cache.set(key, data)
        return data

    def get_bytes(
        self, url: str, headers: dict[str, str] | None = None
    ) -> tuple[bytes, str]:
        response = self._request("GET", url, headers=headers)
        return response.content, response.headers.get("Content-Type", "")
