"""录像线程：运行开始时起，结束时收尾，产物落在本轮输出目录。

设计上的三条约束：
1. 绝不影响主流程——所有异常都吞掉并写进 recording.json，录像失败不能让运行失败；
2. 帧一律用"这一刻文件里真实存在的数字"画，不预填、不后补，所以视频与产物对得上；
3. 长跑要能收住——超过 `max_seconds` 就停止取帧并写明"已截断"，不制造一个无限长的文件。
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .frames import H, W, font_report, log_tail, render_frame

RECORD_MODES = ("off", "render", "screen")
VIDEO_NAME = "run_recording.mp4"
META_NAME = "recording.json"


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
    ) -> None:
        super().__init__(daemon=True, name="run-recorder")
        self.out_dir = Path(out_dir)
        self.requested_mode = mode if mode in RECORD_MODES else "off"
        self.mode = self.requested_mode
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
            self._write_meta()

    # ---------------------------------------------------------------- 取帧
    def _grab_frame(self):
        if self.mode == "screen":
            frame = self._grab_screen()
            if frame is not None:
                return frame
            self.mode = "render"
            self.notes.append("抓屏不可用（无桌面会话或被拒绝），已改为按进度重绘")
        return self._render_frame()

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
        ratio = W / shot.width
        shot = shot.convert("RGB").resize((W, max(2, int(shot.height * ratio))))
        canvas = shot.crop((0, 0, W, min(H, shot.height)))
        if canvas.height < H:
            from PIL import Image

            pad = Image.new("RGB", (W, H), (11, 18, 32))
            pad.paste(canvas, (0, 0))
            return pad
        return canvas

    @staticmethod
    def _stamp(frame):
        return frame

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

