"""后台任务：起进程、查进度、用缓存再分析。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from . import state
from .forms import _build_command, _validate_payload


def start_job(payload: dict) -> dict:
    name = (payload.get("name") or "").strip()
    error = _validate_payload(payload)
    if error:
        return {"error": error}
    args, config, out = _build_command(payload)
    # 同一学者已有任务在跑：接到那次运行上，不再起第二个进程。
    # 面板一旦把状态显示错（比如轮询 id 对不上），用户会连点，这里兜住重复提交。
    for existing_id, item in state.JOBS.items():
        same = (
            item.get("kind") == "run"
            and item.get("scholar") == name
            and Path(str(item.get("config", ""))).name == Path(str(config)).name
            and item["proc"].poll() is None
        )
        if same:
            return {
                "job_id": existing_id,
                "out_dir": str(item["dir"]),
                "log": str(item["log"]),
                "pid": item["proc"].pid,
                "config": str(item["config"]),
                "scholar": name,
                "reused": True,
            }
    out.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(state.PROJECT_ROOT / "src")
    # 子进程的 stdout 直接写进 run.log。不显式指定编码时，Windows 会按 ANSI（cp936）
    # 落盘，而页面按 UTF-8 读，中文日志就成了乱码。这两个变量让子进程统一写 UTF-8。
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    log_path = out / "run.log"
    handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        args, cwd=str(state.PROJECT_ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT
    )
    state.JOBS[out.name] = {
        "kind": "run",
        "dir": out,
        "proc": proc,
        "started": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "log": log_path,
        "mode": "online",
        "config": str(config),
        "scholar": name,
    }
    return {
        "job_id": out.name,
        "out_dir": str(out),
        "log": str(log_path),
        "pid": proc.pid,
        "config": str(config),
        "scholar": name,
    }


def _job_key(raw: str) -> str:
    """任务 id 既接受目录名也接受完整路径：前端历史上传过绝对路径。"""
    text = (raw or "").strip().strip('"')
    if not text:
        return ""
    return Path(text).name if ("/" in text or "\\" in text) else text


# ---------------------------------------------------------------- 任务状态


def _count_lines(path: Path) -> int:
    try:
        return sum(1 for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip())
    except OSError:
        return 0


def _evidence_count(out: Path) -> int:
    path = out / "evidence.json"
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return len(data) if isinstance(data, list) else 0
        except (OSError, ValueError):
            return 0
    return 0


def _recording(out: Path) -> dict:
    """本轮录像的摘要；没录或还没收尾时返回空字典，页面据此不显示入口。"""
    path = out / "recording.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    # 定长副本是同一轮的另一份成片：把它的文件名翻成站内地址一起给出
    clip = data.get("timelapse") or {}
    name = Path(str(clip.get("path") or "")).name
    if name and (out / name).is_file():
        data["timelapse_url"] = f"/runs/{out.name}/{name}"
    return data


def _progress(out: Path) -> dict:
    """读本轮 progress.json。

    没有这个文件（旧运行、或刚起进程还没写第一条）时返回 None 语义的空值，
    页面据此退回"不确定进度"的条纹动画，而不是显示一个假的 0%。
    """
    path = out / "progress.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    keep = (
        "status", "percent", "stage_key", "stage_label", "stage_index", "stage_total",
        "done", "total", "message", "note", "counters", "elapsed_seconds", "eta_seconds",
        "stage_eta_seconds", "stages", "records", "updated_at",
    )
    return {k: data.get(k) for k in keep if k in data}


def _log_tail(path: Path, limit: int = 4000) -> str:
    """读日志末尾。

    子进程的 stdout 编码取决于它自己的环境：设了 PYTHONUTF8 才是 UTF-8，否则
    Windows 上按 ANSI（cp936）落盘。这里先按 UTF-8 严格解，解不开再退回 cp936，
    免得历史日志或外部启动的进程在页面上显示成一片乱码。
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return ""
    for codec in ("utf-8", "cp936"):
        try:
            return raw.decode(codec)[-limit:]
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")[-limit:]


def job_status(job_id: str) -> dict:
    key = _job_key(job_id)
    if not key:
        # 不带 id：返回仍在跑的那一次，供刷新后的页面自动接回进度。
        running_keys = [k for k, v in state.JOBS.items() if v.get("proc") and v["proc"].poll() is None]
        if not running_keys:
            return {"error": "没有正在运行的任务。填好学者后点「开始分析」即可。"}
        key = running_keys[-1]
    item = state.JOBS.get(key)
    if not item:
        return {"error": "未知任务：这一轮可能是旧页面提交的，或本地服务重启过。刷新页面重开即可。"}
    out: Path = item["dir"]
    code = item["proc"].poll()
    running = code is None
    name = out.name
    return {
        "id": name,
        "out_dir": str(out),
        "running": running,
        "exit_code": code,
        "started": item["started"],
        "mode": item.get("mode", "online"),
        "scholar": item.get("scholar", ""),
        "config": item.get("config", ""),
        "decisions": _count_lines(out / "decisions.jsonl"),
        "evidence": _evidence_count(out),
        "progress": _progress(out),
        "log_tail": _log_tail(item["log"]),
        "dashboard_url": f"/runs/{name}/dashboard.html" if (out / "dashboard.html").is_file() else "",
        "report_url": f"/runs/{name}/report.html" if (out / "report.html").is_file() else "",
        "video_url": f"/runs/{name}/run_recording.mp4" if (out / "run_recording.mp4").is_file() else "",
        "recording": _recording(out),
    }


def job_list() -> list[dict]:
    rows = []
    for key in state.JOBS:
        rows.append(job_status(key))
    return rows

def _analyse_with_cache(run_dir: Path, config: str, mode: str = "replay") -> dict:
    """用缓存再跑一遍分析。

    - `replay`：重放这次运行写下的原始响应快照（outputs/<run>/cache），最快；
      缺失的快照会直接报错，不做静默补抓。
    - `online`：正常联网跑一轮，但命中已下载且标题核对一致的 PDF，不再重复下载。

    两种模式都不读任何预置语料：PDF 是程序自己下载并核过标题的，判定仍由模型实时完成。
    """
    stamp = datetime.now().strftime("%m%d-%H%M")
    out = run_dir.parent / f"{run_dir.name}_reuse_{stamp}"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(state.PROJECT_ROOT / "src")
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "run.log"
    args = [sys.executable, "-m", "citation_agent.cli", "run", "--config", config, "--out", str(out)]
    if mode == "replay":
        args += ["--replay", str(run_dir)]
    else:
        args += ["--corpus", "online"]
    handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(args, cwd=str(state.PROJECT_ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT)
    state.JOBS[out.name] = {
        "kind": "run",
        "dir": out,
        "proc": proc,
        "started": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "log": log_path,
        "mode": mode,
        "config": config,
        "scholar": run_dir.name,
    }
    return {"out_dir": str(out), "log": str(log_path), "pid": proc.pid, "mode": mode}
