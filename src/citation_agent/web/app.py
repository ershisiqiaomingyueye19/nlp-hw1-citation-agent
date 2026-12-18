"""本地看板服务：只监听 127.0.0.1，暴露启动一次分析、查进度、缓存统计与清理、
以及 /runs/<目录>/ 下的运行产物。页面与任务逻辑分别在 pages.py 与 jobs.py。"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import cache, jobs, state
from . import settings as ui_settings
from .pages import render_launcher_page
from .runs import _time_text, find_runs, pick_default, resolve_run
from .settings_page import render_settings_page

# ---------------------------------------------------------------- HTTP 服务

class _Handler(SimpleHTTPRequestHandler):
    """静态看板 / 启动台 + 任务与缓存接口。"""

    def __init__(self, *args, run_dir: Path | None = None, **kwargs):
        self.run_dir = run_dir
        super().__init__(*args, directory=str(run_dir or state.EMPTY_DIR), **kwargs)

    def log_message(self, fmt, *args):
        pass

    def _json(self, payload: dict, code: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html(self, text: str) -> None:
        body = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str) -> None:
        self.send_response(302)
        self.send_header("Location", location)
        self.end_headers()

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return {}

    def guess_type(self, path):  # noqa: N802
        lowered = str(path).lower()
        if lowered.endswith((".md", ".markdown")):
            return "text/plain; charset=utf-8"
        return super().guess_type(path)

    def translate_path(self, path):  # noqa: N802
        clean = urlparse(path).path
        if clean.startswith("/runs/"):
            rel = clean[len("/runs/") :]
            target = (state.OUTPUT_ROOT / rel).resolve()
            try:
                target.relative_to(state.OUTPUT_ROOT.resolve())
            except ValueError:
                return str(state.EMPTY_DIR / "__forbidden__")
            return str(target)
        if clean.startswith("/docs/"):
            rel = clean[len("/docs/") :]
            docs_root = (state.PROJECT_ROOT / "docs").resolve()
            target = (docs_root / rel).resolve()
            try:
                target.relative_to(docs_root)
            except ValueError:
                return str(state.EMPTY_DIR / "__forbidden__")
            if target.is_file():
                return str(target)
            return str(state.EMPTY_DIR / "__missing__")
        return super().translate_path(path)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/cache":
            self._json(cache.cache_status(self.run_dir))
            return
        if parsed.path == "/api/job":
            job_id = (parse_qs(parsed.query).get("id") or [""])[0]
            self._json(jobs.job_status(job_id))
            return
        if parsed.path == "/api/jobs":
            self._json({"jobs": jobs.job_list()})
            return
        if parsed.path == "/api/runs":
            self._json(
                {
                    "runs": [
                        {
                            "name": r["path"].name,
                            "evidence": r["evidence"],
                            "mtime": r["mtime"],
                        }
                        for r in find_runs()
                    ]
                }
            )
            return
        if parsed.path == "/api/env":
            payload = cache._env_status()
            payload["run"] = str(self.run_dir) if self.run_dir else ""
            self._json(payload)
            return
        if parsed.path == "/api/settings":
            self._json({"settings": ui_settings.load_settings(), "sources": ui_settings.source_rows()})
            return
        if parsed.path == "/settings.html":
            self._html(render_settings_page())
            return
        if parsed.path in {"/launcher.html", "/index.html"}:
            self._html(render_launcher_page())
            return
        if parsed.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if parsed.path == "/":
            if self.run_dir:
                self._redirect("/dashboard.html")
            else:
                self._html(render_launcher_page())
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        body = self._body()
        if parsed.path == "/api/settings":
            try:
                # reset：整份回到内置默认，省得用户逐项点回去
                saved = ui_settings.save_settings(
                    ui_settings.default_settings() if body.get("reset") else body
                )
            except ValueError as exc:
                self._json({"error": str(exc)}, 400)
                return
            self._json({"saved": saved})
            return
        if parsed.path == "/api/start":
            self._json(jobs.start_job(body))
            return
        if parsed.path == "/api/cache/prune":
            self._json(cache._prune_cache(float(body.get("mb") or params.get("mb") or 200)))
            return
        if parsed.path == "/api/cache/clear":
            self._json(cache._clear_namespace(str(body.get("namespace") or params.get("namespace") or "http")))
            return
        if parsed.path == "/api/analyse":
            if not self.run_dir:
                self._json({"error": "当前是启动台，没有可复用的运行目录"}, 400)
                return
            config = str(body.get("config") or "configs/chenlu.yaml")
            mode = str(body.get("mode") or "replay")
            self._json(jobs._analyse_with_cache(self.run_dir, config, mode))
            return
        self._json({"error": "unknown endpoint"}, 404)


def serve(root: Path | None, port: int) -> str:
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="citation-dashboard", description="打开学者引用调研看板")
    parser.add_argument("--run", default=None, help="运行目录，默认取最新一次在线运行")
    parser.add_argument("--new", action="store_true", help="强制先打开启动台（填学者与范围后才抓取）")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--file", action="store_true", help="不起服务，直接用 file:// 打开")
    parser.add_argument("--list", action="store_true", help="只列出可打开的运行目录")
    parser.add_argument("--no-browser", action="store_true", help="只起服务，不自动开浏览器")
    args = parser.parse_args(argv)

    runs = find_runs()
    if args.list:
        if not runs:
            print("outputs/ 下还没有任何 dashboard.html；双击 run_online.bat 会先打开启动台。")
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

    if args.new:
        run = None
    else:
        run = resolve_run(args.run)

    if args.file:
        if run is None:
            print("启动台需要本地服务才能提交任务；请双击 run_online.bat 或去掉 --file。")
            return 1
        url = (run / "dashboard.html").as_uri()
        print(f"看板: {url}")
        print("提示：file:// 下缓存管理按钮不可用；要操作缓存请去掉 --file 用本地服务。")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    base = serve(run, args.port)
    if run is None:
        print("启动台:", f"{base}/")
        print("在这里填学者与调查范围，点“开始分析”后才会联网抓取；默认学者只是可一键填入的提示。")
        if not args.no_browser:
            webbrowser.open(f"{base}/")
    else:
        print(f"运行目录: {run}")
        print(f"看板:     {base}/dashboard.html")
        if (run / "report.html").is_file():
            print(f"报告:     {base}/report.html")
        print(f"启动台:   {base}/launcher.html（换学者重新跑）")
        print("缓存:     看板底部“本地缓存管理”可查看/裁剪/清空，并用缓存再分析。")
        if not args.no_browser:
            webbrowser.open(f"{base}/dashboard.html")
    print("服务已启动，按 Ctrl+C 结束。")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        print("\n已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())