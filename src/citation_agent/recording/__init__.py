"""运行取证录像：把一次运行的过程录成 mp4。

两条路线，产物同名 `run_recording.mp4`：
- `render`：把本轮真实的进度快照（progress.json）与日志画成帧，不需要桌面会话，
  后台/远程都能录，帧上的每个数字都来自这次运行自己写下的文件；
- `screen`：用 ImageGrab 抓主屏，录的是"人看到的那块屏幕"；抓不到时自动退回 render
  并在 recording.json 里写明原因，不假装录到了屏幕。

录像只是运行过程的旁证，不参与任何判定；关掉它不影响产物。
"""

from .recorder import RECORD_MODES, VIDEO_NAME, RunRecorder

__all__ = ["RECORD_MODES", "RunRecorder", "VIDEO_NAME"]
