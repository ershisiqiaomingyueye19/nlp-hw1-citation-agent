"""运行录像：设置页开关 → 命令行参数 → 本轮输出目录里的 mp4。

录像只是过程的旁挂，不参与判定；这里守的是"开关能落到命令行、录不出东西时
不冒充成功"这两条。
"""

from __future__ import annotations

import json
import time

import pytest

from citation_agent import web
from citation_agent.web import settings as ui
from citation_agent.web.jobs import _recording
from citation_agent.web.settings_page import render_settings_page


@pytest.fixture(autouse=True)
def _isolated_data_root(tmp_path, monkeypatch):
    monkeypatch.setattr(web.state, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    yield


def test_default_records_the_board_window():
    # 默认就录：录的是看板页（进度卡 + 终端日志块），交作业要的过程证据不该靠人记得开
    assert ui.load_settings()["record_video"] == "window"


def test_settings_accepts_only_known_modes():
    assert ui.save_settings({"record_video": "render"})["record_video"] == "render"
    assert ui.load_settings()["record_video"] == "render"
    with pytest.raises(ValueError):
        ui.save_settings({"record_video": "always"})


def test_page_offers_three_choices():
    html = render_settings_page()
    assert 'name="record_video"' in html
    for mode in ("off", "render", "screen"):
        assert f'value="{mode}"' in html
    assert "运行录像" in html


def test_mode_reaches_command_line(monkeypatch, tmp_path):
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    base = web._yaml_defaults()
    form = {"name": base["name"], "affiliation": base["affiliation"],
            "homepage": base["homepage"], "orcid": base["orcid"]}

    # 默认值（window）来自设置持久化，会出现在命令行里
    plain, _c, _o = web._build_command(dict(form))
    assert plain[plain.index("--record-video") + 1] == "window"

    with_rec, _c, _o = web._build_command({**form, "record_video": "render"})
    assert with_rec[with_rec.index("--record-video") + 1] == "render"

    ui.save_settings({"record_video": "screen"})
    from_settings, _c, _o = web._build_command(dict(form))
    assert from_settings[from_settings.index("--record-video") + 1] == "screen"


def test_job_status_reports_missing_recording_as_empty(tmp_path):
    assert _recording(tmp_path) == {}
    (tmp_path / "recording.json").write_text("{not json", encoding="utf-8")
    assert _recording(tmp_path) == {}


def test_recorder_writes_mp4_and_meta(tmp_path):
    from citation_agent.recording import RunRecorder

    (tmp_path / "run.log").write_text("[1/6] 取数\n✓ 完成\n", encoding="utf-8")
    (tmp_path / "progress.json").write_text(
        json.dumps({"status": "running", "stage_label": "召回", "percent": 40.0},
                   ensure_ascii=False),
        encoding="utf-8",
    )
    rec = RunRecorder(tmp_path, mode="render", fps=2, meta={"scholar": "陈露"})
    rec.start()
    time.sleep(1.6)
    info = rec.stop()

    assert info["mode"] == "render"
    assert info["frames"] >= 1
    assert (tmp_path / "recording.json").is_file()
    written = json.loads((tmp_path / "recording.json").read_text(encoding="utf-8"))
    assert written["requested_mode"] == "render"
    if info["path"]:
        assert (tmp_path / "run_recording.mp4").is_file()
    else:  # 编码器缺失时退回逐帧 PNG，必须留痕而不是静默成功
        assert info["notes"]


def test_off_mode_records_nothing(tmp_path):
    from citation_agent.recording import RunRecorder

    rec = RunRecorder(tmp_path, mode="off")
    rec.start()
    info = rec.stop()
    assert info["mode"] == "off"
    assert not (tmp_path / "run_recording.mp4").exists()


def test_window_mode_keeps_fallback_titles(tmp_path):
    """页面切到看板后标题里没有「Citation Agent」，还得能找到同一个窗口。"""
    from citation_agent.recording.recorder import WINDOW_TITLE_HINTS, RunRecorder

    rec = RunRecorder(tmp_path, mode="window")
    assert rec.window_hints[0] == "Citation Agent"
    assert set(WINDOW_TITLE_HINTS) <= set(rec.window_hints)

    custom = RunRecorder(tmp_path, mode="window", window_title="我的看板")
    assert custom.window_hints[0] == "我的看板"
    assert "代表作" in custom.window_hints


def test_find_window_tries_hints_in_order(monkeypatch):
    from citation_agent.recording import window_grab

    monkeypatch.setattr(
        window_grab,
        "list_windows",
        lambda include_hidden=False: [(11, "别的窗口"), (22, "陈露 代表作影响力看板")],
    )
    assert window_grab.find_window(["Citation Agent", "代表作"]) == 22
    assert window_grab.find_window("代表作") == 22
    assert window_grab.find_window([]) is None
    assert window_grab.find_window(["查无此窗"]) is None
