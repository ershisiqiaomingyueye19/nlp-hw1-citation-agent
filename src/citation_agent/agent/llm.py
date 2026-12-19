"""统一 LLM 客户端（OpenAI 兼容接口）。

复用 HttpClient 的 DiskCache 做请求级缓存：同参数复跑近乎瞬时。
带指数退避重试：429/5xx 自动退避重试，不掀掉整个 run。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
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
        bypass_cache: bool = False,
        max_inflight: int = 2,
        min_interval: float = 0.5,
        inflight_ceiling: int = 3,
        cooldown_cap: float = 20.0,
        max_requests_per_minute: float | None = None,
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
        # 每轮真调口径：跳过缓存读，但仍然回写——这样"这次确实调了模型"可核对，
        # 下一轮 auto 又能直接用上这批结果。
        self.bypass_cache = bool(bypass_cache)
        # 本次进程内的缓存命中/真实调用计数（报告与 run_meta 用）
        self.cache_hits = 0
        self.live_calls = 0
        # 最近一次 chat_json 是否命中缓存：供判定阶段写进证据级 provenance
        self.last_cache_hit = False
        # 判定阶段会多线程同时调用本客户端：计数与 last_cache_hit 都要原子更新，
        # 否则报告里的"真实调用 N 次"会少记，provenance 也会被别的线程改掉。
        # （要精确到某一次调用时用 chat_json_meta，不依赖这个共享标志。）
        self._counter_lock = threading.Lock()
        # 端点对"同时打进来的请求数"和"每分钟总量"都敏感：实测 3 路齐发立刻 429，
        # 短突发里 2 路齐发也会撞墙，撞完所有档位的稳态都是 ~12–13 次/分钟。
        # 这说明它本质是按分钟计的配额，堆线程没有意义，只能按配额发。
        # 所以客户端做三件事（只改调度，不改任何一次判定的输入输出）：
        #   1) 相邻两次请求的"起跑时刻"至少隔 min_interval；给了 max_requests_per_minute
        #      就按 60/rpm 折算（默认 12 次/分钟 → 5s 一次），从不靠撞墙去试配额
        #   2) 在飞请求数不超过 _inflight_cap（初值 max_inflight，成功后最多抬到 ceiling）
        #   3) 一旦 429，全体共享一个冷却窗口（不用每个线程各睡各的 60s），把撞墙那档
        #      记成天花板并降一档，之后不再越过去
        self.max_inflight = max(1, int(max_inflight))
        self.min_interval = max(0.0, float(min_interval))
        if max_requests_per_minute and max_requests_per_minute > 0:
            self.min_interval = max(self.min_interval, 60.0 / float(max_requests_per_minute))
        # 配置折算出来的间隔是地板：撞过 429 只能往上加，不能反过来比它更密。
        self._base_interval = self.min_interval
        self.inflight_ceiling = max(self.max_inflight, int(inflight_ceiling))
        self.cooldown_cap = float(cooldown_cap)
        self._pace_lock = threading.Lock()
        self._next_start = 0.0
        self._cooldown_until = 0.0
        self._gate = threading.Condition()
        self._inflight = 0
        self._inflight_cap = self.max_inflight
        self._cap_wall = self.inflight_ceiling
        self._ok_streak = 0
        # 429 累计次数与当前并发/间隔（写进 run_meta，便于核对"有没有真的限速"）
        self.throttled = 0

    @property
    def available(self) -> bool:
        return bool(self.api_key and self.base_url and self.model)

    # ------------------------------------------------------------ 并发节流
    def _enter(self) -> None:
        """等到"该我发请求"了才返回：先过全局起跑间隔与冷却窗口，再占一个在飞名额。"""
        while True:
            with self._pace_lock:
                now = time.monotonic()
                wait = max(self._next_start - now, self._cooldown_until - now)
                if wait <= 0:
                    self._next_start = now + self.min_interval
                    break
            time.sleep(min(wait, 0.5))
        with self._gate:
            while self._inflight >= self._inflight_cap:
                self._gate.wait(0.5)
            self._inflight += 1

    def _exit(self) -> None:
        with self._gate:
            self._inflight -= 1
            self._gate.notify()

    def _on_ok(self) -> None:
        """连续成功后把并发抬一级（上限 _cap_wall）；失败会清零计数，所以只在确实稳的时候抬。"""
        with self._gate:
            self._ok_streak += 1
            if self._ok_streak >= 20 and self._inflight_cap < self._cap_wall:
                self._inflight_cap += 1
                self._ok_streak = 0
                self._gate.notify_all()

    def _on_throttled(self, retry_after: float | None) -> float:
        """429/限流：设一个全体共享的冷却窗口，并把并发与间隔各收一档。返回冷却秒数。

        同时把这轮"撞过墙的那档并发"记成天花板：之后即使连续成功也不再往上抬，
        否则会陷入"抬到 3 → 429 → 降回 2 → 20 次成功再抬到 3 → 又 429"的振荡，
        每次振荡白丢一个冷却窗口（实测 20s/次）。
        """
        with self._pace_lock:
            now = time.monotonic()
            cool = retry_after if retry_after and retry_after > 0 else self.backoff_base * 2
            cool = min(max(cool, 2.0), self.cooldown_cap)
            self._cooldown_until = max(self._cooldown_until, now + cool)
            # 间隔放大，且不得低于配置折算出的下限：旧写法封顶 5s，
            # 配置 11 次/分钟（5.45s）时一次 429 反而把节奏提密到 5.0s。
            self.min_interval = max(
                self._base_interval, min(self.cooldown_cap, self.min_interval * 2.0)
            )
        with self._gate:
            self._ok_streak = 0
            if self._inflight_cap > 1:
                self._inflight_cap -= 1
            self._cap_wall = min(self._cap_wall, max(1, self._inflight_cap))
        with self._counter_lock:
            self.throttled += 1
        return cool

    def pacing_state(self) -> dict[str, float]:
        """当前限速状态，供 run_meta 记录（跑完能看出有没有被端点压过速）。"""
        return {
            "inflight_cap": self._inflight_cap,
            "inflight_wall": self._cap_wall,
            "min_interval": round(self.min_interval, 2),
            "throttled": self.throttled,
        }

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
        return self.chat_json_meta(
            system, user, use_cache=use_cache, skip_budget=skip_budget
        )[0]

    def chat_json_meta(
        self,
        system: str,
        user: str,
        *,
        use_cache: bool = True,
        skip_budget: bool = False,
    ) -> tuple[dict[str, Any], bool]:
        """返回 (判定结果, 是否命中缓存)。

        并发判定时"这一次到底走没走网络"只能由调用方从返回值拿：
        共享的 last_cache_hit 会被其它线程覆盖，写成 provenance 就成了假话。
        """
        if not self.available:
            raise LLMError("LLM 未配置（需要 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）")

        with self._counter_lock:
            self.last_cache_hit = False
        # 缓存命中：不消耗预算
        cache_key = self._cache_key(system, user)
        if use_cache and not self.bypass_cache:
            cached = self._cached_get(cache_key)
            if cached is not None:
                logger.debug("LLM 缓存命中")
                with self._counter_lock:
                    self.cache_hits += 1
                    self.last_cache_hit = True
                return cached, True
        if self.cache_only:
            raise LLMError("cache-only 模式：这条判定没有缓存可用，按未核验处理，不联网兜补")

        if not skip_budget and self.budget_spend is not None:
            self.budget_spend("max_llm_calls", 1)

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                self._enter()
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
                finally:
                    self._exit()
                if response.status_code >= 400:
                    # 429/5xx 可重试；其他 4xx 不重试
                    if response.status_code in (429, 500, 502, 503, 504) and attempt < self.max_retries:
                        retry_after = response.headers.get("Retry-After")
                        ra = float(retry_after) if retry_after and retry_after.isdigit() else None
                        cool = self._on_throttled(ra)
                        logger.warning(
                            "LLM HTTP %s，全局冷却 %.1fs（并发降到 %d）后重试（%d/%d）",
                            response.status_code,
                            cool,
                            self._inflight_cap,
                            attempt + 1,
                            self.max_retries,
                        )
                        last_error = LLMError(f"LLM HTTP {response.status_code}: {response.text[:300]}")
                        continue
                    raise LLMError(f"LLM HTTP {response.status_code}: {response.text[:500]}")

                with self._counter_lock:
                    self.live_calls += 1
                    self.last_cache_hit = False
                payload = response.json()
                content = payload["choices"][0]["message"]["content"]
                result = json.loads(content)
                self._on_ok()
                if use_cache:
                    self._cached_set(cache_key, result)
                return result, False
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
