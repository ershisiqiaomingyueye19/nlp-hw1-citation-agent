"""看板服务：静态页面 + 本地缓存管理 + 用缓存再分析。

包内实现，CLI 与根目录批处理都复用它：
    citation-dashboard                     # 打开最近一次在线运行
    citation-dashboard --run outputs/xxx
    citation-dashboard --file              # 不起服务，直接 file:// 打开（缓存按钮不可用）
    citation-dashboard --list

为什么默认起 HTTP 服务：`file://` 下浏览器会拦掉 fetch 与本机回环请求，
看板的筛选能用，但"查看/清理缓存""用缓存再分析"必须走 127.0.0.1 的本地服务。
服务只监听回环地址，且只暴露缓存统计、清理与一次再分析触发，不读任意路径。
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .paths import CACHE_ROOT, DATA_ROOT, OUTPUT_ROOT, PROJECT_ROOT
from .utils.cache import DiskCache

FULLTEXT_DIR = DATA_ROOT / "fulltext"

# 再分析任务：输出目录 → {"dir": Path, "proc": Popen, "started": str, "log": Path}
_RUNS: dict[str, dict] = {}


def find_runs(outputs: Path | None = None) -> list[dict]:
    """所有含 dashboard.html 的运行目录，按修改时间从新到旧。"""
    base = outputs or OUTPUT_ROOT
    if not base.exists():
        return []
    entries: list[dict] = []
    for path in base.iterdir():
        dashboard = path / "dashboard.html"
        if not dashboard.is_file():
            continue
        meta: dict = {}
        meta_path = path / "run_meta.json"
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
        entries.append(
            {
                "path": path,
                "mtime": dashboard.stat().st_mtime,
                "offline": bool(meta.get("offline")),
                "temp": path.name.startswith("_"),
                "evidence": int(meta.get("evidence_count") or 0),
            }
        )
    return sorted(entries, key=lambda item: item["mtime"], reverse=True)


def pick_default(runs: list[dict]) -> dict | None:
    for item in runs:
        if not item["offline"] and not item["temp"]:
            return item
    return runs[0] if runs else None


def resolve_run(raw: str | None, outputs: Path | None = None) -> Path | None:
    """--run 可写项目相对路径（outputs/xxx）或直接写运行目录名。"""
    if raw:
        candidate = Path(raw)
        if candidate.is_absolute():
            return candidate if (candidate / "dashboard.html").is_file() else None
        for base in (PROJECT_ROOT, outputs or OUTPUT_ROOT, OUTPUT_ROOT if outputs else PROJECT_ROOT):
            probe = base / candidate
            if (probe / "dashboard.html").is_file():
                return probe
        return None
    chosen = pick_default(find_runs(outputs))
    return chosen["path"] if chosen else None


def _dir_stats(path: Path, pattern: str = "*.json") -> dict:
    if not path.exists():
        return {"files": 0, "mb": 0.0, "path": str(path)}
    files = [p for p in path.rglob(pattern) if p.is_file()]
    total = sum(p.stat().st_size for p in files)
    return {"files": len(files), "mb": round(total / 1024 / 1024, 1), "path": str(path)}


def _namespace_stats(prefix: str) -> dict:
    """按文件名前缀区分 HTTP 与 LLM 缓存（两者都在 CACHE_ROOT 下分命名空间存放）。"""
    if not CACHE_ROOT.exists():
        return {"files": 0, "mb": 0.0, "path": str(CACHE_ROOT)}
    files = [p for p in CACHE_ROOT.rglob("*.json") if p.name.startswith(prefix)]
    total = sum(p.stat().st_size for p in files)
    return {"files": len(files), "mb": round(total / 1024 / 1024, 1), "path": str(CACHE_ROOT)}


def cache_status(run_dir: Path) -> dict:
    """缓存现状：接口/模型响应、PDF 原文、本次运行快照。"""
    http = _namespace_stats("http-")
    llm = _namespace_stats("llm_")
    pdfs = _dir_stats(FULLTEXT_DIR, "*.pdf")
    snapshot = _dir_stats(run_dir / "cache", "*.json")
    pdf_files = sorted(FULLTEXT_DIR.glob("*.pdf"), key=lambda p: p.stat().st_mtime)
    pdfs["oldest_days"] = (
        round((datetime.now().timestamp() - pdf_files[0].stat().st_mtime) / 86400, 1)
        if pdf_files
        else None
    )
    return {
        "http_cache": http,
        "llm_cache": llm,
        "fulltext": pdfs,
        "snapshot": snapshot,
        "run": str(run_dir),
        "policy": "缓存只保存程序自己抓到的接口响应与耗时较长的论文原文；候选检索、语境定位、引用判定仍由智能体在运行时完成。",
    }


def _prune_cache(mb: float) -> dict:
    removed = DiskCache(CACHE_ROOT, ttl=-1).prune(mb)
    return {"removed": removed, "limit_mb": mb}


def _clear_namespace(name: str) -> dict:
    """只清某一类缓存：http 接口响应 / llm 判定结果；PDF 一律不动。"""
    prefix = {"http": "http-", "llm": "llm_"}.get(name)
    if not prefix or not CACHE_ROOT.exists():
        return {"removed": 0}
    count = 0
    for path in list(CACHE_ROOT.rglob("*.json")):
        if path.name.startswith(prefix):
            path.unlink(missing_ok=True)
            count += 1
    return {"removed": count, "namespace": name}


def _analyse_with_cache(run_dir: Path, config: str, mode: str = "replay") -> dict:
    """用缓存再跑一遍分析。

    - `replay`：重放这次运行写下的原始响应快照（outputs/<run>/cache），最快；
      缺失的快照会直接报错，不做静默补抓。
    - `online`：正常联网跑一轮，但命中已下载且标题核对一致的 PDF，不再重复下载；
      接口响应仍走各自客户端，候选与证据全部重新生成。

    两种模式都不读任何预置语料：PDF 是程序自己下载并核过标题的，判定仍由模型实时完成。
    """
    stamp = datetime.now().strftime("%m%d-%H%M")
    out = run_dir.parent / f"{run_dir.name}_reuse_{stamp}"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    out.parent.mkdir(parents=True, exist_ok=True)
    log_path = out.parent / f"_{out.name}.log"
    args = [sys.executable, "-m", "citation_agent.cli", "run", "--config", config, "--out", str(out)]
    if mode == "replay":
        args += ["--replay", str(run_dir)]
    else:
        args += ["--corpus", "online"]
    log_handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        args,
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=log_handle,
        stderr=subprocess.STDOUT,
    )
    _RUNS[str(out)] = {"dir": out, "proc": proc, "started": stamp, "log": log_path, "mode": mode}
    return {"out_dir": str(out), "log": str(log_path), "pid": proc.pid, "mode": mode}


def _log_tail(path: Path, limit: int = 700) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:]


def _analyse_status() -> list[dict]:
    rows = []
    for key, item in list(_RUNS.items()):
        code = item["proc"].poll()
        rows.append(
            {
                "out_dir": key,
                "running": code is None,
                "exit_code": code,
                "started": item["started"],
                "mode": item.get("mode", "replay"),
                "has_dashboard": (item["dir"] / "dashboard.html").is_file(),
                "log_tail": "" if code is None else _log_tail(item["log"]),
            }
        )
    return rows


class _Handler(SimpleHTTPRequestHandler):
    """静态看板 + /api/cache 与 /api/analyse。"""

    def __init__(self, *args, run_dir: Path, **kwargs):
        self.run_dir = run_dir
        super().__init__(*args, directory=str(run_dir), **kwargs)

    def log_message(self, fmt, *args):
        pass

    def _json(self, payload: dict, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/cache":
            self._json(cache_status(self.run_dir))
            return
        if parsed.path == "/api/analyse":
            self._json({"jobs": _analyse_status()})
            return
        if parsed.path == "/api/runs":
            self._json(
                {"runs": [{"name": r["path"].name, "evidence": r["evidence"]} for r in find_runs()]}
            )
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        body = self._body()
        if parsed.path == "/api/cache/prune":
            self._json(_prune_cache(float(body.get("mb") or params.get("mb") or 200)))
            return
        if parsed.path == "/api/cache/clear":
            self._json(_clear_namespace(str(body.get("namespace") or params.get("namespace") or "http")))
            return
        if parsed.path == "/api/analyse":
            config = str(body.get("config") or "configs/chenlu.yaml")
            mode = str(body.get("mode") or "replay")
            self._json(_analyse_with_cache(self.run_dir, config, mode))
            return
        self._json({"error": "unknown endpoint"}, 404)


def serve(root: Path, port: int) -> str:
    """起本地服务，端口被占用时自动往后试 20 个；返回实际地址。"""

    def handler(*args, **kwargs):
        return _Handler(*args, run_dir=root, **kwargs)

    for candidate in range(port, port + 20):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", candidate), handler)
        except OSError:
            continue
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return f"http://127.0.0.1:{candidate}"
    raise SystemExit(f"端口 {port}–{port + 19} 都被占用，换个 --port 再试")


def _time_text(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="citation-dashboard", description="打开学者引用调研看板")
    parser.add_argument("--run", default=None, help="运行目录，默认取最新一次在线运行")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--file", action="store_true", help="不起服务，直接用 file:// 打开")
    parser.add_argument("--list", action="store_true", help="只列出可打开的运行目录")
    parser.add_argument("--no-browser", action="store_true", help="只起服务，不自动开浏览器")
    args = parser.parse_args(argv)

    runs = find_runs()
    if args.list:
        if not runs:
            print("outputs/ 下还没有任何 dashboard.html，先跑一次：")
            print("  citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/live_show")
            return 1
        default = pick_default(runs)
        for index, item in enumerate(runs, 1):
            tags = []
            if item["offline"]:
                tags.append("offline")
            if item["temp"]:
                tags.append("临时")
            if default is not None and item["path"] == default["path"]:
                tags.append("默认")
            tail = f"　[{'/'.join(tags)}]" if tags else ""
            print(f"{index:>2}. {item['path']}  {_time_text(item['mtime'])}  证据 {item['evidence']} 条{tail}")
        return 0

    run = resolve_run(args.run)
    if run is None:
        print("没找到 dashboard.html。先跑一次在线运行，或用 --run 指定目录：")
        print("  citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/live_show")
        return 1

    dashboard = run / "dashboard.html"
    if args.file:
        url = dashboard.as_uri()
        print(f"看板: {url}")
        print("提示：file:// 下缓存管理按钮不可用；要操作缓存请去掉 --file 用本地服务。")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    base = serve(run, args.port)
    print(f"运行目录: {run}")
    print(f"看板:     {base}/dashboard.html")
    if (run / "report.html").is_file():
        print(f"报告:     {base}/report.html")
    print("缓存:     看板底部“本地缓存管理”可查看/裁剪/清空，并用缓存再分析。")
    print("服务已启动，按 Ctrl+C 结束。")
    if not args.no_browser:
        webbrowser.open(f"{base}/dashboard.html")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\n已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())