"""录像线程：运行开始时起，结束时收尾，产物落在本轮输出目录。

设计上的三条约束：
1. 绝不影响主流程——所有异常都吞掉并写进 recording.json，录像失败不能让运行失败；
2. 帧一律用"这一刻文件里真实存在的数字"画，不预填、不后补，所以视频与产物对得上；
3. 长跑要能收住——超过 `max_seconds` 就停止取帧并写明"已截断"，不制造一个无限长的文件。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .frames import H, W, draw_log_strip, font_report, log_tail, render_frame

RECORD_MODES = ("off", "render", "window", "screen")
VIDEO_NAME = "run_recording.mp4"
META_NAME = "recording.json"
# window 模式的兜底标题片段：页面切到看板/启动台时标题里不再有 "Citation Agent"
WINDOW_TITLE_HINTS = ("Citation Agent", "代表作", "看板", "启动台", "用户配置")
# 录不到活动页面时另开一个专供录制的窗口：按顺序试，谁先出窗口用谁。
# 只写 Edge 不够用：Edge 在后台更新或残留后台进程占着单例时，新进程能起来却
# 一个窗口都不建（表现为"另开的录制窗口没出现"，整轮录空）。Chrome 的 --app 同形。
BROWSER_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
)
DEFAULT_RECORD_URL = "http://127.0.0.1:8914/launcher.html#progress-card"


class _Writer:
    """mp4 写入器；装不上编码器时退回逐帧 PNG，并在元数据里说明原因。"""

    def __init__(self, path: Path, fps: float) -> None:
        self.path = path
        self.fps = fps
        self.frames = 0
        self.note = ""
        self._writer = None
        self._png_dir: Path | None = None
        try:
            import imageio.v2 as imageio

            self._writer = imageio.get_writer(
                str(path),
                fps=float(fps),
                codec="libx264",
                quality=8,
                macro_block_size=1,
                ffmpeg_log_level="error",
                output_params=["-pix_fmt", "yuv420p"],
            )
        except Exception as exc:  # noqa: BLE001 - 编码器缺失不该拦住运行
            self.note = f"mp4 编码不可用（{type(exc).__name__}: {str(exc)[:120]}），改为逐帧 PNG"
            self._png_dir = path.with_name("recording_frames")
            self._png_dir.mkdir(parents=True, exist_ok=True)

    def write(self, image) -> None:
        self.frames += 1
        if self._writer is not None:
            try:
                self._writer.append_data(_even(image))
                return
            except Exception as exc:  # noqa: BLE001 - 中途坏掉就转 PNG 兜底
                self.note = f"写帧失败（{type(exc).__name__}），改为逐帧 PNG"
                try:
                    self._writer.close()
                except Exception:  # noqa: BLE001
                    pass
                self._writer = None
                self._png_dir = self.path.with_name("recording_frames")
                self._png_dir.mkdir(parents=True, exist_ok=True)
        assert self._png_dir is not None
        image.save(self._png_dir / f"frame_{self.frames:05d}.png")

    def close(self) -> None:
        if self._writer is not None:
            try:
                self._writer.close()
            except Exception as exc:  # noqa: BLE001
                self.note = self.note or f"收尾失败（{type(exc).__name__}）"
            finally:
                self._writer = None


def _has_content(image, min_colors: int = 12) -> bool:
    """标题栏以下是否已经画出内容。

    Chromium 起窗口后先给一版纯色底（标题栏 + 灰白空页），这时录到的头几秒是空白，
    既不像"进入结果页"，也浪费片长。按缩略图的颜色数判断有没有真的排版出来：
    空页只有背景色、边框几种，成页至少十几种。
    """
    width, height = image.size
    box = (10, min(40, height // 4), max(20, width - 10), max(60, height - 20))
    small = image.crop(box).convert("RGB").resize((64, 36))
    colors = small.getcolors(maxcolors=64 * 36) or []
    return len(colors) >= min_colors


def _url_reachable(url: str, timeout: float = 3.0) -> bool:
    """本机服务上的页面是否真的能打开；不可达就别录进片尾。"""
    import urllib.request

    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:  # noqa: S310 - 只探本机回环
            return 200 <= int(getattr(resp, "status", 200)) < 400
    except Exception:  # noqa: BLE001 - 探不通就当不可用
        return False


def _even(image):
    """libx264 要求偶数宽高；render 帧本来就是偶数，screen 帧裁一下。"""
    import numpy as np

    arr = np.asarray(image.convert("RGB"))
    h, w = arr.shape[:2]
    return arr[: h - (h % 2), : w - (w % 2)]


def _pick_body_indices(body: int, want_body: int) -> list[int]:
    """把 `want_body` 帧均匀铺在 `body` 帧上，保证取到的帧数正好是 `want_body`。

    以前用 `index % stride` 抽帧，帧数只能是 `ceil(body/stride)`，整数 stride 使得
    目标 300 秒的副本实际只有 286 秒，差出来的十几秒白丢。改成按比例定位：取第
    `round(i*(body-1)/(want_body-1))` 帧，首末两帧都在，总数正好够。
    """
    if body <= 0:
        return []
    if want_body >= body:
        return list(range(body))
    if want_body == 1:
        return [0]
    step = (body - 1) / (want_body - 1)
    return sorted({int(round(i * step)) for i in range(want_body)})


def write_timelapse_copy(
    src: Path,
    out: Path,
    *,
    fps: float,
    body_frames: int,
    total_frames: int,
    want_body: int,
) -> dict[str, Any]:
    """从已封口的原片重编码一份定长副本：过程等距抽帧，片尾整段原速保留。

    只抽帧、不重排时间戳、不插重复帧，副本里每一帧都是原片里真实录到的一帧，
    所以能跟原片逐帧对上。
    """
    import imageio.v2 as imageio

    body = max(0, int(body_frames))
    total = max(body, int(total_frames))
    picks = _pick_body_indices(body, max(1, int(want_body)))
    keep = set(picks)
    written = body_kept = tail_kept = 0
    reader = imageio.get_reader(str(src))
    writer = imageio.get_writer(
        str(out),
        fps=float(fps),
        codec="libx264",
        quality=8,
        macro_block_size=1,
        ffmpeg_log_level="error",
        output_params=["-pix_fmt", "yuv420p"],
    )
    try:
        for index, data in enumerate(reader):
            if index < body:
                if index not in keep:
                    continue
                body_kept += 1
            else:
                tail_kept += 1
            writer.append_data(data)
            written += 1
    finally:
        writer.close()
        reader.close()
    stride = round(body / len(picks), 1) if picks else 1.0
    return {
        "written": written,
        "body_kept": body_kept,
        "tail_kept": tail_kept,
        "stride": stride,
        "total_frames": total,
    }


class RunRecorder(threading.Thread):
    def __init__(
        self,
        out_dir: Path,
        *,
        mode: str = "render",
        fps: float = 2.0,
        max_seconds: float = 2400.0,
        meta: dict[str, Any] | None = None,
        window_title: str = "",
        target_seconds: float = 0.0,
        result_seconds: float = 0.0,
        hold_seconds: float = 0.0,
        results_url: str = "",
        log_overlay: bool = True,
        log_lines: int = 6,
    ) -> None:
        super().__init__(daemon=True, name="run-recorder")
        self.out_dir = Path(out_dir)
        self.requested_mode = mode if mode in RECORD_MODES else "off"
        self.mode = self.requested_mode
        # window 模式：按标题找浏览器窗口，用 PrintWindow 取图，窗口被遮住照样能录
        self.window_title = (window_title or "").strip()
        # 页面标题会随看板/启动台切换变，配置里的片段排在前面，其余作兜底
        self.window_hints = tuple(
            [self.window_title] if self.window_title else []
        ) + WINDOW_TITLE_HINTS
        self._hwnd: int | None = None
        self._window_seen = ""
        self._geometry: dict[str, Any] = {}
        self._candidates: list[dict] = []
        self._last_thumb: bytes | None = None
        self._still = 0
        self._still_noted = False
        self._rehomed = False
        # 专供录制的窗口（另开的 edge app 窗口）：跑完要收掉，不留垃圾进程
        self._spawned_window = False
        self._spawn_proc: subprocess.Popen | None = None
        self._spawn_profile: Path | None = None
        self.record_url = os.environ.get("CITATION_RECORD_URL") or DEFAULT_RECORD_URL
        # 收尾阶段给结果页留的秒数：0 表示不录结果页
        self.result_seconds = max(0.0, min(60.0, float(result_seconds or 0)))
        self.results_url = (results_url or "").strip()
        self._result_hwnd: int | None = None
        self._result_proc: subprocess.Popen | None = None
        self._result_profile: Path | None = None
        self._result_frames = 0
        self._result_span = 0.0
        # 尾帧停留：最后一帧原样重复几秒，交作业的人一眼能看清结论页
        self.hold_seconds = max(0.0, min(60.0, float(hold_seconds or 0)))
        self._last_frame = None
        # 主体帧数（主循环录到的）；其后的帧算片尾，压缩副本不参与抽帧
        self._body_frames = 0
        self._hold_frames = 0
        # 定长副本：把成片按等距抽帧重写一份，原片保留
        self.target_seconds = max(0.0, float(target_seconds or 0))
        self.timelapse: dict[str, Any] = {}
        # 画面底部叠加 run.log 实时尾部（只有窗口/抓屏模式有真实界面可叠）
        self.log_overlay = bool(log_overlay)
        self.log_lines = max(1, min(12, int(log_lines or 6)))
        self.missed = 0
        self.fps = max(0.5, min(10.0, float(fps or 3.0)))
        self.max_seconds = max(5.0, float(max_seconds or 14400.0))
        self.meta = dict(meta or {})
        self.meta.setdefault("run_id", self.out_dir.name)
        self._stop_event = threading.Event()
        self.started_at = 0.0
        self.finished_at = 0.0
        self.frames = 0
        self.notes: list[str] = []
        self.path = self.out_dir / VIDEO_NAME
        self._writer: _Writer | None = None

    # ---------------------------------------------------------------- 线程体
    def run(self) -> None:  # pragma: no cover - 线程体在集成测试里覆盖
        if self.requested_mode == "off":
            return
        self.out_dir.mkdir(parents=True, exist_ok=True)
        if self.requested_mode == "window":
            try:
                self._hwnd = self._pick_target_window()
            except Exception as exc:  # noqa: BLE001 - 选窗口失败不该拦住运行
                self.notes.append(f"选录制窗口失败：{type(exc).__name__}")
        # 开窗口本身要几秒（起 Edge、等首屏画出来）。计时从现在开始，
        # 否则 max_seconds 不给足时，刚起完窗口就已经"超时"，一帧都录不到。
        self.started_at = time.time()
        self._writer = _Writer(self.path, self.fps)
        if self._writer.note:
            self.notes.append(self._writer.note)
        interval = 1.0 / self.fps
        next_at = time.monotonic()
        try:
            while not self._stop_event.is_set():
                elapsed = time.time() - self.started_at
                if elapsed > self.max_seconds:
                    self.notes.append(f"已按 {int(self.max_seconds)} 秒上限截断")
                    break
                now = time.monotonic()
                if now < next_at:
                    # 等到下一个取帧点再动，避免空转把 CPU 白烧掉
                    self._stop_event.wait(min(next_at - now, 0.25))
                    continue
                next_at = now + interval
                try:
                    frame = self._grab_frame()
                    if frame is not None:
                        frame = self._stamp(frame)
                        if self.log_overlay and self.mode in ("window", "screen"):
                            frame = self._overlay_log(frame)
                        self._writer.write(frame)
                        self._last_frame = frame
                        self._watch_motion(frame)
                except Exception as exc:  # noqa: BLE001 - 单帧失败跳过
                    if len(self.notes) < 6:
                        self.notes.append(f"取帧失败：{type(exc).__name__}")
            self._body_frames = self._writer.frames
            # 主循环结束后不再取运行画面，改为把结果页面录进片尾
            try:
                self._capture_results()
            except Exception as exc:  # noqa: BLE001 - 片尾失败不影响成片
                self.notes.append(f"结果页收尾失败：{type(exc).__name__}: {str(exc)[:80]}")
            try:
                self._hold_tail()
            except Exception as exc:  # noqa: BLE001 - 停留失败不影响成片
                self.notes.append(f"尾帧停留失败：{type(exc).__name__}")
        finally:
            self.finished_at = time.time()
            self.frames = self._writer.frames if self._writer else 0
            if self._writer is not None:
                self._writer.close()
                if self._writer.note and self._writer.note not in self.notes:
                    self.notes.append(self._writer.note)
            for closer in (self._close_result_window, self._close_spawned_window):
                try:
                    closer()
                except Exception as exc:  # noqa: BLE001 - 关窗口失败不能拦住打包
                    self.notes.append(f"关窗口失败：{type(exc).__name__}")
            # 压缩副本要等原片收尾（moov 写完）之后才能读
            try:
                self._write_timelapse()
            except Exception as exc:  # noqa: BLE001
                self.notes.append(f"定长副本失败：{type(exc).__name__}")
            self._write_meta()

    # ---------------------------------------------------------------- 取帧
    def _grab_frame(self):
        if self.mode == "window":
            frame = self._grab_window()
            if frame is not None:
                return frame
            # 窗口没了或被最小化：这一帧不写，记一笔，别拿黑图凑
            self.missed += 1
            if self._hwnd is None and self.missed >= 10:
                # 一直没找到窗口：再等下去只会得到空文件，退回重绘至少能交出一段过程
                self.mode = "render"
                self.notes.append("连续 10 帧没找到可录窗口，已改为按进度重绘")
            return None
        if self.mode == "screen":
            frame = self._grab_screen()
            if frame is not None:
                return frame
            self.mode = "render"
            self.notes.append("抓屏不可用（无桌面会话或被拒绝），已改为按进度重绘")
        return self._render_frame()

    # ---------------------------------------------------------------- 目标窗口
    def _pick_target_window(self) -> int | None:
        """先用现成的窗口；都不是"活"的，就另开一个专供录制。

        浏览器一个窗口只画活动标签：运行页在看板窗口的另一个标签里时，标题命中的那个
        是静态看板，录满一轮全是同一帧。已有窗口里挑不出在刷新的，就自己开一个显示
        运行页的 app 窗口（最小化后再压到最底层，不抢焦点），保证录到的是运行中的界面。
        """
        from . import window_grab

        if not window_grab.available():
            return None
        hwnd, rows = window_grab.pick_live_window(self.window_hints, probe_seconds=1.2)
        self._candidates = rows
        if hwnd and any((r.get("diff") or 0) >= 0.001 for r in rows):
            return hwnd
        spawned = self._spawn_capture_window()
        return spawned or hwnd

    def _spawn_capture_window(self) -> int | None:
        from . import window_grab

        hwnd, proc, profile, exe = self._launch_browser(
            self.record_url, "ca-rec-", self.window_hints, deadline=7.0
        )
        if hwnd is None:
            self.notes.append("另开的录制窗口没出现（Edge/Chrome 都没给出窗口），回退到已有窗口")
            return None
        self._spawn_proc, self._spawn_profile = proc, profile
        # 还原但不激活，并压到 z 序底部：用户当前的窗口还在最上面
        window_grab.ensure_capturable(hwnd)
        self._spawned_window = True
        self._wait_paint(hwnd, timeout=5.0)
        self.notes.append(f"已另开录制窗口（{Path(exe).stem}，不激活）：{self.record_url}")
        return hwnd

    def _launch_browser(self, url: str, prefix: str, hints, *, deadline: float):
        """按 BROWSER_PATHS 依次起一个 app 窗口，返回第一个真的带窗口的。

        每个候选只等 `deadline` 秒：Chromium 系新起 profile 通常 2–4 秒就出窗口，
        等不到就是这台机器上这个浏览器起不来（后台在更新、被策略拦、单例被占），
        换下一个比干等更划算。返回 (hwnd, proc, profile, exe)。
        """
        from . import window_grab

        tried: list[str] = []
        for exe in BROWSER_PATHS:
            if not Path(exe).is_file():
                continue
            profile = Path(tempfile.mkdtemp(prefix=prefix))
            try:
                proc = subprocess.Popen(
                    [
                        exe,
                        f"--app={url}",
                        "--start-minimized",
                        "--window-size=1920,1080",
                        f"--user-data-dir={profile}",
                        "--no-first-run",
                        "--no-default-browser-check",
                        # 录制的窗口在后台，默认会被 Chromium 判定为被遮挡而降帧，这里关掉
                        "--disable-backgrounding-occluded-windows",
                        "--disable-features=CalculateNativeWinOcclusion",
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                shutil.rmtree(profile, ignore_errors=True)
                tried.append(f"{Path(exe).stem}:起不来")
                continue
            hwnd = window_grab.find_own_window(proc.pid, hints, deadline=deadline)
            if hwnd is not None:
                if tried:
                    self.notes.append("先试的浏览器没给出窗口：" + "、".join(tried))
                return hwnd, proc, profile, exe
            tried.append(f"{Path(exe).stem}:无窗口")
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.kill()
                except OSError:
                    pass
            shutil.rmtree(profile, ignore_errors=True)
        if tried:
            self.notes.append("另开窗口都失败：" + "、".join(tried))
        return None, None, None, ""

    def _close_spawned_window(self) -> None:
        if self._spawn_proc is not None:
            try:
                self._spawn_proc.terminate()
                self._spawn_proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    self._spawn_proc.kill()
                except OSError:
                    pass
            self._spawn_proc = None
        if self._spawn_profile is not None:
            shutil.rmtree(self._spawn_profile, ignore_errors=True)
            self._spawn_profile = None

    def _grab_window(self):
        from . import window_grab

        if not window_grab.available():
            self.mode = "render"
            self.notes.append("当前系统不支持按窗口抓帧，已改为按进度重绘")
            return self._render_frame()
        if self._hwnd is None:
            # 同一份 Edge 里运行页与看板可能各占一个标签，标题命中的那个未必在动；
            # 先比一比谁在刷新，再决定录哪个（结果写进 recording.json 备查）。
            self._hwnd, self._candidates = window_grab.pick_live_window(self.window_hints)
        frame = window_grab.grab(self._hwnd) if self._hwnd else None
        if frame is None and self._hwnd:
            # 被最小化时先静默还原（不激活、压到 z 序底部），再抓一次
            if window_grab.ensure_capturable(self._hwnd):
                frame = window_grab.grab(self._hwnd)
        if frame is None:
            # 重开浏览器后标题还在、句柄变了：重新找一次
            self._hwnd, self._candidates = window_grab.pick_live_window(self.window_hints)
            frame = window_grab.grab(self._hwnd) if self._hwnd else None
        if frame is None or window_grab.looks_blank(frame):
            return None
        self._window_seen = window_grab.title_of(self._hwnd)
        self._geometry = {
            "source": [frame.width, frame.height],
            "window": list(window_grab.window_size(self._hwnd)),
            "dpi": window_grab.window_dpi(self._hwnd),
            "dpi_awareness": window_grab.dpi_state().get("awareness", ""),
        }
        return self._fit(frame)

    @staticmethod
    def _fit(image):
        """等比缩到能整个放进 1280×720，四周补底色。

        以前是按宽度拉满再裁到 720 高，16:10 的窗口底部一截（状态栏、日志尾）会被切掉；
        录像要能当证据，画面里就不能有被裁掉的部分，宁可两侧留底色。
        """
        from PIL import Image

        shot = image.convert("RGB")
        scale = min(W / shot.width, H / shot.height)
        size = (max(2, round(shot.width * scale)), max(2, round(shot.height * scale)))
        shot = shot.resize(size, Image.LANCZOS)
        canvas = Image.new("RGB", (W, H), (11, 18, 32))
        canvas.paste(shot, ((W - size[0]) // 2, (H - size[1]) // 2))
        return canvas

    def _render_frame(self):
        state = self._state()
        lines = log_tail(self.out_dir / "run.log")
        meta = {**self.meta, "now": time.time()}
        return render_frame(state, lines, meta)

    def _state(self) -> dict[str, Any]:
        path = self.out_dir / "progress.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            # 第一条进度还没落盘：画一个"刚启动"的空状态，不编造阶段
            return {"status": "running", "stage_label": "启动中", "stage_index": 0, "percent": 0.0}

    def _grab_screen(self):
        try:
            from PIL import ImageGrab

            shot = ImageGrab.grab(all_screens=False)
        except Exception:  # noqa: BLE001 - 无桌面/无权限
            return None
        if shot is None or shot.width < 64:
            return None
        return self._fit(shot)

    @staticmethod
    def _stamp(frame):
        return frame

    def _overlay_log(self, frame):
        """把 run.log 的实时尾部压在画面底部；同一秒内复用上一次读到的内容。"""
        now = time.monotonic()
        text, at = getattr(self, "_log_cache", ([], 0.0))
        if not text or now - at > 1.0:
            text = log_tail(self.out_dir / "run.log", self.log_lines)
            self._log_cache = (text, now)
        try:
            return draw_log_strip(frame, text, limit=self.log_lines)
        except Exception:  # noqa: BLE001 - 叠加失败就用原帧，别丢画面
            return frame

    # ------------------------------------------------------------ 结果页收尾
    def _results_url(self) -> str:
        """按录制页面的同一个服务端口推出本轮结果页地址。"""
        from urllib.parse import urlsplit

        parts = urlsplit(self.record_url)
        if not parts.scheme or not parts.netloc:
            return ""
        return f"{parts.scheme}://{parts.netloc}/runs/{self.out_dir.name}/dashboard.html"

    def _capture_results(self) -> None:
        """运行收尾后把本轮结果页面录进片尾。

        单独开一个同源 app 窗口指向 `/runs/<本轮>/dashboard.html`：录的是服务真实
        吐出来的页面，不是补画的示意图；窗口照样最小化起、不激活、压到 z 序底部，
        录完立刻收掉，不占桌面也不留进程。
        """
        if self.result_seconds <= 0:
            return
        if self.requested_mode != "window":
            self.notes.append("结果页片尾只在「录看板窗口」模式下执行：其余模式没有可切换的真实窗口")
            return
        url = self.results_url or self._results_url()
        if not url:
            self.notes.append("推不出结果页地址，片尾跳过")
            return
        # 先确认页面真能打开：录一段"无法访问此网站"进片尾比不录更糟。
        # 录屏收尾和出产物收尾只差几秒（服务刚写完 dashboard.html），这里等一小会儿。
        for attempt in range(4):
            if _url_reachable(url):
                break
            if attempt < 3:
                time.sleep(4.0)
        else:
            self.notes.append(f"结果页地址不可达，片尾跳过：{url}")
            return
        from . import window_grab

        if not window_grab.available():
            self.notes.append("当前系统不支持按窗口抓帧，片尾跳过")
            return
        hwnd = self._spawn_result_window(url)
        if hwnd is None:
            self.notes.append(f"结果页窗口没起来，片尾跳过：{url}")
            return
        if not self._wait_paint(hwnd, timeout=8.0):
            self.notes.append("结果页 8 秒内没画出内容，片尾按现状录")
        interval = 1.0 / self.fps
        deadline = time.time() + self.result_seconds
        began = time.time()
        while time.time() < deadline:
            tick = time.time()
            frame = window_grab.grab(hwnd)
            if frame is None:
                window_grab.ensure_capturable(hwnd)
                frame = window_grab.grab(hwnd)
            if frame is not None and not window_grab.looks_blank(frame):
                shot = self._fit(frame)
                if self.log_overlay:
                    shot = self._overlay_log(shot)
                self._writer.write(shot)
                self._last_frame = shot
                self._result_frames += 1
            wait = interval - (time.time() - tick)
            if wait > 0:
                time.sleep(wait)
        self._result_span = round(time.time() - began, 1)
        self.notes.append(
            f"片尾已录结果页面 {self._result_frames} 帧 / {self._result_span:g} 秒：{url}"
        )

    def _wait_paint(self, hwnd: int, timeout: float = 8.0) -> bool:
        """等这一页真的排出内容再录，返回是否等到。"""
        from . import window_grab

        end = time.time() + max(0.5, timeout)
        while time.time() < end:
            frame = window_grab.grab(hwnd)
            if frame is None:
                window_grab.ensure_capturable(hwnd)
            elif not window_grab.looks_blank(frame) and _has_content(frame):
                return True
            time.sleep(0.3)
        return False

    def _spawn_result_window(self, url: str) -> int | None:
        from . import window_grab

        window, proc, profile, exe = self._launch_browser(url, "ca-res-", (), deadline=8.0)
        if window is None:
            return None
        self._result_proc, self._result_profile = proc, profile
        window_grab.ensure_capturable(window)
        self._result_hwnd = window
        self.notes.append(f"结果页窗口已起（{Path(exe).stem}，不激活）")
        return window

    def _close_result_window(self) -> None:
        if self._result_proc is not None:
            try:
                self._result_proc.terminate()
                self._result_proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    self._result_proc.kill()
                except OSError:
                    pass
            self._result_proc = None
        if self._result_profile is not None:
            shutil.rmtree(self._result_profile, ignore_errors=True)
            self._result_profile = None
        self._result_hwnd = None

    # ------------------------------------------------------------ 定长副本
    def _hold_tail(self) -> None:
        """把最后一帧原样重复 `hold_seconds` 秒。

        片尾只闪一帧等于没录：人眼还没认出"这就是结果页"，片子就结束了。这里把最后
        一帧（有结果页就是结果页那一帧）按帧率复制若干份，播放时就是定住不动几秒；
        重复的是已录到的真实帧，不改内容、不补画。
        """
        if self.hold_seconds <= 0 or self._last_frame is None or self._writer is None:
            return
        want = max(1, int(round(self.hold_seconds * self.fps)))
        for _ in range(want):
            self._writer.write(self._last_frame)
            self._hold_frames += 1
        self.notes.append(
            f"片尾定帧 {self._hold_frames} 帧 / {self._hold_frames / self.fps:.1f} 秒"
            f"（= {self.hold_seconds:g} 秒停留）"
        )

    def _write_timelapse(self) -> None:
        """按 `target_seconds` 另存一份等距抽帧的短副本，原片不动。

        不重排时间戳、不插重复帧：副本里每一帧都还是原来录到的那一帧，只是播放间隔
        更密，所以它和原片能逐帧对上；交作业要卡时长时用它，要过程细节看原片。

        片尾（结果页 + 定帧停留）整段保留、不抽帧：抽帧只压过程，结论页压缩了就等于
        没有结论页——目标时长按"过程 + 片尾"来算，过程压缩到剩余额度。
        """
        if self.target_seconds <= 0 or self._writer is None:
            return
        src = self.path
        want = max(1, int(round(self.target_seconds * self.fps)))
        # 一帧都没录到（开机即停、或渲染循环还没跑到第一次取帧）也按"不超目标时长"处理，
        # 否则在慢机器／CI 上这条收尾说明会静默缺失，日志里看不出为什么没有副本。
        if not src.is_file() or not self.frames:
            self.notes.append(
                f"原片 {self.frames} 帧已不超 {self.target_seconds:g} 秒，未另存定长副本"
            )
            return
        if self._writer._png_dir is not None:
            self.notes.append("成片是逐帧 PNG，定长副本跳过")
            return
        body = self._body_frames or self.frames
        tail = max(0, self.frames - body)
        want_body = max(1, want - tail)
        if body <= want_body and tail == 0:
            self.notes.append(
                f"原片 {self.frames} 帧已不超 {self.target_seconds:g} 秒，未另存定长副本"
            )
            return
        out = src.with_name(f"{src.stem}_{int(round(self.target_seconds))}s{src.suffix}")
        try:
            info = write_timelapse_copy(
                src, out, fps=float(self.fps), body_frames=body,
                total_frames=self.frames, want_body=want_body,
            )
        except Exception as exc:  # noqa: BLE001 - 副本失败不该动原片
            self.notes.append(f"定长副本未生成（{type(exc).__name__}: {str(exc)[:100]}）")
            if out.is_file():
                try:
                    out.unlink()
                except OSError:
                    pass
            return
        self.timelapse = {
            "path": str(out),
            "bytes": out.stat().st_size if out.is_file() else 0,
            "frames": info["written"],
            "seconds": round(info["written"] / self.fps, 1),
            "target_seconds": round(self.target_seconds, 1),
            "stride": info["stride"],
            "source_frames": self.frames,
            "body_frames": body,
            "body_kept": info["body_kept"],
            "tail_kept": info["tail_kept"],
        }
        self.notes.append(
            f"定长副本：{info['written']} 帧 / {self.timelapse['seconds']:g} 秒"
            f"（过程等距取 {info['body_kept']} 帧，约每 {info['stride']} 帧取 1；"
            f"片尾 {info['tail_kept']} 帧原速保留）→ {out.name}"
        )

    def _watch_motion(self, frame) -> None:
        """画面若长时间一模一样，说明录的不是正在跑的那个界面。

        浏览器每个窗口只有一个活动标签，标题只跟着活动标签走；运行页和看板各占一个
        标签时，标题命中的可能是静态看板，录满一整轮也全是同一帧。这里按 64×36 的
        灰度缩略图比对：连续不动先记一笔，再尝试换到真的在刷新的那个窗口。
        """
        thumb = frame.convert("L").resize((64, 36)).tobytes()
        if thumb != self._last_thumb:
            self._last_thumb = thumb
            self._still = 0
            return
        self._still += 1
        if self._still == 60 and not self._still_noted:
            self.notes.append(f"画面已连续 {self._still} 帧无变化（可能录到了静态页或被遮挡）")
            self._still_noted = True
        if self._still == 90 and not self._rehomed:
            self._rehomed = True
            from . import window_grab

            hwnd, rows = window_grab.pick_live_window(self.window_hints)
            if hwnd and hwnd != self._hwnd:
                self._hwnd = hwnd
                self._candidates = rows
                self.notes.append(f"画面无变化，已改录正在刷新的窗口：{window_grab.title_of(hwnd)}")

    # ---------------------------------------------------------------- 对外
    def stop(self, timeout: float = 8.0) -> dict[str, Any]:
        """停录并等收尾。

        收尾要做四件事：录片尾（`result_seconds`）、停尾帧（`hold_seconds`）、关窗口、
        重编码定长副本并写 recording.json。重编码是整段重跑一遍 ffmpeg，几分钟的片子
        也要几十秒；等待预算不够时调用方会先拿到摘要然后进程退出，把线程杀在
        "mp4 已封口、recording.json 还没写、副本还没出"的半截状态。
        """
        self._stop_event.set()
        if self.is_alive():
            budget = max(float(timeout), 30.0) + self.result_seconds + self.hold_seconds + 300.0
            self.join(timeout=budget)
        if self.is_alive():
            self.notes.append("收尾超时：定长副本或 recording.json 可能没写完")
        return self.summary()

    def summary(self) -> dict[str, Any]:
        seconds = round((self.finished_at or time.time()) - (self.started_at or time.time()), 1)
        size = self.path.stat().st_size if self.path.is_file() else 0
        info = {
            "requested_mode": self.requested_mode,
            "mode": self.mode,
            "fps": self.fps,
            "frames": self.frames,
            "seconds": max(0.0, seconds),
            "path": str(self.path) if size else "",
            "bytes": size,
            "notes": self.notes,
            "fonts": font_report(),
            "log_overlay": {"enabled": self.log_overlay, "lines": self.log_lines},
            "tail_hold": {
                "seconds": self.hold_seconds,
                "frames": self._hold_frames,
                "body_frames": self._body_frames,
            },
        }
        if self.result_seconds > 0:
            info["result_page"] = {
                "requested_seconds": self.result_seconds,
                "url": self.results_url or self._results_url(),
                "frames": self._result_frames,
                "seconds": self._result_span,
            }
        if self.timelapse:
            info["timelapse"] = self.timelapse
        if self.mode == "window" or self.requested_mode == "window":
            info["window_title"] = self.window_title
            info["window_title_hints"] = list(self.window_hints)
            info["window_title_found"] = self._window_seen
            info["missed_frames"] = self.missed
            if self._geometry:
                info["window_geometry"] = self._geometry
            if self._candidates:
                info["window_candidates"] = self._candidates
            info["window_spawned"] = self._spawned_window
            if self._spawned_window:
                info["window_url"] = self.record_url
            if not self.frames and not self._hwnd:
                info["notes"] = info["notes"] + ["没找到目标窗口，一帧都没录到（检查浏览器是否开着）"]
        if self._writer is not None and self._writer._png_dir is not None:
            info["frames_dir"] = str(self._writer._png_dir)
        return info

    def _write_meta(self) -> None:
        try:
            target = self.out_dir / META_NAME
            target.write_text(
                json.dumps(self.summary(), ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass

