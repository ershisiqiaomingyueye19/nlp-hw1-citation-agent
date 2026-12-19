"""按指定时长给已有录像重导一份定长副本，不动原片。

用途：录像当时没开 `--record-target-seconds`，或者目标时长换了，需要从
已经封口的 `run_recording.mp4` 重新抽帧，而不是把整轮跑一遍再录。

    python scripts/retime_recording.py outputs/<run> --seconds 300

副本仍是"原片里真实录到的帧"，只抽帧、不插帧、不改时间戳；片尾（结果页 +
定帧停留）整段原速保留，并把结果写回 recording.json 的 timelapse 字段。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from citation_agent.recording.recorder import write_timelapse_copy  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="给已有录像重导定长副本")
    ap.add_argument("run_dir", type=Path, help="运行目录，含 run_recording.mp4 与 recording.json")
    ap.add_argument("--seconds", type=float, required=True, help="目标时长（秒），如 300")
    args = ap.parse_args()

    meta_path = args.run_dir / "recording.json"
    video = args.run_dir / "run_recording.mp4"
    if not meta_path.is_file() or not video.is_file():
        print(f"缺 recording.json 或 run_recording.mp4：{args.run_dir}", file=sys.stderr)
        return 2
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    fps = float(meta.get("fps") or 2.0)
    total = int(meta.get("frames") or 0)
    body = int((meta.get("tail_hold") or {}).get("body_frames") or total)
    tail = max(0, total - body)
    want = max(1, int(round(args.seconds * fps)))
    want_body = max(1, want - tail)

    out = video.with_name(f"{video.stem}_{int(round(args.seconds))}s{video.suffix}")
    info = write_timelapse_copy(
        video, out, fps=fps, body_frames=body, total_frames=total, want_body=want_body
    )
    seconds = round(info["written"] / fps, 1)
    meta["timelapse"] = {
        "path": str(out),
        "bytes": out.stat().st_size,
        "frames": info["written"],
        "seconds": seconds,
        "target_seconds": round(args.seconds, 1),
        "stride": info["stride"],
        "source_frames": total,
        "body_frames": body,
        "body_kept": info["body_kept"],
        "tail_kept": info["tail_kept"],
        "retimed_from": video.name,
    }
    note = (
        f"定长副本按 {args.seconds:g} 秒重导：{info['written']} 帧 / {seconds:g} 秒"
        f"（过程等距取 {info['body_kept']} 帧，约每 {info['stride']} 帧取 1；"
        f"片尾 {info['tail_kept']} 帧原速保留）→ {out.name}"
    )
    notes = [n for n in meta.get("notes", []) if not str(n).startswith("定长副本")]
    notes.append(note)
    meta["notes"] = notes
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(note)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
