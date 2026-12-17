"""运行目录枚举与选择：列表、默认项、--run 解析、时间显示。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from . import state

# ---------------------------------------------------------------- 运行目录

def find_runs(outputs: Path | None = None) -> list[dict]:
    """所有含 dashboard.html 的运行目录，按该轮产出时间从新到旧。

    用 report.md 的修改时间而不是 dashboard.html：republish 会重写看板，
    但那不代表这是一次新的运行。
    """
    base = outputs or state.OUTPUT_ROOT
    if not base.exists():
        return []
    entries: list[dict] = []
    for path in base.iterdir():
        dashboard = path / "dashboard.html"
        if not dashboard.is_file():
            continue
        meta: dict = {}
        meta_path = path / "run_meta.json"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
        stamp_source = path / "report.md"
        if not stamp_source.is_file():
            stamp_source = dashboard
        entries.append(
            {
                "path": path,
                "mtime": stamp_source.stat().st_mtime,
                "offline": bool(meta.get("offline")),
                "temp": path.name.startswith("_"),
                "evidence": int(meta.get("evidence_count") or 0),
            }
        )
    return sorted(entries, key=lambda item: item["mtime"], reverse=True)


def pick_default(runs: list[dict]) -> dict | None:
    for item in runs:
        if not item["offline"] and not item["temp"]:
            return item
    return runs[0] if runs else None


def resolve_run(raw: str | None, outputs: Path | None = None) -> Path | None:
    """--run 可写项目相对路径（outputs/xxx）或直接写运行目录名。"""
    if raw:
        candidate = Path(raw)
        if candidate.is_absolute():
            return candidate if (candidate / "dashboard.html").is_file() else None
        for base in (state.PROJECT_ROOT, outputs or state.OUTPUT_ROOT, state.OUTPUT_ROOT if outputs else state.PROJECT_ROOT):
            probe = base / candidate
            if (probe / "dashboard.html").is_file():
                return probe
        return None
    chosen = pick_default(find_runs(outputs))
    return chosen["path"] if chosen else None

def _time_text(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
