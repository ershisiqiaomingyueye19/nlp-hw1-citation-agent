"""录像画面的两条硬约束：测得准（DPI 一致）、装得下（不裁内容）。

上一轮的录像只拍到窗口左上角：进程是 DPI-unaware，GetWindowRect 报 1721×1033，
窗口真实是 2582×1550（150% 缩放），PrintWindow 按真实尺寸往小位图上画，于是右侧栏
与底部日志整条丢失。这里用一支带边框的测试图把"不裁"钉住，DPI 一致性单独断言。
"""

from __future__ import annotations

import sys

import pytest
from PIL import Image, ImageDraw

from citation_agent.recording.frames import H, W
from citation_agent.recording.recorder import RunRecorder


def _framed(width: int, height: int) -> Image.Image:
    """整圈红边 + 白心的测试图：裁掉任何一边，红边就少一条。"""
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width - 1, height - 1], outline=(255, 0, 0), width=3)
    return img


def _has_red_band(pixels, box) -> bool:
    x0, y0, x1, y1 = box
    for x in range(x0, x1):
        for y in range(y0, y1):
            r, g, b = pixels[x, y]
            if r > 180 and g < 90 and b < 90:
                return True
    return False


def _content_box(size) -> tuple[int, int, int, int]:
    """按 _fit 的等比规则反推内容被贴在哪，补底色不算内容。"""
    sw, sh = size
    scale = min(W / sw, H / sh)
    w, h = max(2, round(sw * scale)), max(2, round(sh * scale))
    x0, y0 = (W - w) // 2, (H - h) // 2
    return x0, y0, x0 + w, y0 + h


@pytest.mark.parametrize("size", [(1600, 1000), (2582, 1550), (1280, 720), (900, 1400)])
def test_fit_keeps_every_edge_of_the_window(size):
    """不管窗口是宽是窄，四条边都得留在画面里，只允许两侧/上下补底色。"""
    fitted = RunRecorder._fit(_framed(*size))
    assert fitted.size == (W, H)

    pixels = fitted.load()
    x0, y0, x1, y1 = _content_box(size)
    assert _has_red_band(pixels, (x0, y0, x1, y0 + 12)), "上边被裁"
    assert _has_red_band(pixels, (x0, y1 - 12, x1, y1)), "下边被裁"
    assert _has_red_band(pixels, (x0, y0, x0 + 12, y1)), "左边被裁"
    assert _has_red_band(pixels, (x1 - 12, y0, x1, y1)), "右边被裁"


def test_fit_pads_without_stretching():
    """16:10 的窗口放进 16:9 画布，只应左右补底色，不该把画面拉变形。"""
    fitted = RunRecorder._fit(_framed(1600, 1000))
    pixels = fitted.load()
    # 贴图区域之外的像素是补的底色，不是白色内容
    assert pixels[2, H // 2] == (11, 18, 32)
    assert pixels[W - 3, H // 2] == (11, 18, 32)


@pytest.mark.skipif(sys.platform != "win32", reason="窗口测量只在 Windows 上成立")
def test_window_rect_matches_captured_bitmap():
    """DPI 感知生效时，量到的窗口尺寸与实际拿到的位图尺寸必须一致。

    不一致就说明又在拿"逻辑像素"去开位图，画面必然缺一块。
    """
    from citation_agent.recording import window_grab

    assert window_grab.available()
    assert window_grab.dpi_state()["awareness"] in {
        "per-monitor-v2",
        "per-monitor",
        "system",
        "unavailable",
    }
    windows = window_grab.list_windows()
    if not windows:
        pytest.skip("当前没有可见窗口")
    hwnd = windows[0][0]
    shot = window_grab.grab(hwnd)
    if shot is None:
        pytest.skip("该窗口抓不到（可能最小化）")
    assert shot.size == window_grab.window_size(hwnd)
