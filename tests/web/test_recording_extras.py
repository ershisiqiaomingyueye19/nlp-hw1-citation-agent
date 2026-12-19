"""录像的三项附加能力：定长副本、片尾结果页、画面日志条。

守的是三件容易"看着成功其实没做"的事：
1. 定长副本真的落在目标时长附近，而不是只改了个文件名；
2. 片尾只在有真实窗口可切时才录，不可达的地址不许录进片尾；
3. 日志条从 run.log 原样取字，取不到就明说，不编内容。
"""

from __future__ import annotations

import json
import time

import pytest

from citation_agent import web
from citation_agent.web import settings as ui
from citation_agent.web.jobs import _recording


@pytest.fixture(autouse=True)
def _isolated_data_root(tmp_path, monkeypatch):
    monkeypatch.setattr(web.state, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    yield


def test_settings_roundtrip_extras():
    saved = ui.save_settings(
        {"record_video": "window", "record_target_seconds": 300,
         "record_result_seconds": 6, "record_log_overlay": False}
    )
    assert saved["record_target_seconds"] == 300.0
    again = ui.load_settings()
    assert again["record_result_seconds"] == 6.0
    assert again["record_log_overlay"] is False


def test_settings_reject_bad_extras():
    with pytest.raises(ValueError):
        ui.save_settings({"record_target_seconds": -1})
    with pytest.raises(ValueError):
        ui.save_settings({"record_result_seconds": 600})
    with pytest.raises(ValueError):
        ui.save_settings({"record_target_seconds": "很久"})


def test_extras_reach_command_line(monkeypatch, tmp_path):
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    base = web._yaml_defaults()
    form = {"name": base["name"], "affiliation": base["affiliation"],
            "homepage": base["homepage"], "orcid": base["orcid"], "record_video": "window"}

    args, _c, _o = web._build_command(
        {**form, "record_target_seconds": 300, "record_result_seconds": 8,
         "record_log_overlay": False}
    )
    assert args[args.index("--record-target-seconds") + 1] == "300.0"
    assert args[args.index("--record-result-seconds") + 1] == "8.0"
    assert "--no-record-log-overlay" in args


def test_timelapse_copy_lands_near_target_seconds(tmp_path):
    """直接给一段 20 帧的成片，验证副本的帧数与时长落在目标上。"""
    import numpy as np

    from citation_agent.recording import RunRecorder

    rec = RunRecorder(tmp_path, mode="off", fps=5, target_seconds=1.0)
    try:
        import imageio.v2 as imageio
    except Exception:  # noqa: BLE001
        pytest.skip("本机没有 imageio")
    try:
        writer = imageio.get_writer(
            str(rec.path), fps=5, codec="libx264", quality=8, macro_block_size=1,
            ffmpeg_log_level="error", output_params=["-pix_fmt", "yuv420p"],
        )
    except Exception as exc:  # noqa: BLE001 - 缺编码器时这条测不了
        pytest.skip(f"本机没有可用的 mp4 编码器：{type(exc).__name__}")
    for index in range(20):
        writer.append_data(np.full((72, 128, 3), index * 10, dtype=np.uint8))
    writer.close()

    class _Done:
        frames = 20
        _png_dir = None

    rec._writer = _Done()
    rec.frames = 20
    rec._write_timelapse()

    clip = rec.timelapse
    assert clip, rec.notes
    assert (tmp_path / "run_recording_1s.mp4").is_file()
    assert clip["stride"] == 4
    assert clip["frames"] == 5
    assert clip["seconds"] == pytest.approx(1.0, abs=0.01)


def test_timelapse_skipped_when_shorter_than_target(tmp_path):
    from citation_agent.recording import RunRecorder

    (tmp_path / "run.log").write_text("x\n", encoding="utf-8")
    rec = RunRecorder(tmp_path, mode="render", fps=2, target_seconds=600)
    rec.start()
    time.sleep(1.2)
    info = rec.stop()
    assert not info.get("timelapse")
    assert any("未另存定长副本" in note for note in info["notes"])


def test_log_strip_uses_real_lines(tmp_path):
    from PIL import Image

    from citation_agent.recording.frames import draw_log_strip, log_tail

    (tmp_path / "run.log").write_text(
        "".join(f"[{i}/6] 阶段 {i}：召回候选\n" for i in range(1, 9)), encoding="utf-8"
    )
    base = Image.new("RGB", (1280, 720), (240, 240, 240))
    out = draw_log_strip(base, log_tail(tmp_path / "run.log", 6), limit=6)
    assert out.size == base.size
    # 底部被压暗了，且没把原图整块涂掉
    assert sum(out.getpixel((640, 715))) < sum(base.getpixel((640, 715)))
    assert out.getpixel((640, 10)) == base.getpixel((640, 10))


def test_log_strip_handles_empty_log():
    from PIL import Image

    from citation_agent.recording.frames import draw_log_strip

    out = draw_log_strip(Image.new("RGB", (320, 180)), [])
    assert out.size == (320, 180)


def test_results_url_derived_from_record_url(tmp_path, monkeypatch):
    from citation_agent.recording import RunRecorder

    monkeypatch.setenv("CITATION_RECORD_URL", "http://127.0.0.1:8914/launcher.html?x=1")
    out = tmp_path / "live_1220-101500"
    out.mkdir()
    rec = RunRecorder(out, mode="window")
    assert rec._results_url() == "http://127.0.0.1:8914/runs/live_1220-101500/dashboard.html"


def test_result_phase_only_in_window_mode(tmp_path):
    from citation_agent.recording import RunRecorder

    (tmp_path / "run.log").write_text("x\n", encoding="utf-8")
    rec = RunRecorder(tmp_path, mode="render", fps=2, result_seconds=2)
    rec.start()
    time.sleep(0.8)
    info = rec.stop()
    assert any("结果页片尾只在" in note for note in info["notes"])
    assert info["result_page"]["frames"] == 0


def test_unreachable_result_url_is_not_recorded(tmp_path):
    from citation_agent.recording.recorder import _url_reachable

    assert _url_reachable("http://127.0.0.1:9/none.html", timeout=0.5) is False


def test_recording_meta_exposes_timelapse_url(tmp_path):
    data = {
        "path": str(tmp_path / "run_recording.mp4"),
        "timelapse": {"path": str(tmp_path / "run_recording_300s.mp4"), "seconds": 300.0},
    }
    (tmp_path / "recording.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    (tmp_path / "run_recording_300s.mp4").write_bytes(b"0")
    got = _recording(tmp_path)
    assert got["timelapse_url"] == f"/runs/{tmp_path.name}/run_recording_300s.mp4"
    # 文件没了就别给出一个 404 的入口
    (tmp_path / "run_recording_300s.mp4").unlink()
    assert "timelapse_url" not in _recording(tmp_path)


def test_tail_hold_repeats_last_frame(tmp_path):
    """片尾不是只闪一帧：按 hold_seconds 把最后一帧原样复制若干份。"""
    from citation_agent.recording import RunRecorder

    (tmp_path / "run.log").write_text("x\n", encoding="utf-8")
    rec = RunRecorder(tmp_path, mode="render", fps=4, hold_seconds=2)
    rec.start()
    time.sleep(1.0)
    info = rec.stop()
    held = info["tail_hold"]
    assert held["seconds"] == 2.0
    assert held["frames"] == 8  # 2 秒 × 4 fps
    assert info["frames"] >= held["frames"] + 1
    assert any("片尾定帧" in note for note in info["notes"])


def test_tail_hold_can_be_disabled(tmp_path):
    from citation_agent.recording import RunRecorder

    (tmp_path / "run.log").write_text("x\n", encoding="utf-8")
    rec = RunRecorder(tmp_path, mode="render", fps=4, hold_seconds=0)
    rec.start()
    time.sleep(0.8)
    info = rec.stop()
    assert info["tail_hold"]["frames"] == 0
    assert not any("片尾定帧" in note for note in info["notes"])


def test_timelapse_keeps_tail_intact(tmp_path):
    """定长副本只压过程，片尾（结果页 + 定帧）整段保留。"""
    import numpy as np

    from citation_agent.recording import RunRecorder

    try:
        import imageio.v2 as imageio
    except Exception:  # noqa: BLE001
        pytest.skip("本机没有 imageio")
    rec = RunRecorder(tmp_path, mode="off", fps=5, target_seconds=2.0)
    try:
        writer = imageio.get_writer(
            str(rec.path), fps=5, codec="libx264", quality=8, macro_block_size=1,
            ffmpeg_log_level="error", output_params=["-pix_fmt", "yuv420p"],
        )
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"本机没有可用的 mp4 编码器：{type(exc).__name__}")
    for index in range(20):
        writer.append_data(np.full((72, 128, 3), index * 10, dtype=np.uint8))
    writer.close()

    class _Done:
        frames = 20
        _png_dir = None

    rec._writer = _Done()
    rec.frames = 20
    rec._body_frames = 10  # 前 10 帧是过程，后 10 帧是片尾
    rec._write_timelapse()

    clip = rec.timelapse
    assert clip, rec.notes
    assert clip["body_frames"] == 10
    assert clip["stride"] == 10  # 目标 2 秒 - 片尾 2 秒 = 过程只留 1 帧
    assert clip["tail_kept"] == 10
    assert clip["frames"] == 11
    assert any("片尾 10 帧原速保留" in note for note in rec.notes)


def test_recording_clock_starts_after_window_spawn(tmp_path, monkeypatch):
    """开窗口的几秒不能算进录制时长；否则 max_seconds 给得紧时一帧都录不到。"""
    from citation_agent.recording import RunRecorder

    rec = RunRecorder(tmp_path, mode="window", fps=2, max_seconds=240.0)
    rec.max_seconds = 0.05  # 只为让主循环立刻收口，不为测时长
    seen = {}

    def fake_pick():
        seen["started_at_during_pick"] = rec.started_at
        return None

    monkeypatch.setattr(rec, "_pick_target_window", fake_pick)
    monkeypatch.setattr(rec, "_grab_frame", lambda: None)
    rec.run()

    assert seen["started_at_during_pick"] == 0.0
    assert rec.started_at > 0


