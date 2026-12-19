"""窗口选择：标题命中的那个未必在动，录之前要比一比。

真实踩到的坑：Edge 里运行页与看板各占一个标签，窗口标题只跟着活动标签走。按标题
命中"代表作"就把静态看板录满一整轮——722 帧一模一样。这里用两个假窗口把"挑在变的
那个"和"全都不动就退回标题优先级"两条钉住。
"""

from __future__ import annotations

import pytest
from PIL import Image

from citation_agent.recording import window_grab


def _flat(value: int) -> Image.Image:
    return Image.new("RGB", (320, 200), (value, value, value))


def test_pick_live_window_prefers_the_one_that_changes(monkeypatch):
    frames = {11: [_flat(10), _flat(10)], 22: [_flat(10), _flat(200)]}
    calls: dict[int, int] = {}

    def fake_grab(hwnd):
        calls[hwnd] = calls.get(hwnd, 0)
        seq = frames[hwnd]
        idx = min(calls[hwnd], len(seq) - 1)
        calls[hwnd] += 1
        return seq[idx]

    monkeypatch.setattr(window_grab, "list_windows", lambda: [(11, "陈露 代表作影响力看板"), (22, "Citation Agent · 运行中")])
    monkeypatch.setattr(window_grab, "grab", fake_grab)
    monkeypatch.setattr(window_grab.time, "sleep", lambda *_: None)

    hwnd, rows = window_grab.pick_live_window(["代表作", "Citation Agent"])
    assert hwnd == 22
    assert {r["title"] for r in rows} == {"陈露 代表作影响力看板", "Citation Agent · 运行中"}
    assert all(r["diff"] is not None for r in rows)


def test_pick_live_window_falls_back_to_title_order_when_nothing_moves(monkeypatch):
    monkeypatch.setattr(window_grab, "list_windows", lambda: [(11, "陈露 代表作影响力看板"), (22, "Citation Agent")])
    monkeypatch.setattr(window_grab, "grab", lambda hwnd: _flat(30))
    monkeypatch.setattr(window_grab.time, "sleep", lambda *_: None)

    hwnd, rows = window_grab.pick_live_window(["代表作", "Citation Agent"])
    assert hwnd == 11  # 没有活的就按标题优先级第一个
    assert all(r["diff"] == 0.0 for r in rows)


def test_small_counter_change_counts_as_live(monkeypatch):
    """进度条和计数只占很小一块：按"变了多少像素"算，也算活页面。

    之前用全图平均亮度差，这种页面只有 0.001，会和静止页一起被判成没动。
    """
    from PIL import ImageDraw

    def with_counter(value: str) -> Image.Image:
        img = _flat(240)
        ImageDraw.Draw(img).text((20, 20), value, fill=(0, 0, 0))
        return img

    before, after = with_counter("已处理 11/825"), with_counter("已处理 42/825")
    ratio = window_grab._mean_abs_diff(before, after)
    assert 0 < ratio < 0.01
    assert ratio > 0.0001  # 远小于"整屏变化"，但仍被判为活

    frames = {11: [before, after]}
    monkeypatch.setattr(window_grab, "list_windows", lambda: [(11, "Citation Agent · 运行中")])
    monkeypatch.setattr(window_grab, "grab", lambda hwnd: frames[hwnd].pop() if frames[hwnd] else after)
    monkeypatch.setattr(window_grab.time, "sleep", lambda *_: None)
    hwnd, rows = window_grab.pick_live_window(["Citation Agent"])
    assert hwnd == 11
    assert rows[0]["diff"] > 0


def test_pick_live_window_skips_windows_it_cannot_grab(monkeypatch):
    monkeypatch.setattr(window_grab, "list_windows", lambda: [(11, "代表作"), (22, "Citation Agent")])
    monkeypatch.setattr(window_grab, "grab", lambda hwnd: None if hwnd == 11 else _flat(80))
    monkeypatch.setattr(window_grab, "ensure_capturable", lambda hwnd: False)
    monkeypatch.setattr(window_grab.time, "sleep", lambda *_: None)

    hwnd, rows = window_grab.pick_live_window(["代表作", "Citation Agent"])
    assert hwnd == 22
    assert any("抓不到画面" in (r.get("note") or "") for r in rows)


def test_frozen_capture_is_noted(monkeypatch, tmp_path):
    """连续不动要落在 recording.json 的 notes 里，不能当成"正在录"糊过去。"""
    from citation_agent.recording import RunRecorder

    rec = RunRecorder(tmp_path, mode="render")
    still = _flat(120)
    for _ in range(61):
        rec._watch_motion(still)
    assert any("无变化" in n for n in rec.notes)
