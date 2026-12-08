"""简单磁盘缓存：键为参数哈希，值存 JSON，带 TTL。"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


class DiskCache:
    def __init__(self, root: str | Path, ttl: int = 86400) -> None:
        self.root = Path(root)
        self.ttl = ttl
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def make_key(namespace: str, **params: Any) -> str:
        payload = json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
        return f"{namespace}-{digest}"

    def _path(self, key: str) -> Path:
        return self.root / f"{key}.json"

    def get(self, key: str) -> Any | None:
        path = self._path(key)
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        if self.ttl >= 0 and time.time() - payload.get("_cached_at", 0) > self.ttl:
            return None
        return payload.get("value")

    def set(self, key: str, value: Any) -> None:
        payload = {"_cached_at": time.time(), "value": value}
        self._path(key).write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def clear(self) -> None:
        for path in self.root.glob("*.json"):
            path.unlink(missing_ok=True)
