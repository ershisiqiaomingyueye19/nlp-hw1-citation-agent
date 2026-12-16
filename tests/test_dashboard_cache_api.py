"""看板缓存接口：统计口径与清理边界（PDF 一律不动）。"""

from __future__ import annotations

import json
from pathlib import Path

from citation_agent import dashboard_view


def _write(path: Path, payload: dict | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(payload, bytes):
        path.write_bytes(payload)
    else:
        path.write_text(json.dumps(payload), encoding="utf-8")


def test_cache_status_counts_by_prefix(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    _write(cache / "http" / "http-aaa.json", {"value": 1})
    _write(cache / "misc" / "llm_bbb.json", {"value": 2})
    fulltext = tmp_path / "data" / "fulltext"
    _write(fulltext / "P1.pdf", b"%PDF-1.4 fake")
    run = tmp_path / "outputs" / "live_x"
    _write(run / "cache" / "abc.json", {"url": "https://example.org"})

    monkeypatch.setattr(dashboard_view, "CACHE_ROOT", cache)
    monkeypatch.setattr(dashboard_view, "FULLTEXT_DIR", fulltext)
    status = dashboard_view.cache_status(run)

    assert status["http_cache"]["files"] == 1
    assert status["llm_cache"]["files"] == 1
    assert status["fulltext"]["files"] == 1
    assert status["snapshot"]["files"] == 1
    assert "不替代" not in status["policy"]  # 文案里说明缓存不产出结论
    assert "运行时" in status["policy"]


def test_clear_namespace_only_removes_prefix(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    _write(cache / "http" / "http-aaa.json", {"value": 1})
    _write(cache / "misc" / "llm_bbb.json", {"value": 2})
    monkeypatch.setattr(dashboard_view, "CACHE_ROOT", cache)

    removed = dashboard_view._clear_namespace("http")

    assert removed["removed"] == 1
    assert not (cache / "http" / "http-aaa.json").exists()
    assert (cache / "misc" / "llm_bbb.json").exists()  # 模型判定缓存不受接口清理影响


def test_clear_namespace_rejects_unknown_and_never_touches_pdf(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    fulltext = tmp_path / "data" / "fulltext"
    _write(cache / "http" / "http-aaa.json", {"value": 1})
    _write(fulltext / "P1.pdf", b"%PDF-1.4 fake")
    monkeypatch.setattr(dashboard_view, "CACHE_ROOT", cache)
    monkeypatch.setattr(dashboard_view, "FULLTEXT_DIR", fulltext)

    assert dashboard_view._clear_namespace("fulltext")["removed"] == 0
    assert (fulltext / "P1.pdf").is_file()