"""带限流、退避重试与缓存的 HTTP 客户端。"""

from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import requests

from .cache import DiskCache

logger = logging.getLogger(__name__)


_SECRET_PARAM = re.compile(
    r"(?i)((?:api[_-]?key|apikey|access[_-]?token|token|key|sig|signature)=)[^&\s\"']+"
)


def redact_secrets(text: str) -> str:
    """把 URL / 报错文本里的密钥参数替换成 ***，避免写进日志、快照和报告。"""
    return _SECRET_PARAM.sub(lambda m: m.group(1) + "***", str(text))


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
        user_agent: str | None = None,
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
        if not user_agent:
            # 联系方式只从 .env 读：Crossref / arXiv / OpenAlex 的礼貌池都看 UA 里的 mailto
            contact = os.getenv("CONTACT_EMAIL") or os.getenv("OPENALEX_MAILTO") or ""
            user_agent = f"citation-agent/0.1 (mailto:{contact})" if contact else "citation-agent/0.1"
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

    def _request(
        self,
        method: str,
        url: str,
        deadline: float | None = None,
        max_retries: int | None = None,
        **kwargs: Any,
    ) -> requests.Response:
        """带重试的请求。`deadline` 是这一次调用的总耗时上限（秒）。

        重试也受同一个 deadline 约束：连不上的站点（例如被墙的 arxiv.org）
        每次尝试都要等 20s connect timeout，4 次就是 80s 起步，
        再叠上多层跳数会把整轮墙钟预算吃光，所以到点必须硬失败。

        `max_retries` 可按调用覆盖：探测备用端点这种"失败就是答案"的请求
        不该走满默认重试，否则一次探测白等好几轮退避。
        """
        attempts = self.max_retries if max_retries is None else max(0, max_retries)
        started = time.monotonic()
        last_error: Exception | None = None
        for attempt in range(attempts + 1):
            self._throttle(url)
            attempt_timeout = self.timeout
            if deadline is not None:
                left = deadline - (time.monotonic() - started)
                if left <= 1.0:
                    raise HttpError(f"下载超时（{deadline:.0f}s）: {redact_secrets(url)}", status=408)
                attempt_timeout = min(self.timeout, max(2.0, left))
            try:
                response = self.session.request(method, url, timeout=attempt_timeout, **kwargs)
            except requests.RequestException as exc:
                last_error = exc
                logger.warning("HTTP 请求失败 (%s/%s): %s", attempt + 1, attempts + 1, exc)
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
            if deadline is not None and (time.monotonic() - started) >= deadline:
                break
            time.sleep(self.backoff_base ** (attempt + 1))
        raise HttpError(f"重试耗尽: {redact_secrets(url)} ({redact_secrets(last_error or '')})")

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: int | None = None,
        max_retries: int | None = None,
    ) -> Any:
        if self.cache is not None:
            key = DiskCache.make_key("http", url=url, params=params or {})
            cached = self.cache.get(key)
            if cached is not None:
                return cached
        response = self._request("GET", url, params=params, headers=headers, max_retries=max_retries)
        data = response.json()
        if self.cache is not None:
            self.cache.set(key, data)
        return data

    def get_bytes(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        max_bytes: int = 80 * 1024 * 1024,
        deadline: float | None = None,
    ) -> tuple[bytes, str]:
        """流式下载并设两道硬闸：体积上限与总耗时上限。

        `requests` 的 timeout 只管单次 socket 读写，遇到持续吐字节的大文件
        （几百 MB 的会议论文集 PDF）会永远读不完；这里按块累计，超限直接放弃。
        """
        started = time.monotonic()
        response = self._request("GET", url, headers=headers, stream=True, deadline=deadline)
        chunks: list[bytes] = []
        total = 0
        try:
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                total += len(chunk)
                if total > max_bytes:
                    raise HttpError(
                        f"文件超过上限 {max_bytes // (1024 * 1024)}MB: {url}", status=413
                    )
                if deadline is not None and time.monotonic() - started > deadline:
                    raise HttpError(f"下载超时（{deadline:.0f}s）: {redact_secrets(url)}", status=408)
                chunks.append(chunk)
        finally:
            response.close()
        return b"".join(chunks), response.headers.get("Content-Type", "")
