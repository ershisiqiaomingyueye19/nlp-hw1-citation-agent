"""采集阶段的原始响应快照。请求键与原独立采集器兼容，永不包含凭据。"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from ..utils.http import HttpClient, redact_keys_only, redact_secrets
from .budget import Budget, BudgetExceeded, spend_call
from .clients import OPENALEX_BASE, S2_BASE

logger = logging.getLogger(__name__)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class SnapshotClient:
    """一个目录对应一次调查。重放按原始请求尝试次数模拟检索预算，缺页即报错。"""

    def __init__(
        self,
        http: HttpClient,
        budget: Budget,
        cache: Path,
        replay: bool = False,
        shared: Path | None = None,
    ):
        self.http = http
        self.budget = budget
        self.cache = cache
        # 跨轮共享的快照库（默认 data/snapshots）：本轮抓到的原始响应也写一份进去，
        # 下一次 --cache-mode cache-only 才有东西可读。只放本轮目录的话，
        # "仅用缓存"就变成"这次一定没数据"，旧实现则是靠偷偷联网把窟窿盖住。
        self.shared = shared
        self.replay = replay
        self.manifest: dict[str, dict] = {}
        self.traces: list[dict] = []
        self.scope: list[dict] = []
        self.network_calls = 0
        # 溯源三分账：真正发出去的请求、复用旧快照、按口径不发请求的缺失。
        # 之前只有 network_calls，cache-only 轮里偷偷补的请求在报告里看不见。
        self.live_fetches = 0
        self.reused = 0
        self.misses = 0
        self.stopped = ""
        # 仅身份核验可联网的域名白名单：cache-only 一律不联网的原则不变，
        # 只允许"作者档案"这一路在指定轮次补一次，补完即入共享快照库。
        self.allow_live_hosts: set[str] = set()
        self.identity_live_calls = 0
        index = cache.parent / "source_snapshot.json"
        self.expected = (
            {r["file"]: r["sha256"] for r in json.loads(index.read_bytes()) if "sha256" in r}
            if replay and index.is_file()
            else {}
        )

    def _mode(self, scope: str | None = None) -> str:
        """快照层跟随 HTTP 层的分路口径：profile=个人信息，fulltext=论文全文。"""
        mode_for = getattr(self.http, "mode_for", None)
        if callable(mode_for):
            return mode_for(scope)
        return getattr(self.http, "mode", "network")

    def _live_allowed(self, url: str) -> bool:
        """cache-only 下按白名单放行（目前只给"按作者 id 取档案"这一路）。

        判断交给 HttpClient 的同一套规则，避免两处口径不一致：
        快照层放行、HTTP 层不放行，就会出现"记了账却没发出去"。
        """
        if not self.allow_live_hosts:
            return False
        checker = getattr(self.http, "_live_ok", None)
        if callable(checker):
            return bool(checker(url))
        try:
            host = (urlparse(url).hostname or "").lower()
        except ValueError:
            return False
        return any(host == h or host.endswith("." + h) for h in self.allow_live_hosts)

    def _fetch(self, url, params, body, plain, record):
        query = dict(params or {})
        headers = {}
        if url.startswith(S2_BASE + "/") and os.getenv("S2_API_KEY"):
            headers["x-api-key"] = os.environ["S2_API_KEY"]
        if url.startswith(OPENALEX_BASE + "/") and os.getenv("OPENALEX_API_KEY"):
            query["api_key"] = os.environ["OPENALEX_API_KEY"]
        previous = len(record["attempts"])
        self.live_fetches += 1
        for i in range(1 + self.http.max_retries):
            self.budget.check_wall_clock()
            if self.budget.remaining("max_searches") <= 0:
                raise BudgetExceeded("检索预算耗尽")
            self.http._throttle(url)
            spend_call(self.budget, self.http, "max_searches")
            self.network_calls += 1
            delay = self.http.backoff_base ** (i + 1)
            wall = self.budget.limits.get("max_wall_seconds")
            remaining = wall - self.budget.elapsed_seconds() if wall else float("inf")
            try:
                response = self.http.session.request(
                    "GET" if body is None else "POST",
                    url,
                    params=query,
                    json=body,
                    headers=headers,
                    timeout=max(0.01, min(self.http.timeout, remaining)),
                )
                code = response.status_code
                record["attempts"].append(code)
                if code == 200:
                    record["data"] = response.content.decode("utf-8-sig") if plain else response.json()
                    record.pop("error", None)
                    return
                record["error"] = f"HTTP {code}"
                if code not in {429, 500, 502, 503, 504}:
                    break
                if code == 429:
                    delay = max(delay, 5 * 2**i)
                wait = response.headers.get("Retry-After", "")
                if wait.isdigit():
                    delay = max(delay, int(wait))
            except (requests.RequestException, ValueError) as exc:
                record["error"] = type(exc).__name__
                if len(record["attempts"]) == previous + i:
                    record["attempts"].append(record["error"])
            if i < self.http.max_retries and delay < remaining and self.budget.remaining("max_searches"):
                time.sleep(delay)
            else:
                break

    def _save(self, key: str, path: Path, record: dict) -> None:
        """本轮目录留一份（重放要用），共享库也留一份（下一轮 --cache-mode cache-only 才读得到）。"""
        save_json(path, record)
        if self.shared is not None and self._mode() != "off":
            shared_path = self.shared / f"{key}.json"
            if shared_path != path:
                save_json(shared_path, record)

    def get(self, url, params=None, *, body=None, plain=False, scope=None):
        if self.stopped:
            return None
        # 快照键与脱敏规则解耦：键只由原始 URL 决定，脱敏后的 URL 只用于展示与索引。
        # （2026-12-16：给 mailto 加了脱敏后，键跟着变，v6 的历史快照全部重放失败。）
        raw = requests.Request("GET", url, params=params).prepare().url
        public = redact_secrets(raw)
        key = hashlib.sha256((raw + json.dumps(body, sort_keys=True)).encode()).hexdigest()
        # 候选位置：本轮目录 → 共享库；各自再兼容旧脱敏规则算出的历史文件名
        legacy_key = hashlib.sha256(
            (redact_keys_only(raw) + json.dumps(body, sort_keys=True)).encode()
        ).hexdigest()
        roots = [self.cache] + ([self.shared] if self.shared is not None else [])
        path = self.cache / f"{key}.json"
        found = None
        mode = self._mode(scope)
        # 只有 prefer-cache / cache-only 才"先吃旧快照"；network 一律先发请求，
        # 真失败才回落到旧快照（2026-12-20：原来 network 也复用快照，于是"联网优先"
        # 的轮次整段召回都读的是上一轮响应，报告却写着联网，口径是假的）。
        # fresh / off：不复用任何已有快照。
        if mode not in {"off", "fresh"}:
            for root in roots:
                for name in (f"{key}.json", f"{legacy_key}.json"):
                    candidate = root / name
                    if candidate.is_file():
                        found = candidate
                        break
                if found is not None:
                    break
        if found is not None:
            path = found
        try:
            self.budget.check_wall_clock()
            # 重放（--replay）本来就是"只读快照、一个请求都不发"，不受联网口径影响。
            if found is not None and (self.replay or mode in {"prefer-cache", "cache-only"}):
                self.reused += 1
                payload = path.read_bytes()
                if self.expected and self.expected.get(path.name) != hashlib.sha256(payload).hexdigest():
                    raise ValueError(f"原始响应与快照清单不符 {path.name}")
                record = json.loads(payload)
                # 历史快照里的 url 未遮邮箱，比较前统一脱敏，避免把"同一请求"判成不一致
                if redact_secrets(record["url"]) != public or record.get("request_body") != body:
                    raise ValueError(f"快照请求与索引不符 {path.name}")
                if key not in self.manifest:
                    spend_call(self.budget, self.http, "max_searches", max(1, len(record["attempts"])))
                    transient = {
                        "HTTP 429",
                        "HTTP 500",
                        "HTTP 502",
                        "HTTP 503",
                        "HTTP 504",
                        "ConnectionError",
                        "Timeout",
                        "ReadTimeout",
                        "ConnectTimeout",
                    }
                    # 只有"联网优先/完全不用缓存"这两种口径才允许补请求。
                    # 之前这里不看口径：cache-only 轮里旧快照是一次 429 就照样补发请求，
                    # 既把"本轮不联网"变成假话，又白等重试退避（实测 59 次退避吞掉 138 秒）。
                    refetch_allowed = self._mode(scope) in {"network", "off", "fresh"}
                    if not self.replay and refetch_allowed and record.get("error") in transient:
                        record["resumed_at"] = datetime.now(timezone.utc).isoformat()
                        self._fetch(url, params, body, plain, record)
                        self._save(key, path, record)
            elif self.replay:
                if self.budget.remaining("max_searches") <= 0:
                    raise BudgetExceeded("检索预算耗尽")
                raise FileNotFoundError(f"重放缺少快照 {path.name} {public}")
            elif self._mode(scope) == "cache-only" and self._live_allowed(url):
                # 只有配置里显式放行（本轮为身份核验）才走这里：照样记账、照样写快照，
                # 下一轮 cache-only 直接复用，不会反复消耗接口。
                # 额度只在这里扣：命中缓存的身份查询仍记 free，真正发出去的才花配额，
                # 否则缓存复用的次数会把额度耗在没联网的调用上，覆盖率被压成缓存水位。
                if self.budget.remaining("max_identity_calls") <= 0:
                    self.misses += 1
                    logger.info("身份补查额度已用尽，按取不到处理 %s", public[:120])
                    return None
                self.budget.spend("max_identity_calls", 1)
                self.identity_live_calls += 1
                logger.info("cache-only＋身份补查：%s", public[:120])
                record = {
                    "url": public,
                    "request_body": body,
                    "attempts": [],
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                self._fetch(url, params, body, plain, record)
                self._save(key, path, record)
            elif self._mode(scope) == "cache-only":
                # 仅用缓存口径：没有快照就按"取不到"记一次缺失，不偷偷联网补齐
                self.misses += 1
                # 逐条 INFO 会在几百个 URL 上刷满日志；前 20 条给人看，之后进 debug。
                # misses 计数照旧，报告里能数出"这一轮有多少请求因无快照而收口"。
                (logger.info if self.misses <= 20 else logger.debug)(
                    "cache-only：没有可用快照，按取不到处理 %s", public[:120]
                )
                return None
            else:
                record = {
                    "url": public,
                    "request_body": body,
                    "attempts": [],
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                self._fetch(url, params, body, plain, record)
                # 联网优先口径：这次确实发了请求；只有真失败（429／超时／连不上）
                # 才回落到上一轮同一请求的快照，并留痕，报告里能数出"多少条是兜底来的"。
                if mode == "network" and record.get("error") and found is not None:
                    stale = json.loads(found.read_bytes())
                    if redact_secrets(stale.get("url", "")) == public and stale.get("data") is not None:
                        stale["fallback_from"] = "stale_snapshot"
                        stale["live_error"] = record.get("error")
                        record = stale
                        path = found
                        self.reused += 1
                        logger.info(
                            "联网失败，回落到旧快照 %s（%s）", public[:100], record.get("live_error")
                        )
                    else:
                        self._save(key, path, record)
                else:
                    self._save(key, path, record)
        except BudgetExceeded as exc:
            self.stopped = str(exc)
            return None
        self.manifest[key] = {k: v for k, v in record.items() if k != "data"}
        self.manifest[key].update(file=path.name, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        return record.get("data")

    def pages(self, source, url, params, options, label):
        size = int(options.get("page_size", 100))
        # 本项目每次只查少数作者和代表作，普通页码即可覆盖，游标翻页须另配密钥。
        cursor = 1 if source == "OA" else 0
        seen = set()
        trace = {"query": label, "source": source, "pages": 0, "records": 0}
        self.traces.append(trace)
        for _ in range(int(options.get("max_pages", 20))):
            if cursor in seen:
                trace.update(stop="repeated_cursor", cursor=cursor)
                return
            seen.add(cursor)
            paging = (
                {"page": cursor, "per_page": size} if source == "OA" else {"offset": cursor, "limit": size}
            )
            page = self.get(url, {**params, **paging})
            rows = (page or {}).get("results" if source == "OA" else "data")
            if not isinstance(rows, list):
                trace.update(stop="budget" if self.stopped else "request_failed", cursor=cursor)
                return
            trace["pages"] += 1
            trace["records"] += len(rows)
            yield from rows
            if source == "OA":
                count = (page.get("meta") or {}).get("count")
                trace["total"] = count
                more = trace["records"] < count if count is not None else len(rows) >= size
                cursor = cursor + 1 if more else None
            else:
                cursor = page.get("next")
            if source == "OA" and not rows and cursor is not None:
                trace.update(stop="unexpected_empty_page", cursor=cursor - 1)
                return
            if not rows or cursor is None:
                trace["stop"] = "end"
                return
        trace.update(stop="page_cap", cursor=cursor)
