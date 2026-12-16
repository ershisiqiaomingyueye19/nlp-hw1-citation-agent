"""跨运行磁盘缓存：键为参数哈希，值存 JSON，带 TTL。

落盘约定（与 paths.py 的分层一致）：
- 跨运行的 HTTP/LLM 响应放 `CACHE_ROOT`（默认 `.cache/citation_agent`），
  本次运行的重放快照另存 `outputs/<run>/cache/`，两者不混。
- 按命名空间分子目录（`http/`、`llm/`、`snapshot/`），单目录不会堆到几万个文件。
- 写入是原子的：先写 `.tmp` 再 `os.replace`，进程被杀不会留下半截 JSON。
- 提供 `stats()` / `prune()`，缓存可以按体积上限清，不用手删目录。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any


class DiskCache:
    def __init__(self, root: str | Path, ttl: int = 86400) -> None:
        self.root = Path(root)
        self.ttl = ttl
        self.root.mkdir(parents=True, exist_ok=True)
        # 命中计数：报告要区分"本次真的发了请求"和"读了旧缓存"
        self.hits = 0
        self.misses = 0

    @staticmethod
    def make_key(namespace: str, **params: Any) -> str:
        payload = json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
        return f"{namespace}-{digest}"

    def _path(self, key: str) -> Path:
        namespace = key.split("-", 1)[0] if "-" in key else "misc"
        return self.root / namespace / f"{key}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.exists():
            self.misses += 1
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        if self.ttl >= 0 and time.time() - payload.get("_cached_at", 0) > self.ttl:
            self.misses += 1
            return None
        self.hits += 1
        return payload.get("value")

    def set(self, key: str, value: Any) -> None:
        payload = {"_cached_at": time.time(), "value": value}
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        # 原子写：同目录建临时文件，写完再替换，避免并发/中断写出半截 JSON
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=path.parent, prefix=".tmp-", suffix=".json", delete=False
        ) as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            temp_name = handle.name
        os.replace(temp_name, path)

    def clear(self) -> int:
        """清空缓存，返回删除的文件数。"""
        removed = 0
        for path in self.root.rglob("*.json"):
            path.unlink(missing_ok=True)
            removed += 1
        return removed

    def stats(self) -> dict[str, Any]:
        files = list(self.root.rglob("*.json"))
        total = sum(path.stat().st_size for path in files if path.exists())
        by_ns: dict[str, int] = {}
        for path in files:
            by_ns[path.parent.name] = by_ns.get(path.parent.name, 0) + 1
        return {
            "root": str(self.root),
            "files": len(files),
            "bytes": total,
            "namespaces": dict(sorted(by_ns.items())),
            "ttl_seconds": self.ttl,
            "hits": self.hits,
            "misses": self.misses,
        }

    def prune(self, max_mb: float) -> int:
        """按最旧优先删，直到总体积低于 max_mb；返回删除文件数。"""
        limit = max_mb * 1024 * 1024
        entries = sorted(
            ((path.stat().st_mtime, path.stat().st_size, path) for path in self.root.rglob("*.json")),
            key=lambda item: item[0],
        )
        total = sum(size for _, size, _ in entries)
        removed = 0
        for _, size, path in entries:
            if total <= limit:
                break
            path.unlink(missing_ok=True)
            total -= size
            removed += 1
        return removed