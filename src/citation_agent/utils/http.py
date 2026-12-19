"""带限流、退避重试与缓存的 HTTP 客户端。"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlparse

import requests

from .cache import DiskCache, normalize_mode

logger = logging.getLogger(__name__)


_SECRET_PARAM = re.compile(
    r"(?i)((?:api[_-]?key|apikey|access[_-]?token|token|key|sig|signature)=)[^&\s\"']+"
)

# mailto 不是密钥，但它是个人邮箱：随 source_snapshot.json 一起交上去等于泄露联系方式。
_EMAIL_PARAM = re.compile(r"(?i)(mailto=)[^&\s\"']+")


def redact_secrets(text: str) -> str:
    """把 URL / 报错文本里的密钥参数与邮箱替换成 ***，避免写进日志、快照和报告。"""
    masked = _SECRET_PARAM.sub(lambda m: m.group(1) + "***", str(text))
    return _EMAIL_PARAM.sub(lambda m: m.group(1) + "***", masked)


def redact_keys_only(text: str) -> str:
    """只遮密钥、保留邮箱：用于兼容历史快照键（脱敏规则改过，键不能跟着变）。"""
    return _SECRET_PARAM.sub(lambda m: m.group(1) + "***", str(text))


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class _HostLimiter:
    min_interval: float
    last_called: float = 0.0
    # 初始档位：429 之后只往上抬，不会因为"这一轮运气好"就缩回比配置更密
    base_interval: float = 0.0
    slowdowns: int = 0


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
        cache_mode: str = "network",
        scope_modes: dict[str, str] | None = None,
        min_interval_by_host: dict[str, float] | None = None,
        slowdown_cap: float = 5.0,
    ) -> None:
        self.cache = cache
        self.mode = normalize_mode(cache_mode)
        # 分路的缓存口径：同一次运行里，"取作者档案"和"下论文全文"可以各走各的。
        # 例如 profile=network 只为了补一次身份核验，fulltext=cache-only 表示全文只用本地已有件。
        # 没在 scope_modes 里写的类别一律跟随 self.mode。
        self.scope_modes = {
            key: normalize_mode(value) for key, value in (scope_modes or {}).items() if value
        }
        # 溯源计数：报告里"哪些数是这次真的抓到的"必须说清楚，不能拿缓存假装联网。
        self.live_requests = 0   # 成功返回的联网响应条数
        self.cache_hits = 0      # 未过期缓存直接顶上的条数（prefer-cache/cache-only）
        self.stale_hits = 0
        # 逐条 WARNING 的上限：超过就只记 debug，避免"每篇一条"刷屏
        self.stale_log_limit = 20      # 网络失败或 cache-only 时用过期的上次结果兜底的条数
        self.cache_misses = 0    # cache-only 下确实没有缓存的条数
        # 身份核验补查白名单：cache-only 一律不联网的原则不变，只有这里列出的
        # 域名（作者档案）在显式开启时允许补一次真实请求，补完照常写进缓存。
        self.allow_live_hosts: set[str] = set()
        self.identity_live_requests = 0
        # 补查硬上限：到顶之后退回严格 cache-only（没缓存就按取不到处理），
        # 保证"最多补一轮"这句话在代码里成立，而不是只靠人工盯着。
        self.identity_live_max: int | None = None
        self.fallbacks: list[dict[str, Any]] = []  # 兜底明细（脱敏后），供 cache_usage.json
        # 最近一次取数的来源：调用方据此决定这次要不要扣下载预算、报告里算不算"缓存复用"
        self.last_was_cached = False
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
        # 按域名分档：各家的公开配额差了两个数量级——S2 匿名池 1 RPS，OpenAlex 礼貌池
        # 10 RPS，Crossref 礼貌池 50 RPS。原来所有域名统一 1.1s，等于是拿最严的那家去
        # 卡最松的那家，采集阶段九成时间花在空等上。这里按"公开配额的一半"落档，
        # 命中 429 再逐个域名向上回调（_slow_down），不会把站点打疼。
        self._min_interval_by_host = {
            str(host).strip().lower(): max(0.0, float(value))
            for host, value in (min_interval_by_host or {}).items()
            if str(host).strip()
        }
        self._slowdown_cap = max(1.0, float(slowdown_cap))
        # 并发抓取时 `_throttle` 必须按域名串行：
        # 两个线程同时读到"离上次已过 1.0s"就会一起放行，实际速率翻倍，
        # 结果是被站点限流（429）反而更慢。锁只按域名，不同站点仍可并行。
        self._limiter_lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}
        # 溯源计数会被多个抓取线程同时自增：`+=` 不是原子操作，不锁会少记。
        # 用 RLock：_record_stale 自己也会再调一次计数（_bump），普通锁会自锁死。
        self._stat_lock = threading.RLock()

    def mode_for(self, scope: str | None = None) -> str:
        """某一路径（scope）本轮的实际缓存口径；没单独配就跟随全局。"""
        if not scope:
            return self.mode
        return self.scope_modes.get(scope, self.mode)

    def interval_for(self, url: str) -> float:
        """这条 URL 该按多长的间隔放行：先按域名精确命中，再退到子域后缀，最后用全局值。"""
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            return self._min_interval
        if host in self._min_interval_by_host:
            return self._min_interval_by_host[host]
        # api.openalex.org / openalex.org 这类配一层就能覆盖子域
        for pattern, value in self._min_interval_by_host.items():
            if host == pattern or host.endswith("." + pattern):
                return value
        return self._min_interval

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        interval = self.interval_for(url)
        with self._limiter_lock:
            limiter = self._limiters.get(host)
            if limiter is None:
                limiter = _HostLimiter(interval, base_interval=interval)
                self._limiters[host] = limiter
            host_lock = self._host_locks.setdefault(host, threading.Lock())
        with host_lock:
            wait = limiter.min_interval - (time.monotonic() - limiter.last_called)
            if wait > 0:
                time.sleep(wait)
            limiter.last_called = time.monotonic()

    def _slow_down(self, url: str) -> None:
        """被站点限流后只调慢这一个域名：翻倍，封顶 slowdown_cap，绝不反向提速。

        这是"按域名放开"的刹车：某家真的比公开配额更严时，第一次 429 就自动退回去，
        不会出现"放开后一路撞墙、比原来更慢"的结果。
        """
        host = urlparse(url).netloc
        with self._limiter_lock:
            limiter = self._limiters.get(host)
            if limiter is None:
                return
            limiter.slowdowns += 1
            # 只翻倍、不跳档：0.15s 的域名撞一次变 0.3s，再撞变 0.6s，封顶 slowdown_cap
            limiter.min_interval = min(
                self._slowdown_cap, max(limiter.min_interval * 2.0, 0.05)
            )

    def interval_report(self) -> dict[str, Any]:
        """当前各域名的实际间隔与降速次数，供 run_meta 核对"有没有按限额走"。"""
        with self._limiter_lock:
            return {
                host: {
                    "interval": round(limiter.min_interval, 3),
                    "slowdowns": limiter.slowdowns,
                }
                for host, limiter in sorted(self._limiters.items())
            }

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
                if response.status_code in (429, 503):
                    # 只调慢撞墙的这个域名；别的站点不受牵连
                    self._slow_down(url)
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

    # ---------------------------------------------------------------- 缓存策略
    def _cache_key(self, namespace: str, url: str, params: dict[str, Any] | None) -> str:
        return DiskCache.make_key(namespace, url=url, params=params or {})

    def _bump(self, name: str) -> None:
        """线程安全地自增溯源计数。"""
        with self._stat_lock:
            setattr(self, name, getattr(self, name) + 1)

    def _record_stale(self, url: str, age: float, reason: str) -> None:
        """记一次"用过期缓存兜底"：计数 + 明细 + 日志，三处都要留痕。"""
        with self._stat_lock:
            self._bump("stale_hits")
        if len(self.fallbacks) < 100:
            self.fallbacks.append(
                {
                    "url": redact_secrets(url),
                    "age_hours": round(age / 3600, 1),
                    "reason": reason[:180],
                }
            )
        # 逐条打 WARNING 会把运行日志淹掉（几百篇、每篇四五跳）。这里只对前若干条
        # 开口，之后降到 debug：计数（stale_hits）与 fallbacks 明细一条不丢，
        # 报告里能数出到底兜底了多少次，日志也不至于看不出别的东西。
        quiet = "cache-only" in reason or self.stale_hits > self.stale_log_limit
        log = logger.debug if quiet else logger.warning
        log(
            "改用 %.1f 小时前的缓存响应（%s）：%s", age / 3600, reason[:60], redact_secrets(url)
        )

    def _cache_hit(
        self,
        namespace: str,
        url: str,
        params: dict[str, Any] | None,
        mode: str | None = None,
    ) -> Any | None:
        """按当前模式读缓存。返回 None 表示"该去联网"。"""
        mode = mode or self.mode
        if self.cache is None or mode == "off":
            return None
        # 先按"没命中缓存"记，命中分支再翻过来：调用方据此判断这次有没有真发请求
        self.last_was_cached = False
        key = self._cache_key(namespace, url, params)
        if mode in ("prefer-cache", "cache-only"):
            fresh = self.cache.read(key)
            if fresh is not None:
                self._bump("cache_hits")
                self.last_was_cached = True
                return fresh[0]
        if mode == "cache-only":
            stale = self.cache.read(key, allow_stale=True)
            if stale is not None:
                self._record_stale(url, stale[1], "cache-only 模式")
                self.last_was_cached = True
                return stale[0]
            if self._live_ok(url):
                # 白名单放行：这条请求按"去联网"处理，调用方会照常记账并写回缓存，
                # 下一轮 cache-only 直接命中，不会反复消耗接口。
                return None
            self._bump("cache_misses")
            raise HttpError(f"cache-only 模式下没有可用缓存: {redact_secrets(url)}")
        return None

    def _live_ok(self, url: str) -> bool:
        """cache-only 下这条 URL 是否属于被显式放行的身份补查目标。

        只放行"按作者 id / ORCID 取档案"这一类，不放行按姓名检索：
        姓名检索既耗配额，又正是同名污染的来源。
        """
        if not self.allow_live_hosts:
            return False
        if self.identity_live_max is not None and self.identity_live_requests >= self.identity_live_max:
            return False
        try:
            parts = urlparse(url)
        except ValueError:
            return False
        host = (parts.hostname or "").lower()
        if not any(host == h or host.endswith("." + h) for h in self.allow_live_hosts):
            return False
        path = parts.path or ""
        # OpenAlex：/authors/A1234567890 或 /authors/orcid:0000-0002-...
        if "openalex" in host:
            return bool(re.match(r"^/authors/(A\d+|orcid:\d{4}-\d{4}-\d{4}-\d{3}[\dX])/?$", path))
        # S2：/graph/v1/author/<数字id>；/author/search 不放行
        if "semanticscholar" in host:
            return bool(re.match(r"^/graph/v1/author/\d+/?$", path))
        # ORCID：/v3.0/0000-0002-..../person
        if "orcid" in host:
            return bool(re.match(r"^/v\d+(\.\d+)?/\d{4}-\d{4}-\d{4}-\d{3}[\dX]/(person|record)/?$", path))
        return False

    def _network_fallback(
        self,
        namespace: str,
        url: str,
        params: dict[str, Any] | None,
        error: Exception,
        mode: str | None = None,
    ) -> Any:
        """network 模式下请求失败：有上次的结果就顶上，没有就把原错误抛回去。"""
        mode = mode or self.mode
        if self.cache is not None and mode in ("network", "fresh"):
            stale = self.cache.read(self._cache_key(namespace, url, params), allow_stale=True)
            if stale is not None:
                self._record_stale(url, stale[1], f"网络失败：{error}")
                self.last_was_cached = True
                return stale[0]
        raise error

    def cache_report(self) -> dict[str, Any]:
        """给 run_meta / cache_usage.json 的溯源快照。"""
        return {
            "mode": self.mode,
            "scope_modes": dict(self.scope_modes),
            "live_requests": self.live_requests,
            "cache_hits": self.cache_hits,
            "stale_fallbacks": self.stale_hits,
            "cache_misses": self.cache_misses,
            "fallbacks": list(self.fallbacks),
            "host_intervals": self.interval_report(),
        }

    def get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: int | None = None,
        max_retries: int | None = None,
        scope: str | None = None,
    ) -> Any:
        """取 JSON。四种模式的差别只在这里：先读缓存还是先联网、失败要不要兜底。

        `scope` 用来走分路口径（profile = 作者档案 / 个人信息，fulltext = 论文全文）。
        没配置分路时与全局一致。
        """
        mode = self.mode_for(scope)
        cached = self._cache_hit("http", url, params, mode)
        if cached is not None:
            return cached
        try:
            response = self._request(
                "GET", url, params=params, headers=headers, max_retries=max_retries
            )
        except HttpError as exc:
            return self._network_fallback("http", url, params, exc, mode)
        data = response.json()
        self._bump("live_requests")
        if self.cache is not None and mode != "off":
            self.cache.set(self._cache_key("http", url, params), data)
        return data

    def get_text(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        max_retries: int | None = None,
        scope: str | None = None,
    ) -> str:
        """取纯文本/HTML（如 ACL Fellow 名单页）。

        名单页不提供 JSON 接口，只能抓 HTML 再解析。名单页也走同一套缓存策略：
        头衔名册一次能查几十个人的身份，网络抖动时用上次抓到的名单比整轮降级划算，
        但用过的每一次都会记进 fallbacks，报告里不会假装是这次抓的。
        """
        cached = self._cache_hit("text", url, params, self.mode_for(scope))
        if cached is not None:
            return str(cached.get("text", "") if isinstance(cached, dict) else cached)
        try:
            response = self._request(
                "GET", url, params=params, headers=headers, max_retries=max_retries
            )
        except HttpError as exc:
            stale = self._network_fallback("text", url, params, exc, self.mode_for(scope))
            return str(stale.get("text", "") if isinstance(stale, dict) else stale)
        response.encoding = response.encoding or "utf-8"
        text = response.text
        self._bump("live_requests")
        if self.cache is not None and self.mode_for(scope) != "off":
            self.cache.set(self._cache_key("text", url, params), {"text": text})
        return text

    def _bytes_hit(self, url: str, mode: str | None = None) -> tuple[bytes, str] | None:
        """PDF 字节的缓存读取。返回 None 表示"该真去下载"。

        旧版 get_bytes 一个字节都不读缓存：cache-only 模式下它照样把 160 篇
        PDF 全部联网下了一遍，模式名与实际行为不符。现在和 JSON 同一套四模式。
        """
        mode = mode or self.mode
        if self.cache is None or mode == "off":
            return None
        key = self._cache_key("pdf", url, None)
        if mode in ("prefer-cache", "cache-only"):
            hit = self.cache.read_blob(key)
            if hit is not None:
                self._bump("cache_hits")
                self.last_was_cached = True
                logger.debug("PDF 缓存命中: %s", redact_secrets(url))
                return hit[0], hit[1]
        if mode == "cache-only":
            stale = self.cache.read_blob(key, allow_stale=True)
            if stale is not None:
                self._record_stale(url, stale[2], "cache-only 模式（PDF）")
                self.last_was_cached = True
                return stale[0], stale[1]
            self._bump("cache_misses")
            raise HttpError(f"cache-only 模式下没有可用缓存的 PDF: {redact_secrets(url)}")
        return None

    def get_bytes(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        max_bytes: int = 80 * 1024 * 1024,
        deadline: float | None = None,
        on_live: Callable[[], None] | None = None,
        scope: str | None = None,
    ) -> tuple[bytes, str]:
        """流式下载并设三道硬闸：体积上限、总耗时上限、停滞检测。

        `requests` 的 timeout 只管单次 socket 读写：服务端慢速滴流（每个 TCP
        包都赶在超时之前到达）时，单次 read 永远不报错，整轮运行会被这一篇
        PDF 卡死（2026-12-16 实测卡了 25 分钟以上）。所以这里把读取放进守护线程，
        主线程按 deadline 强等：到点直接关连接、按 408 放弃这一跳。

        `on_live` 只在**真的去联网**之前调用一次：下载预算挂在这里，
        缓存命中的 PDF 不会吃掉额度（旧写法在调用前就 spend，缓存复用也会超额）。
        """
        self.last_was_cached = False
        mode = self.mode_for(scope)
        cached = self._bytes_hit(url, mode)
        if cached is not None:
            return cached
        if on_live is not None:
            on_live()
        started = time.monotonic()
        response = self._request("GET", url, headers=headers, stream=True, deadline=deadline)
        holder: dict[str, Any] = {}

        def _pull() -> None:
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
                        raise HttpError(
                            f"下载超时（{deadline:.0f}s）: {redact_secrets(url)}", status=408
                        )
                    chunks.append(chunk)
                holder["data"] = b"".join(chunks)
                holder["ctype"] = response.headers.get("Content-Type", "")
            except BaseException as exc:  # noqa: BLE001 - 异常要交回主线程判定
                holder["error"] = exc

        worker = threading.Thread(target=_pull, name="http-stream", daemon=True)
        worker.start()
        # 多等 5s 让线程有机会自己抛错（带状态码），避免把"刚好超时"误判成停滞
        worker.join(None if deadline is None else deadline + 5.0)
        if worker.is_alive():
            response.close()
            worker.join(2.0)
            raise HttpError(
                f"下载停滞，超过 {deadline:.0f}s 未收完: {redact_secrets(url)}", status=408
            )
        response.close()
        error = holder.get("error")
        if isinstance(error, HttpError):
            raise error
        if isinstance(error, BaseException):
            raise error
        data = holder.get("data", b"")
        content_type = holder.get("ctype", "")
        self._bump("live_requests")
        # 只把真正的 PDF 载荷写进缓存：落地页 HTML、错误页存进去只会污染下一轮
        if (
            data
            and self.cache is not None
            and self.mode != "off"
            and ("pdf" in content_type.lower() or data[:5] == b"%PDF-")
        ):
            try:
                self.cache.set_blob(self._cache_key("pdf", url, None), data, content_type)
            except OSError:
                logger.debug("PDF 缓存写入失败（不影响本次运行）")
        return data, content_type
