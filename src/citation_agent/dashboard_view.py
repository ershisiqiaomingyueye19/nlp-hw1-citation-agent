"""看板服务：启动台 + 静态看板 + 缓存管理 + 用缓存再分析。

包内实现，CLI 与根目录批处理都复用它：
    citation-dashboard                     # 有历史运行→打开最近一次；没有→启动台
    citation-dashboard --new               # 强制先出启动台（不预先抓任何数据）
    citation-dashboard --run outputs/xxx   # 直接看某次运行
    citation-dashboard --file              # 不起服务，直接 file:// 打开（缓存按钮不可用）
    citation-dashboard --list

启动台是第一入口：填学者与调查范围 → 点"开始分析" → 后台起 `citation-agent run`。
点按钮之前页面不发任何请求；默认配置里的学者只作为一键填入的提示。
服务只监听 127.0.0.1，暴露的接口限于：启动一次分析、查询任务进度、缓存统计与清理、
`/runs/<目录>/…` 下的运行产物。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import webbrowser
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import yaml

from .config import load_config
from .paths import CACHE_ROOT, DATA_ROOT, OUTPUT_ROOT, PROJECT_ROOT
from .report.launcher import render_launcher
from .utils.cache import DiskCache

FULLTEXT_DIR = DATA_ROOT / "fulltext"
DEFAULT_CONFIG = PROJECT_ROOT / "configs" / "chenlu.yaml"
GENERATED_DIR = PROJECT_ROOT / "configs" / "generated"
# 任务表：输出目录名 → 任务信息（进程、日志、模式）
JOBS: dict[str, dict] = {}
_EMPTY_DIR = Path(tempfile.mkdtemp(prefix="citation-launcher-"))


# ---------------------------------------------------------------- 学者与配置


def _yaml_defaults() -> dict:
    try:
        data = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8")) or {}
    except OSError:
        return {}
    scholar = data.get("scholar", {}) or {}
    return {
        "name": scholar.get("name", ""),
        "affiliation": scholar.get("affiliation", ""),
        "homepage": scholar.get("homepage", ""),
        "orcid": scholar.get("orcid", ""),
        "year_from": scholar.get("year_from"),
        "year_to": scholar.get("year_to"),
        "name_variants": scholar.get("name_variants", []),
        "focus_terms": (data.get("collection", {}) or {}).get("focus_terms", []),
        "highly_cited_h_index": (data.get("identity", {}) or {}).get("highly_cited_h_index", 40),
    }


def _slug(name: str) -> str:
    ascii_part = re.sub(r"[^0-9A-Za-z]+", "_", name).strip("_").lower()
    if ascii_part:
        return ascii_part[:24]
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"scholar_{digest}"


def _is_default_scholar(payload: dict) -> bool:
    """面板填的身份是否就是模板里那位学者。

    只比"有没有填"会把「填入默认学者」当成换人：那样每次点开始分析都会另起一份
    配置和下载目录，既复用不到已下载的全文，运行记录也会被拆成一堆同义目录。
    这里改成逐字段比对，留给空值算一致，值不同才算换了人。
    """
    base = _yaml_defaults()
    if (payload.get("name") or "").strip() != base.get("name"):
        return False
    org = (payload.get("affiliation") or "").strip()
    if org and org != (base.get("affiliation") or "").strip():
        return False
    home = (payload.get("homepage") or "").strip().rstrip("/")
    if home and home != (base.get("homepage") or "").strip().rstrip("/"):
        return False
    orcid = (payload.get("orcid") or "").strip()
    if orcid and orcid != (base.get("orcid") or "").strip():
        return False
    return True


def _write_scholar_config(payload: dict, slug: str) -> Path:
    """以 chenlu.yaml 为模板复制一份学者配置：保留流水线参数，只改身份与范围。

    不预置任何论文；只把姓名/机构/主页/ORCID/年份/主题词写进 scholar 与 collection。
    换成其他学者时，模板里属于原学者的身份线索（主页、ORCID、署名词形、白名单、
    锚点 DOI/dblp、主题词、会议词表、引用年份）必须清掉，否则会张冠李戴。
    """
    base = _yaml_defaults()
    is_default = payload["name"] == base.get("name")
    data = yaml.safe_load(DEFAULT_CONFIG.read_text(encoding="utf-8")) or {}
    scholar = data.setdefault("scholar", {})
    scholar["name"] = payload["name"]

    variants = [str(v).strip() for v in (payload.get("name_variants") or []) if str(v).strip()]
    if is_default:
        scholar["name_variants"] = sorted(
            set(scholar.get("name_variants") or []) | {payload["name"]} | set(variants)
        )
    else:
        # 换人时不继承模板里的英文署名词形；只保留用户给的词形 + 姓名本身
        scholar["name_variants"] = sorted(set(variants) | {payload["name"]})

    # 这三项一律以面板为准（留空就是空），不沿用模板里原学者的值
    scholar["affiliation"] = (payload.get("affiliation") or "").strip()
    scholar["homepage"] = (payload.get("homepage") or "").strip()
    orcid = (payload.get("orcid") or "").strip()
    scholar["orcid"] = orcid
    scholar["collaborators"] = []
    scholar["priority_citers"] = []
    if not is_default:
        scholar["whitelist_titles"] = []

    year_from = int(payload.get("year_from") or base.get("year_from") or 2015)
    year_to = int(payload.get("year_to") or base.get("year_to") or datetime.now().year)
    scholar["year_from"] = year_from
    scholar["year_to"] = year_to

    collection = data.setdefault("collection", {})
    focus = [str(t).strip() for t in (payload.get("focus_terms") or []) if str(t).strip()]
    if focus:
        collection["focus_terms"] = focus
    elif not is_default:
        # 模板里的主题词只对原学者所在领域成立；换学科必须清空，否则会把候选全过滤掉
        collection["focus_terms"] = []
    collection["citation_year_from"] = year_from
    collection["citation_year_to"] = year_to
    if not is_default:
        # 会议/期刊词表也是模板作者所在领域的偏好，换人时应交由程序按通用信号排序
        collection["venue_terms"] = []
        collection["anchor_doi"] = ""
        collection["anchor_evidence"] = ""
        collection["dblp_pid"] = ""

    if payload.get("highly_cited_h_index"):
        data.setdefault("identity", {})["highly_cited_h_index"] = int(payload["highly_cited_h_index"])

    data.setdefault("fulltext", {})["download_dir"] = f"data/fulltext/{slug}"
    data.setdefault("report", {})["title"] = f"{payload['name']}代表作引用影响力调研报告"
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    target = GENERATED_DIR / f"{slug}.yaml"
    if target.exists():
        try:
            existing = (yaml.safe_load(target.read_text(encoding="utf-8")) or {}).get("scholar", {})
        except (OSError, yaml.YAMLError):
            existing = {}
        if (existing or {}).get("name") not in {None, "", payload["name"]}:
            # 同名 slug 被另一位学者占用（拼音重名/中文名撞车）：加摘要区分，别互相覆盖
            digest = hashlib.sha1(payload["name"].encode("utf-8")).hexdigest()[:6]
            target = GENERATED_DIR / f"{slug}_{digest}.yaml"
    header = (
        f"# 由启动台生成：{payload['name']}\n"
        "# 以 configs/chenlu.yaml 为模板，仅覆盖身份与调查范围；不代表任何预置论文。\n\n"
    )
    target.write_text(header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return target


def _build_command(payload: dict) -> tuple[list[str], Path, Path]:
    name = (payload.get("name") or "").strip()
    slug = "chenlu" if _is_default_scholar(payload) else _slug(name)
    stamp = datetime.now().strftime("%m%d-%H%M%S")
    out = OUTPUT_ROOT / f"live_{slug}_{stamp}"
    suffix = 2
    while out.exists():  # 同一秒重复提交：加序号，不覆盖上一轮
        out = OUTPUT_ROOT / f"live_{slug}_{stamp}-{suffix}"
        suffix += 1
    if _is_default_scholar(payload):
        config = DEFAULT_CONFIG
    else:
        config = _write_scholar_config(payload, slug)
    args = [
        sys.executable,
        "-m",
        "citation_agent.cli",
        "run",
        "--config",
        str(config),
        "--corpus",
        "online",
        "--out",
        str(out),
        "--scholar",
        name,
    ]
    for key, flag in (("affiliation", "--affiliation"), ("homepage", "--homepage"), ("orcid", "--orcid")):
        value = str(payload.get(key) or "").strip()
        if value:
            args += [flag, value]
    for variant in payload.get("name_variants") or []:
        text = str(variant).strip()
        if text and text != name:
            args += ["--variant", text]
    for key, flag in (("year_from", "--year-from"), ("year_to", "--year-to")):
        if payload.get(key):
            args += [flag, str(int(payload[key]))]
    if payload.get("repr_mode"):
        args += ["--repr-mode", str(payload["repr_mode"])]
    if payload.get("repr_cut") not in (None, ""):
        # rank 口径传整数名次（命令行里就是 --repr-cut 4，比 4.0 干净；
        # argparse 侧是 type=float，两种写法都能解析）。
        if payload.get("repr_mode") == "rank":
            args += ["--repr-cut", str(int(float(payload["repr_cut"])))]
        else:
            args += ["--repr-cut", str(float(payload["repr_cut"]))]
    if payload.get("stability_threshold") not in (None, ""):
        args += ["--stability-threshold", str(float(payload["stability_threshold"]))]
    return args, config, out


def _validate_payload(payload: dict) -> str:
    """面板/接口共用的输入体检，返回空串表示可以开跑。"""
    name = (payload.get("name") or "").strip()
    if not name:
        return "请填写学者姓名"
    is_default = _is_default_scholar(payload)
    # 换成其他学者时，至少要有一种消歧线索：机构、主页或 ORCID。
    # 只给姓名既无法排除同名，也无法解释召回结果。
    if not is_default and not (
        (payload.get("homepage") or "").strip()
        or (payload.get("orcid") or "").strip()
        or (payload.get("affiliation") or "").strip()
    ):
        return "换成其他学者时，请至少填机构、主页或 ORCID 之一"
    now = datetime.now().year
    for key, label in (("year_from", "起始年份"), ("year_to", "截止年份")):
        value = payload.get(key)
        if value in (None, ""):
            continue
        try:
            year = int(value)
        except (TypeError, ValueError):
            return f"{label}必须是整数"
        if year < 1950 or year > now + 1:
            return f"{label}需在 1950 到 {now + 1} 之间"
    if payload.get("year_from") and payload.get("year_to"):
        if int(payload["year_from"]) > int(payload["year_to"]):
            return "起始年份不得晚于截止年份"
    h_index = payload.get("highly_cited_h_index")
    if h_index not in (None, ""):
        try:
            h_value = int(h_index)
        except (TypeError, ValueError):
            return "高被引门槛必须是整数"
        if h_value < 0 or h_value > 300:
            return "高被引门槛需在 0 到 300 之间"
    repr_mode = payload.get("repr_mode")
    if repr_mode not in (None, "", "band", "score", "rank"):
        return "代表作选法只有三种：自然断点、分数门槛、前 N 名"
    repr_cut = payload.get("repr_cut")
    if repr_cut not in (None, ""):
        try:
            cut_value = float(repr_cut)
        except (TypeError, ValueError):
            return "分数门槛/前 N 名必须填数字"
        if repr_mode in (None, "", "score") and (cut_value < 0 or cut_value > 30):
            return "分数门槛需在 0 到 30 之间"
        if repr_mode == "rank" and (cut_value < 1 or cut_value > 20 or cut_value != int(cut_value)):
            return "前 N 名需是 1 到 20 的整数"
    threshold = payload.get("stability_threshold")
    if threshold not in (None, ""):
        try:
            share = float(threshold)
        except (TypeError, ValueError):
            return "代表作稳定率门槛必须是小数"
        if share < 0 or share > 1:
            return "代表作稳定率门槛需在 0 到 1 之间"
    return ""


def start_job(payload: dict) -> dict:
    name = (payload.get("name") or "").strip()
    error = _validate_payload(payload)
    if error:
        return {"error": error}
    args, config, out = _build_command(payload)
    # 同一学者已有任务在跑：接到那次运行上，不再起第二个进程。
    # 面板一旦把状态显示错（比如轮询 id 对不上），用户会连点，这里兜住重复提交。
    for existing_id, item in JOBS.items():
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
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    log_path = out / "run.log"
    handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(
        args, cwd=str(PROJECT_ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT
    )
    JOBS[out.name] = {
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


def _log_tail(path: Path, limit: int = 4000) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return text[-limit:]


def job_status(job_id: str) -> dict:
    key = _job_key(job_id)
    if not key:
        # 不带 id：返回仍在跑的那一次，供刷新后的页面自动接回进度。
        running_keys = [k for k, v in JOBS.items() if v.get("proc") and v["proc"].poll() is None]
        if not running_keys:
            return {"error": "没有正在运行的任务。填好学者后点「开始分析」即可。"}
        key = running_keys[-1]
    item = JOBS.get(key)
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
        "log_tail": _log_tail(item["log"]),
        "dashboard_url": f"/runs/{name}/dashboard.html" if (out / "dashboard.html").is_file() else "",
        "report_url": f"/runs/{name}/report.html" if (out / "report.html").is_file() else "",
    }


def job_list() -> list[dict]:
    rows = []
    for key in JOBS:
        rows.append(job_status(key))
    return rows


# ---------------------------------------------------------------- 缓存与运行目录


def find_runs(outputs: Path | None = None) -> list[dict]:
    """所有含 dashboard.html 的运行目录，按该轮产出时间从新到旧。

    用 report.md 的修改时间而不是 dashboard.html：republish 会重写看板，
    但那不代表这是一次新的运行。
    """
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
        stamp_source = path / "report.md"
        if not stamp_source.is_file():
            stamp_source = dashboard
        entries.append(
            {
                "path": path,
                "mtime": stamp_source.stat().st_mtime,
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


def cache_status(run_dir: Path | None) -> dict:
    """缓存现状：接口/模型响应、PDF 原文、本次运行快照。"""
    http = _namespace_stats("http-")
    llm = _namespace_stats("llm_")
    pdfs = _dir_stats(FULLTEXT_DIR, "*.pdf")
    snapshot = _dir_stats(run_dir / "cache", "*.json") if run_dir else {"files": 0, "mb": 0.0, "path": ""}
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
        "run": str(run_dir) if run_dir else "",
        "policy": "只存程序自己抓到的接口响应与论文原文，候选检索与判定都在运行时完成。",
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
    - `online`：正常联网跑一轮，但命中已下载且标题核对一致的 PDF，不再重复下载。

    两种模式都不读任何预置语料：PDF 是程序自己下载并核过标题的，判定仍由模型实时完成。
    """
    stamp = datetime.now().strftime("%m%d-%H%M")
    out = run_dir.parent / f"{run_dir.name}_reuse_{stamp}"
    env = dict(os.environ)
    env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
    out.mkdir(parents=True, exist_ok=True)
    log_path = out / "run.log"
    args = [sys.executable, "-m", "citation_agent.cli", "run", "--config", config, "--out", str(out)]
    if mode == "replay":
        args += ["--replay", str(run_dir)]
    else:
        args += ["--corpus", "online"]
    handle = open(log_path, "w", encoding="utf-8")
    proc = subprocess.Popen(args, cwd=str(PROJECT_ROOT), env=env, stdout=handle, stderr=subprocess.STDOUT)
    JOBS[out.name] = {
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


def _env_status() -> dict:
    try:
        config = load_config(str(DEFAULT_CONFIG))
        llm = bool(config.get("llm.api_key"))
    except (OSError, ValueError):
        llm = False
    return {"llm_configured": llm, "default_scholar": _yaml_defaults()}


def render_launcher_page() -> str:
    runs = [{"name": r["path"].name, "evidence": r["evidence"], "mtime": r["mtime"]} for r in find_runs()]
    return render_launcher(_yaml_defaults(), runs, _env_status())


# ---------------------------------------------------------------- HTTP 服务


class _Handler(SimpleHTTPRequestHandler):
    """静态看板 / 启动台 + 任务与缓存接口。"""

    def __init__(self, *args, run_dir: Path | None = None, **kwargs):
        self.run_dir = run_dir
        super().__init__(*args, directory=str(run_dir or _EMPTY_DIR), **kwargs)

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
            target = (OUTPUT_ROOT / rel).resolve()
            try:
                target.relative_to(OUTPUT_ROOT.resolve())
            except ValueError:
                return str(_EMPTY_DIR / "__forbidden__")
            return str(target)
        if clean.startswith("/docs/"):
            rel = clean[len("/docs/") :]
            docs_root = (PROJECT_ROOT / "docs").resolve()
            target = (docs_root / rel).resolve()
            try:
                target.relative_to(docs_root)
            except ValueError:
                return str(_EMPTY_DIR / "__forbidden__")
            if target.is_file():
                return str(target)
            return str(_EMPTY_DIR / "__missing__")
        return super().translate_path(path)

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/cache":
            self._json(cache_status(self.run_dir))
            return
        if parsed.path == "/api/job":
            job_id = (parse_qs(parsed.query).get("id") or [""])[0]
            self._json(job_status(job_id))
            return
        if parsed.path == "/api/jobs":
            self._json({"jobs": job_list()})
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
            payload = _env_status()
            payload["run"] = str(self.run_dir) if self.run_dir else ""
            self._json(payload)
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
        if parsed.path == "/api/start":
            self._json(start_job(body))
            return
        if parsed.path == "/api/cache/prune":
            self._json(_prune_cache(float(body.get("mb") or params.get("mb") or 200)))
            return
        if parsed.path == "/api/cache/clear":
            self._json(_clear_namespace(str(body.get("namespace") or params.get("namespace") or "http")))
            return
        if parsed.path == "/api/analyse":
            if not self.run_dir:
                self._json({"error": "当前是启动台，没有可复用的运行目录"}, 400)
                return
            config = str(body.get("config") or "configs/chenlu.yaml")
            mode = str(body.get("mode") or "replay")
            self._json(_analyse_with_cache(self.run_dir, config, mode))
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


def _time_text(stamp: float) -> str:
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")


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