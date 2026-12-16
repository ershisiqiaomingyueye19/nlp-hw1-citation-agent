"""看板启动器的选择逻辑：默认跳过 demo/临时目录。"""

from __future__ import annotations

import json
import os
from pathlib import Path

from citation_agent import dashboard_view as dash


def _make_run(base: Path, name: str, *, offline: bool, evidence: int = 1, stamp: float = 0.0) -> Path:
    run = base / name
    run.mkdir(parents=True, exist_ok=True)
    (run / "dashboard.html").write_text("<html></html>", encoding="utf-8")
    (run / "run_meta.json").write_text(
        json.dumps({"offline": offline, "evidence_count": evidence}), encoding="utf-8"
    )
    os.utime(run / "dashboard.html", (stamp, stamp))
    return run


def test_default_skips_demo_and_temp_runs(tmp_path):
    _make_run(tmp_path, "live_a", offline=False, evidence=3, stamp=100)
    _make_run(tmp_path, "live_b", offline=False, evidence=2, stamp=200)
    _make_run(tmp_path, "_smoke", offline=True, evidence=5, stamp=300)
    _make_run(tmp_path, "demo_run", offline=True, evidence=5, stamp=400)

    runs = dash.find_runs(tmp_path)
    assert len(runs) == 4
    assert dash.pick_default(runs)["path"].name == "live_b"


def test_default_falls_back_to_latest_when_all_demo(tmp_path):
    _make_run(tmp_path, "demo_old", offline=True, stamp=100)
    _make_run(tmp_path, "demo_new", offline=True, stamp=200)
    assert dash.pick_default(dash.find_runs(tmp_path))["path"].name == "demo_new"


def test_resolve_run_accepts_explicit_dir(tmp_path):
    run = _make_run(tmp_path, "manual_pick", offline=True, stamp=1)
    assert dash.resolve_run("manual_pick", outputs=tmp_path) == run
    assert dash.resolve_run("not_exists", outputs=tmp_path) is None


def test_serve_returns_reachable_url(tmp_path):
    import urllib.request

    _make_run(tmp_path, "live", offline=False, stamp=1)
    base = dash.serve(tmp_path / "live", 8899)
    try:
        with urllib.request.urlopen(f"{base}/dashboard.html", timeout=5) as response:
            assert response.status == 200
            assert b"<html>" in response.read()
    finally:
        # serve() 的线程是 daemon，测试结束自动回收；这里只验证地址可用
        assert base.startswith("http://127.0.0.1:")