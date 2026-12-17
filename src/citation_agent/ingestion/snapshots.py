"""采集阶段的原始响应快照。请求键与原独立采集器兼容，永不包含凭据。"""

from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from ..utils.http import HttpClient, redact_keys_only, redact_secrets
from .budget import Budget, BudgetExceeded
from .clients import OPENALEX_BASE, S2_BASE


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class SnapshotClient:
    """一个目录对应一次调查。重放按原始请求尝试次数模拟检索预算，缺页即报错。"""

    def __init__(self, http: HttpClient, budget: Budget, cache: Path, replay: bool = False):
        self.http = http
        self.budget = budget
        self.cache = cache
        self.replay = replay
        self.mode = getattr(http, "mode", "network")
        self.manifest: dict[str, dict] = {}
        self.traces: list[dict] = []
        self.scope: list[dict] = []
        self.network_calls = 0
        self.stopped = ""
        index = cache.parent / "source_snapshot.json"
        self.expected = (
            {r["file"]: r["sha256"] for r in json.loads(index.read_bytes()) if "sha256" in r}
            if (replay or self.mode == "cache-only") and index.is_file()
            else {}
        )

    def _fetch(self, url, params, body, plain, record):
        query = dict(params or {})
        headers = {}
        if url.startswith(S2_BASE + "/") and os.getenv("S2_API_KEY"):
            headers["x-api-key"] = os.environ["S2_API_KEY"]
        if url.startswith(OPENALEX_BASE + "/") and os.getenv("OPENALEX_API_KEY"):
            query["api_key"] = os.environ["OPENALEX_API_KEY"]
        previous = len(record["attempts"])
        for i in range(1 + self.http.max_retries):
            self.budget.check_wall_clock()
            if self.budget.remaining("max_searches") <= 0:
                raise BudgetExceeded("检索预算耗尽")
            self.http._throttle(url)
            self.budget.spend("max_searches")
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

    def get(self, url, params=None, *, body=None, plain=False):
        if self.stopped:
            return None
        # 快照键与脱敏规则解耦：键只由原始 URL 决定，脱敏后的 URL 只用于展示与索引。
        # （2026-12-16：给 mailto 加了脱敏后，键跟着变，v6 的历史快照全部重放失败。）
        raw = requests.Request("GET", url, params=params).prepare().url
        public = redact_secrets(raw)
        key = hashlib.sha256((raw + json.dumps(body, sort_keys=True)).encode()).hexdigest()
        path = self.cache / f"{key}.json"
        if not path.is_file():
            # 兼容旧规则（只遮密钥、不遮邮箱）算出的历史快照名
            legacy = redact_keys_only(raw)
            legacy_path = self.cache / (
                hashlib.sha256((legacy + json.dumps(body, sort_keys=True)).encode()).hexdigest()
                + ".json"
            )
            if legacy_path.is_file():
                path = legacy_path
        try:
            self.budget.check_wall_clock()
            # 运行快照独立于 HTTP 缓存。显式重放只读，off 不复用旧目录的响应。
            if path.is_file() and (self.replay or self.mode != "off" or key in self.manifest):
                payload = path.read_bytes()
                if self.expected and self.expected.get(path.name) != hashlib.sha256(payload).hexdigest():
                    raise ValueError(f"原始响应与快照清单不符 {path.name}")
                record = json.loads(payload)
                # 历史快照里的 url 未遮邮箱，比较前统一脱敏，避免把"同一请求"判成不一致
                if redact_secrets(record["url"]) != public or record.get("request_body") != body:
                    raise ValueError(f"快照请求与索引不符 {path.name}")
                if key not in self.manifest:
                    self.budget.spend("max_searches", max(1, len(record["attempts"])))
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
                    elif not self.replay and record.get("error") in transient:
                        record["resumed_at"] = datetime.now(timezone.utc).isoformat()
                        self._fetch(url, params, body, plain, record)
                        save_json(path, record)
            elif self.replay:
                if self.budget.remaining("max_searches") <= 0:
                    raise BudgetExceeded("检索预算耗尽")
                raise FileNotFoundError(f"重放缺少快照 {path.name} {public}")
            elif self.mode == "cache-only":
                # A 直接调用 session，不能依赖 HttpClient 内部的断网保护。
                if key not in self.manifest:
                    self.http.cache_misses += 1
                    self.manifest[key] = {
                        "url": public, "file": path.name, "attempts": [], "error": "cache-only miss"
                    }
                return None
            else:
                record = {
                    "url": public,
                    "request_body": body,
                    "attempts": [],
                    "time": datetime.now(timezone.utc).isoformat(),
                }
                self._fetch(url, params, body, plain, record)
                save_json(path, record)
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
