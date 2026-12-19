"""按窗口抓帧：被别的窗口盖住、人在干别的事时也能录到页面本身。

屏幕抓取只能拿到"最上面那一层"，录网页就得把浏览器杵到最前面，等于抢走桌面。
这里换 PrintWindow 直接向目标窗口要一份位图——窗口在后面被遮住也能拿到内容，
所以录像可以退到后台，不占用户的操作面。

边界：窗口最小化时 Chromium 往往返回全黑，此时返回 None 由调用方记一笔跳过，
而不是拿一张黑图冒充"录到了"。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image

PW_RENDERFULLCONTENT = 0x00000002

# ---------------------------------------------------------------- DPI 感知
# GetWindowRect 的返回值取决于本进程的 DPI 感知级别：DPI-unaware 的进程拿到的是
# 按系统缩放比折回的逻辑像素（150% 下 2582×1550 的窗口只报 1721×1033），而
# PrintWindow 是按窗口真实尺寸往这块小位图上画的——结果只有窗口左上角被拍进来，
# 右侧栏与底部日志整条丢失。所以在任何测量之前先把感知设成 per-monitor v2。
_DPI_AWARENESS = "unknown"


def _enable_dpi_awareness() -> str:
    """返回最终生效的感知级别；已经在 manifest 里声明过就如实报告，不改写。"""
    if _user32 is None:
        return "unavailable"
    try:
        # -4 = DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:
        # 2 = PROCESS_PER_MONITOR_DPI_AWARE（Win8.1 起）
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) in (0, -2147024891):
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        if _user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass
    return "unaware"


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
    _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    _user32.GetDpiForWindow.restype = wintypes.UINT

    _DPI_AWARENESS = _enable_dpi_awareness()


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


def dpi_state() -> dict:
    """把感知级别与主屏分辨率记进录像元数据，方便事后判断画面为什么是这个尺寸。"""
    info = {"awareness": _DPI_AWARENESS}
    if _user32 is not None:
        info["screen"] = [_user32.GetSystemMetrics(0), _user32.GetSystemMetrics(1)]
    return info


def window_dpi(hwnd: int | None) -> int:
    if _user32 is None or not hwnd:
        return 0
    try:
        return int(_user32.GetDpiForWindow(hwnd))
    except (AttributeError, OSError):
        return 0


def list_windows(include_hidden: bool = False) -> list[tuple[int, str]]:
    """所有有标题的顶层窗口，按 z 序（前面的在前）。

    `include_hidden=True` 用于找自己刚起的录制窗口：--start-minimized 起的窗口在
    还原之前不算"可见"，但仍要能被找到，否则等待逻辑会以为它没出现。
    """
    if _user32 is None:
        return []
    out: list[tuple[int, str]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lparam):
        if include_hidden or _user32.IsWindowVisible(hwnd):
            length = _user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                _user32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value.strip():
                    out.append((int(hwnd), buf.value))
        return True

    _user32.EnumWindows(_cb, 0)
    return out


def find_window(
    needle: str | list[str] | tuple[str, ...], include_hidden: bool = False
) -> int | None:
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
    windows = list_windows(include_hidden=include_hidden)
    for piece in needles:
        for hwnd, title in windows:
            if piece in title.lower():
                return hwnd
    return None


def find_windows(needle: str | list[str] | tuple[str, ...]) -> list[tuple[int, str]]:
    """所有标题命中任一候选片段的窗口，按片段优先级排列（同一片段内保持 z 序）。"""
    if isinstance(needle, str):
        needles = [needle]
    else:
        needles = list(needle or [])
    needles = [str(n).strip().lower() for n in needles if str(n or "").strip()]
    windows = list_windows()
    out: list[tuple[int, str]] = []
    seen: set[int] = set()
    for piece in needles:
        for hwnd, title in windows:
            if hwnd in seen:
                continue
            if piece in title.lower():
                out.append((hwnd, title))
                seen.add(hwnd)
    return out


def pick_live_window(needle, *, probe_seconds: float = 2.5) -> tuple[int | None, list[dict]]:
    """在候选窗口里挑"正在变化"的那一个。

    浏览器一个窗口只有一个活动标签，标题也只跟着活动标签走：运行页和看板常常在同一个
    Edge 的不同标签里，按标题命中的可能是静态看板，录下来就是 722 帧一模一样的画面。
    这里对每个候选隔 `probe_seconds` 取两张图比差异，差异最大的那个才是活的界面；
    全都不变时退回标题优先级的第一个，并在各自条目里写明。
    """
    candidates = find_windows(needle)
    rows: list[dict] = []
    best_hwnd, best_diff = None, -1.0
    first_ok: int | None = None
    for hwnd, title in candidates:
        first = grab(hwnd)
        if first is None and ensure_capturable(hwnd):
            first = grab(hwnd)
        if first is None:
            rows.append({"title": title, "diff": None, "note": "抓不到画面"})
            continue
        if first_ok is None:
            first_ok = hwnd
        time.sleep(probe_seconds)
        second = grab(hwnd)
        if second is None:
            rows.append({"title": title, "diff": None, "note": "第二次抓帧失败"})
            continue
        diff = _mean_abs_diff(first, second)
        rows.append({"title": title, "diff": round(diff, 3)})
        if diff > best_diff:
            best_hwnd, best_diff = hwnd, diff
    if best_hwnd is not None and best_diff < 0.001:
        # 全都没变化：多半在等页面刷新或切错了标签，保留能抓到画面的第一个
        return first_ok, rows
    return best_hwnd, rows


def _mean_abs_diff(a: Image.Image, b: Image.Image) -> float:
    """两图的差异占比（0–1）：灰化后统计变化超过 8 个灰阶的像素比例。

    用"平均亮度差"会低估活页面：进度条和计数只占很小一块，全图均值只有 0.001，
    跟静止页几乎分不开。改成看"有多少像素变了"，静态页严格是 0。
    """
    import numpy as np

    if a.size != b.size:
        return 1.0
    la = np.asarray(a.convert("L"), dtype=np.int16)
    lb = np.asarray(b.convert("L"), dtype=np.int16)
    return float((np.abs(la - lb) > 8).mean())


# 同一个进程里除了浏览器主窗口，还有输入法、提示框这类占位窗口：标题就叫 "Default IME"，
# 尺寸很小。只按 pid 抓会先抓到它们，PrintWindow 拿到的是空白，整轮录空。
_PLACEHOLDER_TITLES = ("default ime", "msctfime ui", "ime")


def find_own_window(
    pid: int,
    hints: str | list[str] | tuple[str, ...] = (),
    *,
    deadline: float = 12.0,
    min_size: tuple[int, int] = (400, 300),
) -> int | None:
    """在自己刚起的进程里找它的浏览器窗口，找不到就等到超时。

    过滤条件缺一不可：同一 pid、有标题、标题不是输入法一类占位窗口、尺寸像正常窗口。
    标题命中 `hints` 的优先；都没有命中时退回第一个合格的窗口（app 窗口标题会随页面变）。
    """
    if isinstance(hints, str):
        needles = [hints.strip().lower()] if hints.strip() else []
    else:
        needles = [str(h).strip().lower() for h in (hints or []) if str(h or "").strip()]
    end = time.time() + max(1.0, float(deadline))
    fallback: int | None = None
    while time.time() < end:
        for hwnd, title in list_windows(include_hidden=True):
            if window_pid(hwnd) != pid:
                continue
            low = title.strip().lower()
            if not low or low in _PLACEHOLDER_TITLES:
                continue
            width, height = window_size(hwnd)
            if width < min_size[0] or height < min_size[1]:
                continue
            if any(piece in low for piece in needles):
                return hwnd
            if fallback is None:
                fallback = hwnd
        if fallback is not None:
            return fallback
        time.sleep(0.4)
    return None


def window_pid(hwnd: int | None) -> int:
    """窗口所属进程：自己起的录制窗口只会属于自己那个进程，避免误抓用户开的同标题窗口。"""
    if _user32 is None or not hwnd:
        return 0
    pid = wintypes.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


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
