"""按窗口抓帧：被别的窗口盖住、人在干别的事时也能录到页面本身。

屏幕抓取只能拿到"最上面那一层"，录网页就得把浏览器杵到最前面，等于抢走桌面。
这里换 PrintWindow 直接向目标窗口要一份位图——窗口在后面被遮住也能拿到内容，
所以录像可以退到后台，不占用户的操作面。

边界：窗口最小化时 Chromium 往往返回全黑，此时返回 None 由调用方记一笔跳过，
而不是拿一张黑图冒充"录到了"。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from pathlib import Path

from PIL import Image

PW_RENDERFULLCONTENT = 0x00000002


class _RECT(ctypes.Structure):
    _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                ("right", wintypes.LONG), ("bottom", wintypes.LONG)]


_user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
_gdi32 = ctypes.windll.gdi32 if hasattr(ctypes, "windll") else None

if _user32 is not None:  # 只声明用到的那几个，避免 64 位句柄被截断
    _user32.EnumWindows.argtypes = [ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM), wintypes.LPARAM]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    _user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    _user32.GetWindowDC.restype = wintypes.HDC
    _user32.GetWindowDC.argtypes = [wintypes.HWND]
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                                 ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT]
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
    ]


SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
HWND_BOTTOM = 1


def ensure_capturable(hwnd: int | None) -> bool:
    """把被最小化/隐藏的窗口还原成可抓状态，但不激活、不压到别人前面。

    最小化的 Chromium 窗口 PrintWindow 只能拿到全黑；这里用 SW_SHOWNOACTIVATE 还原，
    再把它按到 z 序底部，用户当前在用的窗口仍在最上面，焦点也不动。
    """
    if _user32 is None or not hwnd or not _user32.IsWindow(hwnd):
        return False
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
    _user32.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                        SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
    return not _user32.IsIconic(hwnd)


def available() -> bool:
    return _user32 is not None


def list_windows() -> list[tuple[int, str]]:
    """所有可见且有标题的顶层窗口，按 z 序（前面的在前）。"""
    if _user32 is None:
        return []
    out: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lparam):
        if _user32.IsWindowVisible(hwnd):
            length = _user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                _user32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value.strip():
                    out.append((int(hwnd), buf.value))
        return True

    _user32.EnumWindows(_cb, 0)
    return out


def find_window(needle: str | list[str] | tuple[str, ...]) -> int | None:
    """按标题片段找窗口；传多个片段时按优先级依次尝试。

    页面标题会随看板/启动台切换而变（"Citation Agent" 只是其中一种），
    单个片段一旦对不上就整轮录空，所以这里允许给一串候选。
    """
    if isinstance(needle, str):
        needles = [needle]
    else:
        needles = list(needle or [])
    needles = [str(n).strip().lower() for n in needles if str(n or "").strip()]
    if not needles:
        return None
    windows = list_windows()
    for piece in needles:
        for hwnd, title in windows:
            if piece in title.lower():
                return hwnd
    return None


def title_of(hwnd: int | None) -> str:
    """取窗口标题，供 recording.json 记录到底录的是哪个窗口。"""
    if _user32 is None or not hwnd or not _user32.IsWindow(hwnd):
        return ""
    length = _user32.GetWindowTextLengthW(hwnd)
    if length <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def window_size(hwnd: int) -> tuple[int, int]:
    rect = _RECT()
    if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return 0, 0
    return max(0, rect.right - rect.left), max(0, rect.bottom - rect.top)


def grab(hwnd: int) -> Image.Image | None:
    """PrintWindow 拿一张全彩位图；窗口被遮住没关系，最小化时通常拿不到，返回 None。"""
    if _user32 is None or not hwnd or not _user32.IsWindow(hwnd):
        return None
    if _user32.IsIconic(hwnd):
        return None
    width, height = window_size(hwnd)
    if width < 64 or height < 64:
        return None

    screen_dc = _user32.GetWindowDC(hwnd)
    if not screen_dc:
        return None
    mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
    bmp = _gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    if not mem_dc or not bmp:
        if mem_dc:
            _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(hwnd, screen_dc)
        return None
    old = _gdi32.SelectObject(mem_dc, bmp)
    try:
        ok = _user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        if not ok:
            return None
        header = _BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        header.biWidth = width
        header.biHeight = -height  # 负高度=自上而下，省一次翻转
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0  # BI_RGB
        buffer = ctypes.create_string_buffer(width * height * 4)
        got = _gdi32.GetDIBits(mem_dc, bmp, 0, height, buffer, ctypes.byref(header), 0)
        if not got:
            return None
        image = Image.frombuffer("RGBA", (width, height), buffer, "raw", "BGRA", 0, 1)
        return image.convert("RGB")
    finally:
        _gdi32.SelectObject(mem_dc, old)
        _gdi32.DeleteObject(bmp)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(hwnd, screen_dc)


def looks_blank(image: Image.Image, sample: int = 32) -> bool:
    """全黑/全白判定：最小化或合成失败的窗口会给出纯色，别当成真实画面。"""
    small = image.resize((sample, sample))
    colors = small.getcolors(maxcolors=sample * sample) or []
    return len(colors) <= 1


def save_debug(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
