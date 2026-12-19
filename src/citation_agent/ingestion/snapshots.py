"""采集阶段的原始响应快照。请求键与原独立采集器兼容，永不包含凭据。"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..utils.http import HttpClient, redact_keys_only, redact_secrets
from .budget import Budget, BudgetExceeded, spend_call
from .clients import OPENALEX_BASE, S2_BASE, oa_params

logger = logging.getLogger(__name__)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _business_url(url: str) -> str:
    """只移除 OpenAlex 的传输参数，保留业务参数的编码、顺序及重复项。"""
    if not url.startswith(OPENALEX_BASE + "/"):
        return url
    base, _, query = url.partition("?")
    fields = [p for p in query.split("&") if p.partition("=")[0].lower() not in {"mailto", "api_key"}]
    return base + ("?" + "&".join(fields) if any(fields) else "")


def _key(url: str, body: Any) -> str:
    return hashlib.sha256((url + json.dumps(body, sort_keys=True)).encode()).hexdigest()


class SnapshotClient:
    """一个目录对应一次调查。重放按原始请求尝试次数模拟检索预算，缺页即报错。"""

    def __init__(
        self,
        http: HttpClient,
        budget: Budget,
        cache: Path,
        replay: bool = False,
        shared: Path | None = None,
        output_cache: Path | None = None,
    ):
        self.http = http
        self.budget = budget
        self.cache = cache
        self.output_cache = output_cache or cache
        # 跨轮共享的快照库（默认 data/snapshots）：本轮抓到的原始响应也写一份进去，
        # 下一次 --cache-mode cache-only 才有东西可读。只放本轮目录的话，
        # "仅用缓存"就变成"这次一定没数据"，旧实现则是靠偷偷联网把窟窿盖住。
        self.shared = shared
        self.replay = replay
        self.mode = getattr(http, "mode", "network")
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
        # 旧轮次的批量补查只覆盖通过主题门的候选。沿用请求范围，不复用任何消歧结论。
        scope = cache.parent / "scope.json"
        self.enrichment_plan = "orcid_work"
        if replay and scope.is_file():
            self.enrichment_plan = json.loads(scope.read_bytes()).get("enrichment_plan", "topic_gate")
        # 仅身份核验可联网的域名白名单：cache-only 一律不联网的原则不变，
        # 只允许"作者档案"这一路在指定轮次补一次，补完即入共享快照库。
        self.allow_live_hosts: set[str] = set()
        self.identity_live_calls = 0
        index = cache.parent / "source_snapshot.json"
        self.expected = {}
        self.indexed_names = {}
        self.recorded_misses = set()
        if (replay or self.mode == "cache-only") and index.is_file():
            for entry in json.loads(index.read_bytes()):
                name = entry["file"]
                if not re.fullmatch(r"[a-f0-9]{64}\.json", name):
                    raise ValueError("快照文件名不合法")
                if "sha256" in entry:
                    self.expected[name] = entry["sha256"]
                    # 旧版把邮箱或密钥算进文件名。用清单里的业务请求找回原件，仍校验内容哈希。
                    url = entry["url"]
                    if url.startswith(OPENALEX_BASE + "/"):
                        self.indexed_names[_key(_business_url(url), entry.get("request_body"))] = name
                elif entry.get("error") == "cache-only miss":
                    self.recorded_misses.add(name)

    def _live_allowed(self, url: str) -> bool:
        """cache-only 下按白名单放行（目前只给"按作者 id 取档案"这一路）。

        判断交给 HttpClient 的同一套规则，避免两处口径不一致：
        快照层放行、HTTP 层不放行，就会出现"记了账却没发出去"。
        """
        checker = getattr(self.http, "_live_ok", None)
        return bool(self.allow_live_hosts and callable(checker) and checker(url))

    def _fetch(self, url, params, body, plain, record):
        query = dict(params or {})
        headers = {}
        if url.startswith(S2_BASE + "/") and os.getenv("S2_API_KEY"):
            headers["x-api-key"] = os.environ["S2_API_KEY"]
        if url.startswith(OPENALEX_BASE + "/"):
            query = oa_params(query)
        previous = len(record["attempts"])
        self.live_fetches += 1
        for i in range(1 + self.http.max_retries):
            self.budget.check_wall_clock()
            if self.mode != "cache-only" and self.budget.remaining("max_searches") <= 0:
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
        if self.shared is not None and self.mode != "off":
            shared_path = self.shared / f"{key}.json"
            if shared_path != path:
                save_json(shared_path, record)

    def _miss(self, key, path, public, body):
        if key not in self.manifest:
            self.misses += 1
            if not self.replay:
                self.http.cache_misses += 1
            logger.info("cache-only：没有可用快照，按取不到处理 %s", public[:120])
            self.manifest[key] = {
                "url": public, "request_body": body, "file": path.name,
                "attempts": [], "error": "cache-only miss",
            }

    def get(self, url, params=None, *, body=None, plain=False):
        if self.stopped:
            return None
        raw = requests.Request("GET", url, params=params).prepare().url
        business = _business_url(raw)
        public = redact_secrets(business)
        key = _key(business, body)
        # 兼容未附清单的历史快照：原始 URL 键和仅遮密钥的旧键。
        names = [f"{key}.json", f"{_key(raw, body)}.json", f"{_key(redact_keys_only(raw), body)}.json"]
        if key in self.indexed_names:
            names.insert(0, self.indexed_names[key])
        # 显式重放只认指定轮次。off 不读旧缓存，同一轮已记录的响应仍可复用。
        roots = []
        if self.replay or self.mode not in {"off", "fresh"} or key in self.manifest:
            roots.append(self.cache)
        if not self.replay and self.shared is not None and self.mode not in {"off", "fresh"}:
            roots.append(self.shared)
        path = self.output_cache / f"{key}.json"
        found = next(
            (root / name for root in roots for name in dict.fromkeys(names)
             if (root / name).is_file()),
            None,
        )
        try:
            self.budget.check_wall_clock()
            if self.replay and path.name in self.recorded_misses:
                self._miss(key, path, public, body)
                return None
            if found is not None:
                self.reused += 1
                path = self.output_cache / found.name
                payload = found.read_bytes()
                if self.expected and self.expected.get(path.name) != hashlib.sha256(payload).hexdigest():
                    raise ValueError(f"原始响应与快照清单不符 {path.name}")
                record = json.loads(payload)
                if redact_secrets(_business_url(record["url"])) != public or record.get("request_body") != body:
                    raise ValueError(f"快照请求与索引不符 {path.name}")
                record["url"] = public
                if found != path:
                    # 共享缓存只作本轮输入；归档原始字节，避免依赖共享库后续状态。
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(payload)
                if key not in self.manifest:
                    # 重放按历史请求次数模拟预算，普通仅缓存命中按缓存免费记账。
                    attempts = max(1, len(record["attempts"]))
                    if self.replay:
                        self.budget.spend("max_searches", attempts)
                    else:
                        spend_call(self.budget, self.http, "max_searches", attempts)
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
                    if not self.replay and self.mode == "cache-only":
                        self.http.cache_hits += 1
                    if not self.replay and self.mode == "network" and record.get("error") in transient:
                        record["resumed_at"] = datetime.now(timezone.utc).isoformat()
                        self._fetch(url, params, body, plain, record)
                        self._save(key, path, record)
            elif self.replay:
                if self.budget.remaining("max_searches") <= 0:
                    raise BudgetExceeded("检索预算耗尽")
                raise FileNotFoundError(f"重放缺少快照 {path.name} {public}")
            elif self.mode == "cache-only" and not self._live_allowed(url):
                self._miss(key, path, public, body)
                return None
            else:
                if self.mode == "cache-only":
                    # 显式身份补查只允许按 ID 取档案。缓存命中不占用补查额度。
                    if self.budget.remaining("max_identity_calls") <= 0:
                        self._miss(key, path, public, body)
                        return None
                    self.budget.spend("max_identity_calls")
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
