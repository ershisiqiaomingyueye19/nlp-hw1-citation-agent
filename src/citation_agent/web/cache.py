"""本地缓存：统计、裁剪、按命名空间清理，以及环境自检。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from ..config import load_config
from ..utils.cache import DiskCache
from . import state
from .forms import _yaml_defaults

# ---------------------------------------------------------------- 缓存与运行目录

def _dir_stats(path: Path, pattern: str = "*.json") -> dict:
    if not path.exists():
        return {"files": 0, "mb": 0.0, "path": str(path)}
    files = [p for p in path.rglob(pattern) if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    return {"files": len(files), "mb": round(total / 1024 / 1024, 1), "path": str(path)}


def _namespace_stats(prefix: str) -> dict:
    """按文件名前缀区分 HTTP 与 LLM 缓存（两者都在 state.CACHE_ROOT 下分命名空间存放）。"""
    if not state.CACHE_ROOT.exists():
        return {"files": 0, "mb": 0.0, "path": str(state.CACHE_ROOT)}
    files = [p for p in state.CACHE_ROOT.rglob("*.json") if p.name.startswith(prefix)]
    total = sum(p.stat().st_size for p in files)
    return {"files": len(files), "mb": round(total / 1024 / 1024, 1), "path": str(state.CACHE_ROOT)}


def cache_status(run_dir: Path | None) -> dict:
    """缓存现状：接口/模型响应、PDF 原文、本次运行快照。"""
    http = _namespace_stats("http-")
    llm = _namespace_stats("llm_")
    text = _namespace_stats("text-")
    pdfs = _dir_stats(state.FULLTEXT_DIR, "*.pdf")
    snapshot = _dir_stats(run_dir / "cache", "*.json") if run_dir else {"files": 0, "mb": 0.0, "path": ""}
    pdf_files = sorted(state.FULLTEXT_DIR.glob("*.pdf"), key=lambda p: p.stat().st_mtime)
    pdfs["oldest_days"] = (
        round((datetime.now().timestamp() - pdf_files[0].stat().st_mtime) / 86400, 1)
        if pdf_files
        else None
    )
    return {
        "http_cache": http,
        "llm_cache": llm,
        "text_cache": text,
        "fulltext": pdfs,
        "snapshot": snapshot,
        "run": str(run_dir) if run_dir else "",
        "policy": (
            "只存程序运行时抓到的接口响应与论文原文；候选检索与判定都在运行时完成。"
            "默认联网优先，缓存只在请求失败时兜底，任何结论都不来自缓存。"
        ),
    }


def _prune_cache(mb: float) -> dict:
    removed = DiskCache(state.CACHE_ROOT, ttl=-1).prune(mb)
    return {"removed": removed, "limit_mb": mb}


def _clear_namespace(name: str) -> dict:
    """只清某一类缓存：http 接口响应 / llm 判定结果；PDF 一律不动。"""
    prefix = {"http": "http-", "llm": "llm_", "text": "text-"}.get(name)
    if not prefix or not state.CACHE_ROOT.exists():
        return {"removed": 0}
    count = 0
    for path in list(state.CACHE_ROOT.rglob("*.json")):
        if path.name.startswith(prefix):
            path.unlink(missing_ok=True)
            count += 1
    return {"removed": count, "namespace": name}

def _env_status() -> dict:
    try:
        config = load_config(str(state.DEFAULT_CONFIG))
        llm = bool(config.get("llm.api_key"))
    except (OSError, ValueError):
        llm = False
    return {"llm_configured": llm, "default_scholar": _yaml_defaults()}
