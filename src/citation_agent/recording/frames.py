"""把一轮运行的进度快照画成一帧 1280×720 的画面。

为什么自己画而不是截屏：一次运行是独立子进程，可能跑在后台、锁屏或远程会话里，
抓屏在这些场景下拿不到东西；而 progress.json 与 run.log 是这次运行自己写下的，
按它们逐帧重绘，得到的是"这次运行真实走过的过程"，不掺任何手工补的数字。

这里只读文件、只画图，不做任何判定，也不改运行状态。
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any, Iterable

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720

BG = (11, 18, 32)
PANEL = (17, 26, 43)
LINE = (32, 45, 68)
TEXT = (226, 232, 240)
MUTED = (148, 163, 184)
ACCENT = (79, 140, 255)
OK = (52, 211, 153)
WARN = (251, 191, 36)
ERR = (248, 113, 113)

_STAGE_ORDER = ["prepare", "select", "collect", "read", "aggregate", "publish"]
_STAGE_SHORT = {
    "prepare": "取数",
    "select": "代表作",
    "collect": "召回",
    "read": "读全文",
    "aggregate": "聚合",
    "publish": "产物",
}

_FONT_DIRS = [Path(r"C:\Windows\Fonts"), Path("/usr/share/fonts"), Path("/System/Library/Fonts")]
_CJK_CANDIDATES = ["msyh.ttc", "msyhbd.ttc", "simhei.ttf", "PingFang.ttc", "NotoSansCJK-Regular.ttc"]
_MONO_CANDIDATES = ["consola.ttf", "DejaVuSansMono.ttf", "Menlo.ttc"]


def _find_font(candidates: Iterable[str]) -> str | None:
    for name in candidates:
        for base in _FONT_DIRS:
            path = base / name
            if path.is_file():
                return str(path)
    return None


_CJK = _find_font(_CJK_CANDIDATES)
_MONO = _find_font(_MONO_CANDIDATES) or _CJK


def _font(size: int, mono: bool = False) -> ImageFont.FreeTypeFont:
    path = _MONO if mono else _CJK
    if path:
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _fmt_seconds(value: Any) -> str:
    try:
        total = int(float(value or 0))
    except (TypeError, ValueError):
        total = 0
    if total < 60:
        return f"{total} 秒"
    return f"{total // 60} 分 {total % 60:02d} 秒"


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: int, limit: int = 2) -> list[str]:
    """按像素宽度折行：中文没有空格，只能逐字累加。"""
    rows: list[str] = []
    line = ""
    for ch in str(text):
        if font.getlength(line + ch) <= width:
            line += ch
            continue
        rows.append(line)
        line = ch
        if len(rows) >= limit:
            break
    if line and len(rows) < limit:
        rows.append(line)
    if rows and len(rows) == limit and font.getlength(rows[-1]) > width - 12:
        rows[-1] = rows[-1][:-1] + "…"
    return rows or [""]


# 这几个符号在微软雅黑里没有字形，直接画会出方框，换成同义的可用字符
_SAFE_GLYPH = str.maketrans({"▸": "›", "✓": "√", "✗": "×", "●": "•"})


def _pick(ch: str, mono: ImageFont.FreeTypeFont, cjk: ImageFont.FreeTypeFont) -> ImageFont.FreeTypeFont:
    """等宽字体基本不带汉字，按字符各用各的字形，日志才不会出现方框。"""
    return mono if ord(ch) < 128 else cjk


def _fit_mixed(text: str, mono: ImageFont.FreeTypeFont, cjk: ImageFont.FreeTypeFont, width: int) -> str:
    total = 0.0
    kept: list[str] = []
    for ch in str(text):
        advance = _pick(ch, mono, cjk).getlength(ch)
        if total + advance > width:
            return "".join(kept)
        kept.append(ch)
        total += advance
    return "".join(kept)


def _draw_mixed(
    d: ImageDraw.ImageDraw,
    x: float,
    y: float,
    text: str,
    mono: ImageFont.FreeTypeFont,
    cjk: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
) -> None:
    for ch in text:
        font = _pick(ch, mono, cjk)
        d.text((x, y), ch, font=font, fill=fill)
        x += font.getlength(ch)


def _status_color(status: str) -> tuple[int, int, int]:
    return {"done": OK, "failed": ERR, "interrupted": WARN}.get(str(status or ""), ACCENT)


def _status_text(status: str) -> str:
    return {"running": "运行中", "done": "已完成", "failed": "已中止", "interrupted": "已中断"}.get(
        str(status or ""), str(status or "")
    )


def render_frame(
    state: dict[str, Any],
    log_lines: list[str],
    meta: dict[str, Any],
) -> Image.Image:
    """state 来自 progress.json；log_lines 是 run.log 的末尾若干行。"""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    f_brand = _font(19)
    f_small = _font(15)
    f_run = _font(15, mono=True)
    f_stage = _font(38)
    f_big = _font(30)
    f_body = _font(17)
    f_chip = _font(14)
    f_mono = _font(14, mono=True)
    f_cjk_small = _font(14)

    # ---------------------------------------------------------------- 顶栏
    d.rectangle([0, 0, W, 62], fill=PANEL)
    d.rectangle([0, 62, W, 63], fill=LINE)
    d.text((28, 20), "Citation Agent", font=f_brand, fill=TEXT)
    d.text((168, 23), "· 运行实录", font=f_small, fill=MUTED)

    run_id = str(meta.get("run_id") or "")
    title_w = f_run.getlength(run_id)
    d.text((W - 28 - title_w, 23), run_id, font=f_run, fill=MUTED)

    # ---------------------------------------------------------------- 学者与口径
    left = 28
    d.text((left, 82), str(meta.get("scholar") or "—"), font=f_big, fill=TEXT)
    sub = str(meta.get("mode_label") or "")
    if sub:
        d.text((left, 120), sub, font=f_body, fill=MUTED)

    status = str(state.get("status") or "running")
    color = _status_color(status)
    tag = _status_text(status)
    badge_w = f_body.getlength(tag) + 26
    d.rounded_rectangle([W - 28 - badge_w, 86, W - 28, 116], radius=15, fill=color)
    d.text((W - 28 - badge_w + 13, 92), tag, font=f_body, fill=(11, 18, 32))

    elapsed = state.get("elapsed_seconds")
    d.text((left, 148), f"已用 {_fmt_seconds(elapsed)}", font=f_small, fill=MUTED)
    eta = state.get("eta_seconds")
    if eta:
        d.text((left + 130, 148), f"预计还需 {_fmt_seconds(eta)}", font=f_small, fill=MUTED)

    # ---------------------------------------------------------------- 当前阶段
    stage_label = str(state.get("stage_label") or "准备中")
    idx = int(state.get("stage_index") or 0)
    total_stage = int(state.get("stage_total") or len(_STAGE_ORDER))
    d.text((left, 176), f"[{idx}/{total_stage}] {stage_label}", font=f_stage, fill=TEXT)

    percent = float(state.get("percent") or 0.0)
    pct_text = f"{percent:.1f}%"
    pct_w = f_big.getlength(pct_text)
    d.text((W - 28 - pct_w, 186), pct_text, font=f_big, fill=color)

    # 进度条
    bar_x0, bar_x1 = left, W - 28
    bar_y0, bar_y1 = 240, 260
    d.rounded_rectangle([bar_x0, bar_y0, bar_x1, bar_y1], radius=10, fill=(24, 35, 56))
    filled = bar_x0 + max(0, min(bar_x1 - bar_x0, int((bar_x1 - bar_x0) * percent / 100)))
    if filled > bar_x0 + 10:
        d.rounded_rectangle([bar_x0, bar_y0, filled, bar_y1], radius=10, fill=color)

    # ---------------------------------------------------------------- 六阶段清单
    records = {str(r.get("stage")): float(r.get("seconds") or 0) for r in (state.get("records") or [])}
    chip_x = left
    chip_y = 284
    for i, key in enumerate(_STAGE_ORDER[:(total_stage or len(_STAGE_ORDER))], start=1):
        if key in records:
            mark, fill, fg = "✓", (22, 48, 40), OK
        elif i == idx:
            mark, fill, fg = "●", (22, 36, 64), ACCENT
        else:
            mark, fill, fg = "○", (22, 30, 46), MUTED
        text = f"{mark} {_STAGE_SHORT.get(key, key)}"
        if key in records:
            text += f" {_fmt_seconds(records[key])}"
        text = text.translate(_SAFE_GLYPH)
        w = f_chip.getlength(text) + 22
        d.rounded_rectangle([chip_x, chip_y, chip_x + w, chip_y + 30], radius=8, fill=fill)
        d.text((chip_x + 11, chip_y + 7), text, font=f_chip, fill=fg)
        chip_x += w + 8

    # ---------------------------------------------------------------- 计数
    counters = state.get("counters") or {}
    if isinstance(counters, dict) and counters:
        chip_x = left
        chip_y = 326
        for name, value in list(counters.items())[:8]:
            text = f"{name} {value}"
            w = f_chip.getlength(text) + 20
            if chip_x + w > W - 28:
                break
            d.rounded_rectangle([chip_x, chip_y, chip_x + w, chip_y + 26], radius=7, fill=(23, 33, 52))
            d.text((chip_x + 10, chip_y + 5), text, font=f_chip, fill=MUTED)
            chip_x += w + 7

    # ---------------------------------------------------------------- 当前说明
    message = str(state.get("message") or "")
    note = str(state.get("note") or "")
    y = 366
    if message:
        for line in _wrap(message, f_body, W - 56, limit=2):
            d.text((left, y), line, font=f_body, fill=TEXT)
            y += 24
    if note:
        d.text((left, y), f"（{note}）", font=f_small, fill=MUTED)

    # ---------------------------------------------------------------- 日志
    panel_top = 432
    d.rounded_rectangle([20, panel_top, W - 20, H - 20], radius=12, fill=PANEL, outline=LINE)
    d.text((36, panel_top + 12), "run.log", font=f_run, fill=MUTED)
    body_y = panel_top + 40
    max_lines = (H - 20 - body_y) // 22
    tail = [ln for ln in (log_lines or []) if ln.strip()][-max_lines:]
    log_w = W - 20 - 36 - 24
    for line in tail:
        shown = _fit_mixed(line.rstrip().translate(_SAFE_GLYPH), f_mono, f_cjk_small, log_w)
        color_line = TEXT
        if line.startswith("▸"):
            color_line = ACCENT
        elif line.startswith("✓"):
            color_line = OK
        elif line.startswith("✗"):
            color_line = ERR
        if not shown:
            body_y += 22
            continue
        if len(shown) < len(line.rstrip()):
            shown = shown[:-1] + "…"
        _draw_mixed(d, 36, body_y, shown, f_mono, f_cjk_small, color_line)
        body_y += 22

    # 右上角时间戳：录像本身要能自证是哪一刻
    stamp = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(meta.get("now") or time.time()))
    d.text((W - 28 - f_small.getlength(stamp), 150), stamp, font=f_small, fill=MUTED)
    return img


def draw_log_strip(
    image: Image.Image,
    lines: list[str],
    *,
    limit: int = 6,
    title: str = "run.log",
) -> Image.Image:
    """在画面底部压一条终端样式的日志带，内容是 run.log 的实时尾部。

    窗口模式拍的是浏览器，控制台输出不在画面里；而"这轮是不是真的在跑"最容易
    被质疑的正是过程。把正在追加的日志一起拍进去，画面本身就带时间线与阶段名，
    不需要另附说明。文本原样取自已落盘的文件，不在这里补写任何一行。
    """
    img = image.convert("RGB").copy()
    rows = [row for row in (lines or [])][-max(1, int(limit)):]
    if not rows:
        rows = ["（run.log 尚未写入）"]
    mono = _font(13, mono=True)
    cjk_small = _font(12)
    line_h = 17
    head_h = 20
    pad = 8
    strip_h = head_h + line_h * len(rows) + pad
    top = max(0, img.height - strip_h)
    veil = Image.new("RGB", (img.width, img.height - top), (6, 10, 18))
    img.paste(Image.blend(img.crop((0, top, img.width, img.height)), veil, 0.88), (0, top))
    d = ImageDraw.Draw(img)
    d.line([0, top, img.width, top], fill=(46, 160, 110), width=2)
    _draw_mixed(d, 10, top + 3, f"终端 · tail -f {title}", mono, cjk_small, (120, 220, 170))
    for i, row in enumerate(rows):
        text = _fit_mixed(row.translate(_SAFE_GLYPH), mono, cjk_small, img.width - 20)
        _draw_mixed(d, 10, top + head_h + i * line_h, text, mono, cjk_small, (198, 224, 190))
    return img


def png_bytes(img: Image.Image) -> bytes:
    import io

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=False)
    return buf.getvalue()


def log_tail(path: Path, limit: int = 12) -> list[str]:
    """读 run.log 末尾，解不出来就按 cp936 再试一次（Windows 子进程的默认编码）。"""
    try:
        raw = path.read_bytes()
    except OSError:
        return []
    text = ""
    for codec in ("utf-8", "cp936"):
        try:
            text = raw.decode(codec)
            break
        except UnicodeDecodeError:
            continue
    if not text:
        text = raw.decode("utf-8", errors="replace")
    return text.splitlines()[-limit:]


def font_report() -> dict[str, str]:
    """给 recording.json 留个底：用的是哪个字体，换机器时好排查字形问题。"""
    return {
        "cjk": os.path.basename(_CJK) if _CJK else "default",
        "mono": os.path.basename(_MONO) if _MONO else "default",
    }
