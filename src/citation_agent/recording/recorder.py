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

from .frames import H, W, font_report, log_tail, render_frame

RECORD_MODES = ("off", "render", "window", "screen")
VIDEO_NAME = "run_recording.mp4"
META_NAME = "recording.json"
# window 模式的兜底标题片段：页面切到看板/启动台时标题里不再有 "Citation Agent"
WINDOW_TITLE_HINTS = ("Citation Agent", "代表作", "看板", "启动台", "用户配置")
# 录不到活动页面时另开一个专供录制的窗口：edge 的常见安装位置
EDGE_PATHS = (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
DEFAULT_RECORD_URL = "http://127.0.0.1:8914/launcher.html"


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


def _even(image):
    """libx264 要求偶数宽高；render 帧本来就是偶数，screen 帧裁一下。"""
    import numpy as np

    arr = np.asarray(image.convert("RGB"))
    h, w = arr.shape[:2]
    return arr[: h - (h % 2), : w - (w % 2)]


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
        self.missed = 0
        self.fps = max(0.5, min(10.0, float(fps or 3.0)))
        self.max_seconds = max(5.0, float(max_seconds or 2400.0))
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
        self.started_at = time.time()
        if self.requested_mode == "window":
            try:
                self._hwnd = self._pick_target_window()
            except Exception as exc:  # noqa: BLE001 - 选窗口失败不该拦住运行
                self.notes.append(f"选录制窗口失败：{type(exc).__name__}")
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
                        self._writer.write(frame)
                        self._watch_motion(frame)
                except Exception as exc:  # noqa: BLE001 - 单帧失败跳过
                    if len(self.notes) < 6:
                        self.notes.append(f"取帧失败：{type(exc).__name__}")
        finally:
            self.finished_at = time.time()
            self.frames = self._writer.frames if self._writer else 0
            if self._writer is not None:
                self._writer.close()
                if self._writer.note and self._writer.note not in self.notes:
                    self.notes.append(self._writer.note)
            self._close_spawned_window()
            self._write_meta()

    # ---------------------------------------------------------------- 取帧
    def _grab_frame(self):
        if self.mode == "window":
            frame = self._grab_window()
            if frame is not None:
                return frame
            # 窗口没了或被最小化：这一帧不写，记一笔，别拿黑图凑
            self.missed += 1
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
        hwnd, rows = window_grab.pick_live_window(self.window_hints)
        self._candidates = rows
        if hwnd and any((r.get("diff") or 0) >= 0.001 for r in rows):
            return hwnd
        spawned = self._spawn_capture_window()
        return spawned or hwnd

    def _spawn_capture_window(self) -> int | None:
        from . import window_grab

        edge = next((p for p in EDGE_PATHS if Path(p).is_file()), None)
        if edge is None:
            self.notes.append("没找到 Edge，无法另开录制窗口")
            return None
        try:
            self._spawn_profile = Path(tempfile.mkdtemp(prefix="ca-rec-"))
            args = [
                f"--app={self.record_url}",
                "--start-minimized",
                "--window-size=1600,1000",
                f"--user-data-dir={self._spawn_profile}",
                "--no-first-run",
                "--no-default-browser-check",
                # 录制的窗口在后台，默认会被 Chromium 判定为被遮挡而降帧，这里关掉
                "--disable-backgrounding-occluded-windows",
                "--disable-features=CalculateNativeWinOcclusion",
            ]
            self._spawn_proc = subprocess.Popen(
                [edge, *args],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            self.notes.append(f"另开录制窗口失败：{type(exc).__name__}")
            return None
        deadline = time.time() + 20
        hwnd = None
        want_pid = self._spawn_proc.pid if self._spawn_proc else 0
        while time.time() < deadline:
            # --start-minimized 起的窗口在还原前不算"可见"，这里连隐藏的一起找；
            # 再按进程号核对一遍，别误抓用户自己开的同标题窗口
            for cand, title in window_grab.list_windows(include_hidden=True):
                if "citation agent" not in title.lower():
                    continue
                if want_pid and window_grab.window_pid(cand) != want_pid:
                    continue
                hwnd = cand
                break
            if hwnd:
                break
            time.sleep(0.5)
        if hwnd is None:
            self.notes.append("另开的录制窗口没出现，回退到已有窗口")
            return None
        # 还原但不激活，并压到 z 序底部：用户当前的窗口还在最上面
        window_grab.ensure_capturable(hwnd)
        self._spawned_window = True
        self.notes.append(f"已另开录制窗口（不激活）：{self.record_url}")
        return hwnd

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
        self._stop_event.set()
        if self.is_alive():
            self.join(timeout=timeout)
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
        }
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

