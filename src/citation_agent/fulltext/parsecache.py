"""解析结果持久缓存：一篇 PDF/TEI 只解析一次，复跑直接读结构化结果。

为什么要单独做一层：`data/fulltext` 里存的是下载好的原文，但"抽文本 → 分句 →
排页码 → 挂参考文献锚点"这套解析每轮都要重跑一遍（333 篇约 42 秒），
而它是文件内容的纯函数——同一份文件、同一版解析器，结果一定一样。
把它落成 JSON，复跑时省掉 PyMuPDF 抽取与页码回填，判定链一行都不用改。

键怎么定：内容指纹（大小 + 头 64 KiB + 尾 64 KiB 的 sha1）+ 解析器版本。
不用 mtime：文件被复制、被索引工具触碰都会改 mtime，但内容没变，缓存该继续有效；
也不用全文件哈希：25 MB 的会议整卷读一遍就要上百毫秒，头尾指纹足够区分。

失效怎么管：`PARSER_VERSION` 一变，旧条目自然成为孤儿（键里含版本），
`library --prune-orphans` 顺手清掉；解析失败也落盘（`parse_error` 非空），
避免"每轮都去重试一篇打不开的 PDF"。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from .parser import ParsedDocument, RefAnchor, RefEntry, SpanSentence

# 解析语义一变就要改这个数：改了之后旧缓存键全部失效，不会拿旧结构骗新代码。
PARSER_VERSION = "2026-12-18.1"

_STATS = {"hits": 0, "misses": 0, "writes": 0, "errors": 0}
_LOCK = threading.Lock()


def cache_dir(download_dir: str | Path) -> Path:
    """解析缓存跟着全文目录走：`data/fulltext/parsed/`。"""
    target = Path(download_dir) / "parsed"
    target.mkdir(parents=True, exist_ok=True)
    return target


def fingerprint(path: str | Path) -> str:
    """内容指纹：大小 + 头尾各 64 KiB 的 sha1。

    只用 mtime 判断"文件还是那份文件"并不可靠：复制、索引、备份工具都会改动
    mtime 而内容没变，反过来替换内容也可能保留 mtime。指纹认的是内容。
    """
    path = Path(path)
    size = path.stat().st_size
    digest = hashlib.sha1(str(size).encode("ascii"))
    with path.open("rb") as handle:
        digest.update(handle.read(64 * 1024))
        if size > 128 * 1024:
            handle.seek(-64 * 1024, os.SEEK_END)
            digest.update(handle.read(64 * 1024))
    return digest.hexdigest()[:24]


def cache_key(path: str | Path) -> str:
    return f"p-{PARSER_VERSION}-{fingerprint(path)}"


def _bump(name: str) -> None:
    with _LOCK:
        _STATS[name] = _STATS.get(name, 0) + 1


def stats() -> dict[str, Any]:
    with _LOCK:
        data = dict(_STATS)
    data["version"] = PARSER_VERSION
    return data


def reset_stats() -> None:
    with _LOCK:
        for key in _STATS:
            _STATS[key] = 0


# ---------------------------------------------------------------- 序列化
def dumps(document: ParsedDocument, *, backfill: bool) -> str:
    payload = {
        "v": PARSER_VERSION,
        "backfill": bool(backfill),
        "source_id": document.source_id,
        "structured": bool(document.structured),
        "title": document.title,
        "parse_error": document.parse_error,
        "text": document.text,
        "refs": [
            [rid, entry.title, entry.authors, entry.year, entry.raw]
            for rid, entry in document.references.items()
        ],
        "sentences": [
            [
                s.sentence_id, s.text, s.section_title, s.paragraph,
                s.page, s.char_start, s.char_end,
                [[r.target_ref_id, r.marker] for r in s.refs],
            ]
            for s in document.sentences
        ],
    }
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def loads(raw: str) -> tuple[ParsedDocument, bool]:
    payload = json.loads(raw)
    sentences = [
        SpanSentence(
            sentence_id=int(row[0]),
            text=row[1],
            section_title=row[2],
            paragraph=int(row[3]),
            page=int(row[4]),
            char_start=int(row[5]),
            char_end=int(row[6]),
            refs=[RefAnchor(target_ref_id=r[0], marker=r[1]) for r in row[7]],
        )
        for row in payload["sentences"]
    ]
    references = {
        row[0]: RefEntry(ref_id=row[0], title=row[1], authors=list(row[2]), year=int(row[3]), raw=row[4])
        for row in payload.get("refs", [])
    }
    document = ParsedDocument(
        source_id=payload.get("source_id", "unknown"),
        sentences=sentences,
        references=references,
        structured=bool(payload.get("structured")),
        text=payload.get("text", ""),
        title=payload.get("title", ""),
        parse_error=payload.get("parse_error", ""),
    )
    return document, bool(payload.get("backfill"))


# ---------------------------------------------------------------- 读写
def load(path: str | Path, *, backfill: bool = True) -> ParsedDocument | None:
    """命中返回解析结果，未命中或版本/口径不符返回 None（由调用方真解析）。"""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        target = cache_dir(path.parent) / f"{cache_key(path)}.json"
    except OSError:
        return None
    if not target.is_file():
        _bump("misses")
        return None
    try:
        document, cached_backfill = loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        _bump("errors")
        return None
    # 页码回填与否会改变 sentence.page：口径不一致就当没命中，绝不混用。
    if cached_backfill != bool(backfill):
        _bump("misses")
        return None
    _bump("hits")
    return document


def store(path: str | Path, document: ParsedDocument, *, backfill: bool = True) -> None:
    path = Path(path)
    if not path.is_file():
        return
    try:
        target = cache_dir(path.parent) / f"{cache_key(path)}.json"
        raw = dumps(document, backfill=backfill)
    except (OSError, ValueError):
        _bump("errors")
        return
    try:
        with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", dir=target.parent, prefix=".tmp-", suffix=".json", delete=False
        ) as handle:
            handle.write(raw)
            temp_name = handle.name
        os.replace(temp_name, target)
    except OSError:
        _bump("errors")
        return
    _bump("writes")


def head_text(path: str | Path, limit: int = 4000) -> str:
    """复用解析缓存里的正文开头，给"这份 PDF 是不是这篇"的标题核对用。

    命中就完全不用打开 PDF；未命中返回空串，调用方照旧走 PyMuPDF。
    """
    path = Path(path)
    if not path.is_file():
        return ""
    try:
        target = cache_dir(path.parent) / f"{cache_key(path)}.json"
    except OSError:
        return ""
    if not target.is_file():
        return ""
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _bump("errors")
        return ""
    text = str(payload.get("text", ""))
    if not text:
        return ""
    _bump("hits")
    return text[:limit]
