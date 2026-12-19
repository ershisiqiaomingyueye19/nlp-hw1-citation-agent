"""跨运行磁盘缓存：键为参数哈希，值存 JSON，带 TTL。

落盘约定（与 paths.py 的分层一致）：
- 跨运行的 HTTP/LLM 响应放 `CACHE_ROOT`（默认 `.cache/citation_agent`），
  本次运行的重放快照另存 `outputs/<run>/cache/`，两者不混。
- 按命名空间分子目录（`http/`、`text/`、`llm/`、`snapshot/`），单目录不会堆到几万个文件。
- 写入是原子的：先写 `.tmp` 再 `os.replace`，进程被杀不会留下半截 JSON。
- 提供 `stats()` / `prune()` / `entries()` / `export_zip()`，缓存可以按体积上限清、
  按条目核对、整包带走，不用手翻目录。

**缓存里放的是此前真实抓下来的东西，不是造出来的语料。**原文与接口响应都是本机
历次联网运行时落盘的，键是请求本身，值带抓取时间。所以复用既有论文数据跑一轮，
得到的仍是基于真实下载物的一次运行，只是这一轮没有再打接口：`run_meta.json` 与
报告「运行时局限」会写清这一轮的口径、`cache_usage.json` 逐条给出用到的地址与年龄，
读到的人能分清"这批材料是哪次抓的"和"这一轮跑的是什么"。默认口径仍是 `network`
（每个请求真发，缓存只在网络失败时兜底）。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

# 四种缓存口径，名字直接对应用户口头的那几种选择：
#   network      默认。每次都真发请求，成功后回写；请求失败才读过期缓存兜底（并标记来源）。
#   prefer-cache 命中未过期缓存就不发请求（省接口配额，代价是可能拿到 TTL 内的旧响应）。
#   cache-only   一个请求都不发，只读缓存（含过期）；缺条目按"技术限制"降级，不伪造数据。
#   off          完全不用缓存：不读也不写，纯联网。
CACHE_MODES = ("network", "fresh", "prefer-cache", "cache-only", "off")

_MODE_ALIASES = {
    "": "network",
    "network": "network",
    "online": "network",
    "net": "network",
    "prefer-cache": "prefer-cache",
    "prefer": "prefer-cache",
    "cache-first": "prefer-cache",
    "cache-only": "cache-only",
    "offline": "cache-only",
    "cache": "cache-only",
    "off": "off",
    "none": "off",
    "no-cache": "off",
    # 2026-12-18：network 会复用已有快照，但报告里看不出来，"这次到底有没有
    # 重新抓"就成了口径问题。fresh = 不复用任何已有快照，全部重抓。
    "fresh": "fresh",
    "refresh": "fresh",
    "no-reuse": "fresh",
}

MODE_LABEL = {
    "network": "联网优先（失败时用缓存兜底）",
    "fresh": "全部重抓（不复用任何已有快照）",
    "prefer-cache": "缓存优先（未过期就不联网）",
    "cache-only": "仅用缓存（不新发检索请求）",
    "off": "不用缓存（纯联网）",
}

# LLM 判定侧三种口径：auto 命中缓存就用；live 每轮真调模型（论文数据仍可全走缓存）；
# cache-only 只用缓存、未命中按未核验降级（不调模型）。
LLM_MODES = ("auto", "live", "cache-only")

LLM_MODE_LABEL = {
    "auto": "命中缓存就用，未命中真调模型",
    "live": "每轮真调模型（跳过判定缓存，写入新结果）",
    "cache-only": "只用缓存，未命中按未核验降级（不调模型）",
}


def normalize_llm_mode(value: Any) -> str:
    """LLM 口径归一：auto / live / cache-only。非法值报错，不静默回退。"""
    if value is None:
        return "auto"
    text = str(value).strip().lower()
    if text in ("", "auto", "on", "network"):
        return "auto"
    if text in ("live", "always", "no-cache", "nocache"):
        return "live"
    if text in ("cache-only", "cache", "offline"):
        return "cache-only"
    raise ValueError(f"未知 LLM 判定口径: {value}（可选 {'、'.join(LLM_MODES)}）")


def normalize_mode(value: Any) -> str:
    """把用户写法归一成四种模式之一；非法值直接报错，不静默回退。"""
    if value is None:
        return "network"
    text = str(value).strip().lower()
    if text in _MODE_ALIASES:
        return _MODE_ALIASES[text]
    raise ValueError(f"未知缓存模式: {value}（可选 {'、'.join(CACHE_MODES)}）")


class DiskCache:
    def __init__(self, root: str | Path, ttl: int = 86400) -> None:
        self.root = Path(root)
        self.ttl = ttl
        self.root.mkdir(parents=True, exist_ok=True)
        # 命中计数：报告要区分"本次真的发了请求"和"读了旧缓存"
        self.hits = 0
        self.misses = 0
        self.writes = 0

    @staticmethod
    def make_key(namespace: str, **params: Any) -> str:
        payload = json.dumps(params, ensure_ascii=False, sort_keys=True, default=str)
        digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
        return f"{namespace}-{digest}"

    def _path(self, key: str) -> Path:
        namespace = key.split("-", 1)[0] if "-" in key else "misc"
        return self.root / namespace / f"{key}.json"

    def read(self, key: str, *, allow_stale: bool = False) -> tuple[Any, float] | None:
        """读一条缓存，返回 (值, 已存在多少秒)；读不到或已过期返回 None。

        `allow_stale=True` 时忽略 TTL：这是"网络挂了，用上次的结果把这一跳补上"的
        唯一入口。值是上次真实抓到的，但它不是本次抓的，调用方必须把来源标成缓存。
        """
        path = self._path(key)
        if not path.exists():
            self.misses += 1
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self.misses += 1
            return None
        age = max(0.0, time.time() - float(payload.get("_cached_at", 0) or 0))
        if not allow_stale and self.ttl >= 0 and age > self.ttl:
            self.misses += 1
            return None
        self.hits += 1
        return payload.get("value"), age

    def get(self, key: str) -> Any | None:
        """只要值、不要年龄，且只认未过期条目（LLM 等调用方沿用的旧接口）。"""
        entry = self.read(key)
        return None if entry is None else entry[0]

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
        self.writes += 1

    # ---- 二进制条目（PDF） ------------------------------------------------
    # PDF 不适合塞进 JSON（base64 会涨 33%），所以同一份缓存里二进制单独落
    # `<key>.bin`，旁边仍放 `<key>.json` 记 TTL 与 Content-Type。
    # 这样 `cache --list` 仍能看到条目，清理/打包也还是"翻普通文件"。
    def _blob_path(self, key: str) -> Path:
        namespace = key.split("-", 1)[0] if "-" in key else "misc"
        return self.root / namespace / f"{key}.bin"

    def read_blob(
        self, key: str, *, allow_stale: bool = False
    ) -> tuple[bytes, str, float] | None:
        """读二进制条目，返回 (内容, Content-Type, 已存在多少秒)。"""
        meta_path = self._path(key)
        blob_path = self._blob_path(key)
        if not (meta_path.exists() and blob_path.exists()):
            self.misses += 1
            return None
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            self.misses += 1
            return None
        age = max(0.0, time.time() - float(meta.get("_cached_at", 0) or 0))
        if not allow_stale and self.ttl >= 0 and age > self.ttl:
            self.misses += 1
            return None
        try:
            data = blob_path.read_bytes()
        except OSError:
            self.misses += 1
            return None
        self.hits += 1
        value = meta.get("value") or {}
        return data, str(value.get("content_type", "") or ""), age

    def set_blob(self, key: str, data: bytes, content_type: str = "") -> None:
        meta_path = self._path(key)
        blob_path = self._blob_path(key)
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "wb", dir=blob_path.parent, prefix=".tmp-", suffix=".bin", delete=False
        ) as handle:
            handle.write(data)
            temp_blob = handle.name
        os.replace(temp_blob, blob_path)
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=meta_path.parent, prefix=".tmp-", suffix=".json", delete=False
        ) as handle:
            json.dump(
                {
                    "_cached_at": time.time(),
                    "value": {"content_type": content_type, "size": len(data)},
                },
                handle,
                ensure_ascii=False,
                indent=2,
            )
            temp_meta = handle.name
        os.replace(temp_meta, meta_path)
        self.writes += 1

    def clear(self) -> int:
        """清空缓存，返回删除的文件数。"""
        removed = 0
        for pattern in ("*.json", "*.bin"):
            for path in self.root.rglob(pattern):
                path.unlink(missing_ok=True)
                removed += 1
        return removed

    def stats(self) -> dict[str, Any]:
        files = list(self._all_files())
        total = sum(path.stat().st_size for path in files if path.exists())
        by_ns: dict[str, int] = {}
        for path in files:
            if path.suffix.lower() == ".json" and path.with_suffix(".bin").exists():
                continue  # 二进制条目的元数据不单独计数，一份 PDF 只算一条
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

    def _all_files(self) -> list[Path]:
        return [path for pattern in ("*.json", "*.bin") for path in self.root.rglob(pattern)]

    def prune(self, max_mb: float) -> int:
        """按最旧优先删，直到总体积低于 max_mb；返回删除文件数。"""
        limit = max_mb * 1024 * 1024
        entries = sorted(
            ((path.stat().st_mtime, path.stat().st_size, path) for path in self._all_files()),
            key=lambda item: item[0],
        )
        total = sum(size for _, size, _ in entries)
        removed = 0
        for _, size, path in entries:
            if total <= limit:
                break
            path.unlink(missing_ok=True)
            # 二进制条目成对存在：删了 bin 就必须清掉同名元数据，反之亦然
            if path.suffix.lower() == ".bin":
                path.with_suffix(".json").unlink(missing_ok=True)
            else:
                path.with_suffix(".bin").unlink(missing_ok=True)
            total -= size
            removed += 1
        return removed

    def entries(self, limit: int | None = None, namespace: str | None = None) -> list[dict[str, Any]]:
        """按"离现在最近的排前面"列出条目，给 `cache --list` 用。

        缓存是普通 JSON 文件，本来就该能被人翻、被人删；这里只是把文件系统的
        事实整理成一张表，不额外维护索引文件——索引会和真实目录不一致。
        """
        rows: list[dict[str, Any]] = []
        for path in self.root.rglob("*.json"):
            if namespace and path.parent.name != namespace:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            blob = path.with_suffix(".bin")
            size = stat.st_size + (blob.stat().st_size if blob.exists() else 0)
            rows.append(
                {
                    "key": path.stem,
                    "namespace": path.parent.name,
                    "bytes": size,
                    "age_hours": round((time.time() - stat.st_mtime) / 3600, 1),
                    "expired": self.ttl >= 0 and (time.time() - stat.st_mtime) > self.ttl,
                }
            )
        rows.sort(key=lambda row: row["age_hours"])
        return rows[:limit] if limit else rows

    def export_zip(self, target: str | Path) -> Path:
        """把整个缓存目录打包带走/归档；返回 zip 路径。

        论文缓存和 HTTP 响应都是普通文件，演示带走、换机复查、清理前备份都靠它，
        不需要任何隐藏索引。
        """
        dest = Path(target)
        if dest.is_dir():
            dest = dest / f"citation_cache_{time.strftime('%Y%m%d-%H%M%S')}.zip"
        dest.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            for path in self._all_files():
                bundle.write(path, path.relative_to(self.root).as_posix())
        return dest