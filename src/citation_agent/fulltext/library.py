"""全文库：把 `data/fulltext` 从"一堆文件"变成可查、可清、可复用的收藏。

目录约定：

```
data/fulltext/
  <source_id>.pdf           下载到的原文
  <source_id>.xml           GROBID TEI（有就优先用）
  <source_id>.tei.json      TEI 的出身记录：由哪份内容指纹的 PDF 转出
  meta/<source_id>.json     这一篇的元数据：标题、年份、DOI、来源、首次下载、最近使用
  parsed/p-*.json           解析结果缓存（句子、参考文献锚点、页码）
  attempts.jsonl            逐来源取全文轨迹（原有）
```

为什么用"每篇一份 sidecar"而不是一个大索引：抓取是多线程的，一个大 index.json
要么加锁重写、要么会被并发写坏；每篇一份小文件天然原子，删一篇就是删几个文件，
坏一份也只影响一篇。要"看总账"时扫一遍目录即可，扫描在命令里做，不在运行热路径上。

**这一层只描述与清理，不参与判定**：判不判、算不算证据，仍然只由正文与引用语境决定。
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlsplit

from ..schemas import CitationSource
from . import parsecache

META_DIR = "meta"
PARSED_DIR = "parsed"
RESERVED = {META_DIR, PARSED_DIR}
SUFFIXES = (".pdf", ".xml", ".tei.json")


def _meta_dir(download_dir: str | Path) -> Path:
    target = Path(download_dir) / META_DIR
    target.mkdir(parents=True, exist_ok=True)
    return target


def meta_path(download_dir: str | Path, source_id: str) -> Path:
    return Path(download_dir) / META_DIR / f"{source_id}.json"


def load_meta(download_dir: str | Path, source_id: str) -> dict[str, Any]:
    try:
        payload = json.loads(meta_path(download_dir, source_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _write_meta(download_dir: str | Path, source_id: str, payload: dict[str, Any]) -> None:
    try:
        path = meta_path(download_dir, source_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass


def _now() -> float:
    return time.time()


def upsert(
    download_dir: str | Path,
    source: CitationSource,
    file_path: str | Path,
    *,
    scholar: str = "",
    run_id: str = "",
) -> None:
    """下载成功后记一笔元数据；已有记录只补字段，不覆盖首次下载时间。"""
    source_id = source.source_id
    previous = load_meta(download_dir, source_id)
    now = _now()
    payload = {
        **previous,
        "source_id": source_id,
        "title": source.title or previous.get("title", ""),
        "year": int(source.year or previous.get("year", 0) or 0),
        "doi": source.doi or previous.get("doi", ""),
        "venue": (getattr(source, "venue", "") or previous.get("venue", "")),
        "url": source.url or previous.get("url", ""),
        "scholar": scholar or previous.get("scholar", ""),
        "first_seen": previous.get("first_seen") or now,
        "last_used": now,
        "file": PurePosixPath(Path(file_path).name).as_posix(),
        "run_id": run_id or previous.get("run_id", ""),
    }
    try:
        payload["bytes"] = Path(file_path).stat().st_size
    except OSError:
        payload["bytes"] = int(previous.get("bytes", 0) or 0)
    _write_meta(download_dir, source_id, payload)


def touch(download_dir: str | Path, source_id: str, *, min_age_hours: float = 20.0) -> None:
    """记一次"这篇又被用上了"，给清理策略判断冷热。

    节流到 20 小时：一轮运行会复用三百多篇，每篇都回写一次纯属折腾磁盘；
    清理只关心"最近有没有用过"，粒度是天，不是秒。
    """
    payload = load_meta(download_dir, source_id)
    if not payload:
        return
    now = _now()
    if now - float(payload.get("last_used", 0) or 0) < min_age_hours * 3600:
        return
    payload["last_used"] = now
    _write_meta(download_dir, source_id, payload)


_ATTEMPTS_INDEX: dict[str, dict[str, str]] = {}


def _attempts_index(download_dir: str | Path, *, refresh: bool = False) -> dict[str, str]:
    """扫一遍 `attempts.jsonl`，得到每个来源最近一次成功的 http 下载地址。

    文件按行追加、单次运行要查几百次，所以整份读一次就记住。**不按 mtime 失效**：
    运行中每取一篇就会往文件末尾追加一行，按 mtime 判断等于每篇都重读 7 MB
    的日志——实测把一轮缓存复跑从 10 秒拖到 250 秒。这里要的是"当初从哪下的"，
    本轮新追加的行不影响答案；确实需要重读时传 `refresh=True`。
    只认真正下到文件的地址，GROBID 本机端点与本地路径一律跳过——
    那记的是"怎么转的"，不是"从哪下的"。
    """
    path = Path(download_dir) / "attempts.jsonl"
    key = str(path)
    if not refresh and key in _ATTEMPTS_INDEX:
        return _ATTEMPTS_INDEX[key]
    index: dict[str, str] = {}
    try:
        with path.open(encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                source_id = str(row.get("source_id") or "")
                if not source_id:
                    continue
                for attempt in row.get("attempts") or []:
                    if not isinstance(attempt, dict) or attempt.get("status") != "success":
                        continue
                    url = str(attempt.get("url") or "")
                    if not url.startswith(("http://", "https://")):
                        continue
                    host = (urlsplit(url).hostname or "").lower()
                    if host in {"127.0.0.1", "localhost", "0.0.0.0"}:
                        continue
                    index[source_id] = url
    except OSError:
        return {}
    _ATTEMPTS_INDEX[key] = index
    return index


def download_url(download_dir: str | Path, source_id: str) -> str:
    """这一篇当初是从哪个地址下到的。

    命本地缓存时，取全文的"成功地址"是磁盘路径，`mark_read_version` 会直接跳过，
    证据表的 `read_version` 就只能写"未知"。所读版本本该由下载地址判定，
    因此这里把原始地址找回来：先看运行轨迹，再退回元数据里的落地页。
    """
    url = _attempts_index(download_dir).get(source_id, "")
    if url:
        return url
    meta = load_meta(download_dir, source_id)
    fallback = str(meta.get("download_url") or meta.get("url") or "")
    return fallback if fallback.startswith(("http://", "https://")) else ""


def _rel_parent(path: Path, root: Path) -> str:
    rel = path.parent.relative_to(root)
    parts = [part for part in rel.parts if part not in RESERVED]
    return parts[0] if parts else ""


def entries(download_dir: str | Path, *, check_parsed: bool = False) -> list[dict[str, Any]]:
    """列出全文库里每一篇的文件事实 + 元数据。`check_parsed` 会顺带核对解析缓存。"""
    root = Path(download_dir)
    if not root.is_dir():
        return []
    rows: dict[str, dict[str, Any]] = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        name = path.name
        if not name.startswith("src-"):
            continue
        if not name.endswith(SUFFIXES):
            continue
        source_id = name[: name.index(".")]
        row = rows.setdefault(
            source_id,
            {"source_id": source_id, "scholar": _rel_parent(path, root), "files": [], "bytes": 0},
        )
        try:
            size = path.stat().st_size
            mtime = path.stat().st_mtime
        except OSError:
            continue
        row["files"].append(path.suffix.lstrip("."))
        row["bytes"] += size
        row["mtime"] = max(float(row.get("mtime", 0) or 0), mtime)
        if path.suffix.lower() == ".pdf":
            row["pdf"] = path
        elif path.suffix.lower() == ".xml":
            row["tei"] = True
            row["xml"] = path

    by_source = {source_id: load_meta(root, source_id) for source_id in rows}
    for source_id, row in rows.items():
        meta = by_source.get(source_id) or {}
        row["title"] = meta.get("title", "")
        row["year"] = int(meta.get("year", 0) or 0)
        row["doi"] = meta.get("doi", "")
        row["scholar"] = meta.get("scholar") or row["scholar"]
        row["first_seen"] = meta.get("first_seen")
        row["last_used"] = meta.get("last_used") or row.get("mtime")
        row["has_meta"] = bool(meta)
        if check_parsed:
            # 解析缓存挂在"实际被解析的那个文件"上：有 TEI 时解析的是 .xml，
            # 只有 PDF 时才挂在 .pdf 上。两个键都探一下，别把已解析的算成没解析。
            candidates = [row[key] for key in ("xml", "pdf") if row.get(key)]
            row["parsed"] = False
            for candidate in candidates:
                try:
                    key = parsecache.cache_key(candidate)
                except OSError:
                    continue
                if (Path(root) / PARSED_DIR / f"{key}.json").is_file():
                    row["parsed"] = True
                    break
        row.pop("pdf", None)
        row.pop("xml", None)
    return sorted(rows.values(), key=lambda item: -(item.get("last_used") or 0))


def stats(download_dir: str | Path) -> dict[str, Any]:
    rows = entries(download_dir, check_parsed=True)
    total_bytes = sum(row["bytes"] for row in rows)
    by_scholar: dict[str, dict[str, Any]] = {}
    by_decade: dict[str, int] = {}
    for row in rows:
        bucket = by_scholar.setdefault(row["scholar"] or "_root", {"files": 0, "mb": 0.0})
        bucket["files"] += 1
        bucket["mb"] = round(bucket["mb"] + row["bytes"] / 1024 / 1024, 1)
        decade = f"{row['year'] // 10 * 10}s" if row["year"] else "unknown"
        by_decade[decade] = by_decade.get(decade, 0) + 1
    return {
        "dir": str(download_dir),
        "items": len(rows),
        "mb": round(total_bytes / 1024 / 1024, 1),
        "with_tei": sum(1 for row in rows if row.get("tei")),
        "parsed": sum(1 for row in rows if row.get("parsed")),
        "with_meta": sum(1 for row in rows if row.get("has_meta")),
        "by_scholar": dict(sorted(by_scholar.items())),
        "by_decade": dict(sorted(by_decade.items())),
        "oldest_used": min((row.get("last_used") or 0) for row in rows) if rows else None,
        "newest_used": max((row.get("last_used") or 0) for row in rows) if rows else None,
    }


def prune(
    download_dir: str | Path,
    *,
    max_mb: float | None = None,
    older_than_days: float | None = None,
    scholar: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """按"最久没用"的顺序清理全文。

    两个条件可以同时给：先按天数圈定冷门条目，再按体积上限继续往下砍，
    直到总量回到上限以内。只删这篇自己的 pdf / xml / tei 出身记录 / 元数据 /
    解析缓存，不动别人的文件，也不动 attempts.jsonl。
    """
    root = Path(download_dir)
    rows = entries(root)
    if scholar:
        rows = [row for row in rows if (row["scholar"] or "_root") == scholar]
    rows = [row for row in rows if row.get("last_used")] or rows
    rows.sort(key=lambda row: row.get("last_used") or 0)

    now = _now()
    selected: list[dict[str, Any]] = []
    remaining_bytes = sum(row["bytes"] for row in rows)
    limit_bytes = max_mb * 1024 * 1024 if max_mb is not None else None
    for row in rows:
        cold = older_than_days is not None and (now - float(row["last_used"])) > older_than_days * 86400
        over = limit_bytes is not None and remaining_bytes > limit_bytes
        if cold or over:
            selected.append(row)
            remaining_bytes -= row["bytes"]

    removed_files = 0
    freed = 0
    for row in selected:
        source_id = row["source_id"]
        stem = root / source_id
        targets = [
            stem.with_suffix(".pdf"),
            stem.with_suffix(".xml"),
            stem.with_suffix(".tei.json"),
            meta_path(root, source_id),
        ]
        pdf = stem.with_suffix(".pdf")
        for candidate in (stem.with_suffix(".xml"), pdf):
            if not candidate.exists():
                continue
            try:
                targets.append(root / PARSED_DIR / f"{parsecache.cache_key(candidate)}.json")
            except OSError:
                continue
        for path in targets:
            if not path.exists():
                continue
            try:
                size = path.stat().st_size
                if not dry_run:
                    path.unlink()
                removed_files += 1
                freed += size
            except OSError:
                continue
    return {
        "dir": str(root),
        "dry_run": dry_run,
        "items": len(selected),
        "files": removed_files,
        "mb": round(freed / 1024 / 1024, 1),
        "left_mb": round(max(0.0, remaining_bytes) / 1024 / 1024, 1),
        "sample": [row["source_id"] for row in selected[:10]],
    }


def backfill_from_run(download_dir: str | Path, run_dir: str | Path) -> dict[str, Any]:
    """用某次运行的 handoff.csv 给已有文件补元数据。

    库是先有文件、后有元数据的：早期下载的几百篇没有标题，按标题找篇目、
    按年份清理都做不了。运行产物里本来就有这些字段，直接回溯补齐，
    不必重新下载或猜测。
    """
    root = Path(download_dir)
    handoff = Path(run_dir) / "handoff.csv"
    if not handoff.is_file():
        return {"updated": 0, "skipped": f"缺少 {handoff}"}
    updated = 0
    seen: set[str] = set()
    with handoff.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            source_id = (row.get("来源ID") or "").strip()
            if not source_id or source_id in seen:
                continue
            seen.add(source_id)
            if not any(
                (root / source_id).with_suffix(suffix).exists()
                for suffix in (".pdf", ".xml")
            ):
                continue
            previous = load_meta(root, source_id)
            year_raw = (row.get("年份") or "").strip()
            payload = {
                **previous,
                "source_id": source_id,
                "title": previous.get("title") or (row.get("施引论文") or "").strip(),
                "year": int(previous.get("year", 0) or (year_raw if year_raw.isdigit() else 0)),
                "doi": previous.get("doi") or (row.get("DOI") or "").strip(),
                "url": previous.get("url") or (row.get("文献链接") or "").strip(),
                "first_seen": previous.get("first_seen") or _mtime(root, source_id),
                "last_used": previous.get("last_used") or _mtime(root, source_id),
                "file": previous.get("file", ""),
            }
            if not previous:
                payload["backfilled_from"] = Path(run_dir).name
            _write_meta(root, source_id, payload)
            updated += 1
    return {"updated": updated, "skipped": ""}


def _mtime(root: Path, source_id: str) -> float:
    stamps = []
    for suffix in (".pdf", ".xml"):
        path = (root / source_id).with_suffix(suffix)
        try:
            stamps.append(path.stat().st_mtime)
        except OSError:
            continue
    return max(stamps) if stamps else 0.0


def prune_orphans(
    download_dir: str | Path, *, min_age_days: float = 1.0, dry_run: bool = False
) -> dict[str, Any]:
    """清掉"没有对应原文"的解析缓存。

    解析器版本号一改，旧键就再没人读；原文被删了，它的解析结果也成了孤儿。
    这类文件不占判定逻辑，但会一直占磁盘，所以要能单独收。
    只删超过 `min_age_days` 的，避免把正在写入的条目误删。
    """
    root = Path(download_dir)
    parsed = root / PARSED_DIR
    valid: set[str] = set()
    for row in entries(root):
        for suffix in (".xml", ".pdf"):
            path = (root / row["source_id"]).with_suffix(suffix)
            if not path.exists():
                continue
            try:
                valid.add(f"{parsecache.cache_key(path)}.json")
            except OSError:
                continue
    if not parsed.is_dir():
        return {"dry_run": dry_run, "files": 0, "mb": 0.0}
    now = _now()
    removed = 0
    freed = 0
    for path in parsed.glob("*.json"):
        if path.name in valid:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        if now - stat.st_mtime < min_age_days * 86400:
            continue
        if not dry_run:
            try:
                path.unlink()
            except OSError:
                continue
        removed += 1
        freed += stat.st_size
    return {"dry_run": dry_run, "files": removed, "mb": round(freed / 1024 / 1024, 1)}


def export_csv(download_dir: str | Path, target: str | Path) -> Path:
    """把全文库清单导出成 CSV，便于在表格里核对与挑选要删的。"""
    rows = entries(download_dir, check_parsed=True)
    dest = Path(target)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            ["source_id", "scholar", "year", "title", "doi", "files", "mb", "tei", "parsed",
             "first_seen", "last_used"]
        )
        for row in rows:
            writer.writerow(
                [
                    row["source_id"],
                    row["scholar"] or "_root",
                    row["year"] or "",
                    row.get("title", ""),
                    row.get("doi", ""),
                    "+".join(sorted(row.get("files", []))),
                    round(row["bytes"] / 1024 / 1024, 2),
                    "yes" if row.get("tei") else "no",
                    "yes" if row.get("parsed") else "no",
                    _fmt_time(row.get("first_seen")),
                    _fmt_time(row.get("last_used")),
                ]
            )
    return dest


def _fmt_time(value: Any) -> str:
    try:
        stamp = float(value)
    except (TypeError, ValueError):
        return ""
    return time.strftime("%Y-%m-%d", time.localtime(stamp)) if stamp else ""
