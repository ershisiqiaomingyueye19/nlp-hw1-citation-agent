"""命令行入口。"""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
from datetime import date
from pathlib import Path

import requests

from .agent.llm import LLMClient
from .agent.orchestrator import CitationAgent
from .config import load_config
from .ingestion.sources import SOURCE_KEYS
from .judgment.evaluation import (
    evaluate,
    format_summary,
    load_external,
    load_gold,
    run_ablations,
    write_evaluation,
)
from .paths import resolve
from .report.validate import validate_report
from .schemas import EvidenceItem
from .utils.env import load_env
from .utils.progress import Progress

# 只探“能不能连通”，不指向任何真实论文/作者/ORCID。
# 带实体 ID 的探针一旦那篇论文下架就会被误读成“数据源挂了”，也会把某篇具体论文写进代码。
SOURCES = {
    "dblp": "https://dblp.org/search/publ/api?q=test&format=json&h=1",
    "OpenAlex": "https://api.openalex.org/works?per-page=1",
    "SemanticScholar": "https://api.semanticscholar.org/graph/v1/paper/search?query=test&limit=1",
    "Crossref": "https://api.crossref.org/works?rows=1",
    "OpenCitations": "https://opencitations.net/index/api/v2/citation-count/doi:10.0000/0",
    "ORCID": "https://pub.orcid.org/v3.0/expanded-search/?q=keyword%3Ascience&rows=1",
    "GitHub": "https://api.github.com/rate_limit",
}

# 所有密钥/身份信息的唯一登记处：项目根 .env（模板见 .env.example，说明见 docs/api_setup.md）
ENV_SPEC = (
    ("LLM_API_KEY", "必填", "大模型判定与报告生成", "https://models.sjtu.edu.cn/ 控制台申请"),
    ("LLM_BASE_URL", "必填", "OpenAI 兼容端点", "随密钥一起给出，如 https://models.sjtu.edu.cn/api/v1"),
    ("LLM_MODEL", "必填", "模型调用名", "如 deepseek-chat / deepseek-reasoner"),
    ("S2_API_KEY", "建议", "Semantic Scholar 提升配额（无 key 走共享池，易 429）", "https://www.semanticscholar.org/product/api#api-key-form"),
    ("OPENALEX_MAILTO", "建议", "OpenAlex 礼貌池（仍按 IP 共享免费额度）", "填本人邮箱，无需申请"),
    ("OPENALEX_API_KEY", "建议", "OpenAlex 独立配额，免费申请，额度耗尽时必需", "https://openalex.org/settings/api-key 免费申请"),
    ("GITHUB_TOKEN", "建议", "GitHub 搜索 60→5000 次/小时", "https://github.com/settings/tokens"),
    ("HF_ENDPOINT", "可选", "托管平台镜像地址（直连不通时）", "如 https://hf-mirror.com"),
    ("CONTACT_EMAIL", "建议", "Crossref/arXiv 等 User-Agent 里的联系方式", "填本人邮箱"),
)


def _masked(value: str) -> str:
    if not value:
        return "未配置"
    if len(value) <= 8:
        return "已配置（****）"
    return f"已配置（{value[:4]}…{value[-2:]}，{len(value)} 字符）"


def _probe_sources(quiet: bool = False) -> dict[str, int | str]:
    """开跑前探一次各数据源，只报告不拦截。

    在线线是唯一的数据来源（不读本地已抓语料），所以某个源被限流时要换源继续，
    而不是把用户推回离线语料。探针结果写进 stderr，运行中实际可用情况见 run_meta。
    """
    status: dict[str, int | str] = {}
    mailto = os.environ.get("OPENALEX_MAILTO") or os.environ.get("CONTACT_EMAIL") or ""
    oa_key = os.environ.get("OPENALEX_API_KEY", "")
    contact = mailto or "citation-agent"
    for name, url in SOURCES.items():
        if name == "OpenAlex":
            if mailto:
                url = f"{url}&mailto={mailto}"
            if oa_key:
                url = f"{url}&api_key={oa_key}"
        headers = {"User-Agent": f"citation-agent/0.1 (mailto:{contact})"}
        if name == "GitHub":
            token = os.environ.get("GITHUB_TOKEN", "")
            headers["Accept"] = "application/vnd.github+json"
            if token:
                headers["Authorization"] = f"Bearer {token}"
        try:
            response = requests.get(url, timeout=10, headers=headers)
            status[name] = response.status_code
        except requests.RequestException as exc:
            status[name] = type(exc).__name__
    if not quiet:
        print(
            "数据源可达性：" + "，".join(f"{name}={state}" for name, state in status.items()),
            file=sys.stderr,
        )
    return status


def _scholar_overrides(args: argparse.Namespace) -> dict:
    """收集命令行里显式给出的学者字段；不给就沿用配置文件里的学者（默认 configs/chenlu.yaml）。"""
    titles: list[str] = []
    whitelist_file = getattr(args, "whitelist_file", "") or ""
    if whitelist_file:
        path = Path(whitelist_file)
        if not path.exists():
            raise SystemExit(f"代表作清单不存在: {path}")
        titles = [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        titles = [t for t in titles if not t.startswith("#")]
    return {
        "name": getattr(args, "scholar", "") or "",
        "homepage": getattr(args, "homepage", "") or "",
        "affiliation": getattr(args, "affiliation", "") or "",
        "orcid": getattr(args, "orcid", "") or "",
        "year_from": getattr(args, "year_from", None),
        "year_to": getattr(args, "year_to", None),
        "variants": getattr(args, "variant", None) or [],
        "whitelist_titles": titles,
    }


def _apply_selection_overrides(agent, args: argparse.Namespace) -> None:
    """把 --stability-threshold / --repr-mode / --repr-cut 写进配置（run 与 collect 共用）。"""
    if getattr(args, "stability_threshold", None) is not None:
        agent.config.data["selection"]["stability_threshold"] = float(args.stability_threshold)
    if getattr(args, "repr_mode", None):
        agent.config.data["selection"]["cutoff"] = args.repr_mode
    if getattr(args, "repr_cut", None) is not None:
        cutoff = agent.config.get("selection.cutoff") or "score"
        if cutoff == "rank":
            agent.config.data["selection"]["max_rank"] = int(args.repr_cut)
        elif cutoff == "score":
            agent.config.data["selection"]["score_floor"] = float(args.repr_cut)


def _source_overrides(args: argparse.Namespace) -> dict[str, bool]:
    """--enable-source / --disable-source → {源名: 开关}，交给 CitationAgent 在建客户端前应用。"""
    result: dict[str, bool] = {}
    for name in getattr(args, "disable_source", None) or []:
        result[name] = False
    for name in getattr(args, "enable_source", None) or []:
        result[name] = True
    return result


RECORD_MODES = ("off", "render", "window", "screen")
_RECORD_LABELS = {
    "network": "联网优先",
    "fresh": "全部重抓",
    "prefer-cache": "缓存优先",
    "cache-only": "仅用缓存",
    "off": "纯联网",
}


def _start_recorder(agent, args: argparse.Namespace):
    """按参数起录像线程；任何失败都只打一行提示，不拦运行。"""
    mode = str(getattr(args, "record_video", "off") or "off")
    if mode not in RECORD_MODES or mode == "off":
        return None
    try:
        from .recording import RunRecorder

        recorder = RunRecorder(
            agent.output_dir,
            mode=mode,
            fps=float(getattr(args, "record_fps", 2.0) or 2.0),
            max_seconds=float(getattr(args, "record_max_seconds", 2400.0) or 2400.0),
            window_title=str(getattr(args, "record_window", "") or ""),
            target_seconds=float(getattr(args, "record_target_seconds", 0.0) or 0.0),
            result_seconds=float(getattr(args, "record_result_seconds", 0.0) or 0.0),
            hold_seconds=float(getattr(args, "record_hold_seconds", 0.0) or 0.0),
            log_overlay=bool(getattr(args, "record_log_overlay", True)),
            meta={
                "run_id": agent.output_dir.name,
                "scholar": str(agent.config.get("scholar.name") or ""),
                "mode_label": " · ".join(
                    [
                        _RECORD_LABELS.get(agent.cache_mode, agent.cache_mode),
                        f"判定 {agent.llm_mode}",
                    ]
                ),
            },
        )
        recorder.start()
        target = agent.output_dir / "run_recording.mp4"
        print(f"录像：{mode}（{recorder.fps:g} fps）→ {target}", file=sys.stderr)
        return recorder
    except Exception as exc:  # noqa: BLE001 - 录像是旁证，不能拖住运行
        print(f"录像启动失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return None


def _finish_recorder(recorder, out_dir) -> None:
    """收尾并把录像信息补进 run_meta.json，页面据此给出播放入口。"""
    if recorder is None:
        return
    try:
        info = recorder.stop()
    except Exception as exc:  # noqa: BLE001
        print(f"录像收尾失败：{type(exc).__name__}: {exc}", file=sys.stderr)
        return
    print(
        f"录像完成：{info.get('frames', 0)} 帧 / {info.get('seconds', 0)} 秒"
        f"（{info.get('mode')}）{('→ ' + info['path']) if info.get('path') else '（未生成 mp4）'}",
        file=sys.stderr,
    )
    page = info.get("result_page") or {}
    if page.get("seconds"):
        print(
            f"片尾：已录结果页面 {page.get('seconds'):g} 秒（{page.get('frames', 0)} 帧）{page.get('url', '')}",
            file=sys.stderr,
        )
    clip = info.get("timelapse") or {}
    if clip.get("path"):
        print(
            f"定长副本：{clip.get('seconds')} 秒 / {clip.get('frames')} 帧（每 {clip.get('stride')} 帧取 1）"
            f"→ {Path(str(clip['path'])).name}",
            file=sys.stderr,
        )
    meta_path = out_dir / "run_meta.json"
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data["recording"] = info
            meta_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
            )
    except (OSError, ValueError):
        pass


def _cmd_run(args: argparse.Namespace) -> int:
    # 只有联网抓取一种语料来源；--offline 仅用于 --replay 重放既有元数据。
    overrides = _scholar_overrides(args)
    agent = CitationAgent(
        args.config,
        offline=args.offline,
        output_dir=args.out or None,
        corpus=args.corpus,
        overrides=overrides,
        cache_mode=args.cache_mode,
        llm_mode=args.llm_mode,
        cache_mode_profile=getattr(args, "cache_mode_profile", None),
        cache_mode_fulltext=getattr(args, "cache_mode_fulltext", None),
        sources=_source_overrides(args),
        identity_live=bool(getattr(args, "identity_live", False)),
    )
    # cache-only 模式下连连通性探针都不打：那个探针本身也是四个真实请求。
    # 选了"仅用缓存"还偷偷联网，模式就名不副实了。
    if not args.offline:
        if agent.cache_mode == "cache-only":
            print("缓存口径：仅用缓存，跳过数据源连通性探针（本轮不联网）", file=sys.stderr)
            print(f"判定口径：{agent.llm_mode}", file=sys.stderr)
        else:
            _probe_sources()
    if args.allow_heuristic:
        agent.config.set("judgment.allow_heuristic", True)
    per_target = getattr(args, "read_per_target", None)
    if per_target is not None:
        # 命令行 > 配置：这一轮只改读取额度，不动检索与判定参数
        agent.config.set("retrieval.max_per_target", max(0, int(per_target)))
    if getattr(args, "llm_prefilter", None):
        # 只在这一轮打开本地预筛选；命令行不写就按配置（默认关）
        agent.config.set("judgment.prefilter", True)
    batch_size = getattr(args, "llm_batch_size", None)
    if batch_size is not None:
        agent.config.set("judgment.batch_size", max(1, min(10, int(batch_size))))
    _apply_selection_overrides(agent, args)
    profile = agent.config.get("scholar", {})
    print(f"目标学者：{profile.get('name', '')}（{profile.get('affiliation', '未填机构')}）", file=sys.stderr)
    recorder = _start_recorder(agent, args)
    try:
        meta = agent.run(replay=args.replay)
    except BaseException as exc:  # noqa: BLE001 - 只为把失败写进 progress.json，异常照旧抛出
        # 进度快照停在中途会让页面显示成"还在 40%"，这里明确落一条中止状态。
        try:
            Progress(agent.output_dir).fail(f"{type(exc).__name__}: {exc}")
        except Exception:  # noqa: BLE001 - 写进度失败不遮挡真实错误
            pass
        raise
    finally:
        _finish_recorder(recorder, agent.output_dir)
    print(json.dumps(
        {
            "output_dir": str(agent.output_dir),
            "corpus": agent.corpus,
            "evidence": meta["evidence_count"],
            "independent_support_units": meta["independent_support_units"],
            "validation_ok": meta["validation_ok"],
            "coverage": meta["coverage"],
        },
        ensure_ascii=False,
        indent=2,
    ))
    return 0


def _cmd_collect(args: argparse.Namespace) -> int:
    agent = CitationAgent(
        args.config, output_dir=args.out, cache_mode=args.cache_mode, llm_mode=args.llm_mode,
        cache_mode_profile=getattr(args, "cache_mode_profile", None),
        cache_mode_fulltext=getattr(args, "cache_mode_fulltext", None),
        sources=_source_overrides(args),
    )
    _apply_selection_overrides(agent, args)
    if args.half_budget:
        agent.budget.halve()
    summary = agent.run(collect_only=True, replay=args.replay)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["pairs"] and not summary["budget_stop"] and not summary["incomplete_queries"] else 1


def _cmd_evaluate(args: argparse.Namespace) -> int:
    config = load_config(args.config) if args.config else load_config()
    llm = None
    if not args.heuristic:
        # 评测也用同一份磁盘缓存：同一条 gold 复跑不再重打网络，
        # 两次对照（改提示词前/后）才是可比的口径。
        from .utils.cache import DiskCache

        llm = LLMClient(
            base_url=config.get("llm.base_url"),
            model=config.get("llm.model"),
            api_key=config.get("llm.api_key") or None,
            timeout=int(config.get("llm.timeout", 60)),
            temperature=float(config.get("llm.temperature", 0.0)),
            cache=DiskCache(config.cache_dir, ttl=int(config.get("http.cache_ttl", 86400))),
        )
    out_dir = Path(args.out or "outputs/eval")
    external = getattr(args, "external", None) or []
    if external:
        # 多外部数据集对照：--external scicite:path/to/dev.jsonl --external aclarc:path/to/test.jsonl
        from .judgment.evaluation import write_external_evaluations

        results: dict[str, dict] = {}
        for spec in external:
            if ":" not in spec:
                print(f"--external 需要 数据集名:路径，收到 {spec}", file=sys.stderr)
                return 2
            name, path_str = spec.split(":", 1)
            name = name.strip()
            items = load_external(path_str, name)
            results[name] = evaluate(items, llm, dataset=name)
            print(f"\n=== 外部对照: {name} ===")
            print(format_summary(results[name]))
        path = write_external_evaluations(results, out_dir)
        print(f"\n外部分区评测报告: {path}")
        return 0
    gold = load_external(args.gold, args.mapping) if args.mapping else load_gold(args.gold)
    dataset_name = args.mapping or ""
    if args.ablations:
        results = run_ablations(gold, llm)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "ablation_report.json"
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("| 变体 | n | 模式 | macro-F1 |")
        print("|---|---|---|---|")
        for name, result in results.items():
            print(f"| {name} | {result['n']} | {result['mode']} | {result['macro_f1']:.4f} |")
        print(f"消融报告: {path}")
        return 0
    result = evaluate(gold, llm, dataset=dataset_name)
    path = write_evaluation(result, out_dir)
    print(format_summary(result))
    print(f"评测报告: {path}")
    return 0


class _AttrDict(dict):
    """JSON dict 的属性访问视图：既能 .items()，也能 item.category。"""

    def __getattr__(self, name: str):
        try:
            return self[name]
        except KeyError:
            return _AttrDict()


def _ns(value):
    """把 JSON 结构递归包成可属性访问的对象，供看板模板复用。"""
    if isinstance(value, dict):
        return _AttrDict({k: _ns(v) for k, v in value.items()})
    if isinstance(value, list):
        return [_ns(v) for v in value]
    return value


def _cmd_republish(args: argparse.Namespace) -> int:
    """只重渲染 dashboard.html：模板/脚本改过时不必重跑抓取。

    数据全部读自该次运行自己写下的产物（representatives/evidence/source_snapshot/
    coverage/ecosystem/snippet_leads），不引入任何新的结论。
    """
    from .report.render.dashboard import render_dashboard

    run = Path(args.run)
    if not (run / "run_meta.json").is_file():
        print(f"{run} 下没有 run_meta.json，不是一次完整运行的产物", file=sys.stderr)
        return 2
    meta = json.loads((run / "run_meta.json").read_text(encoding="utf-8"))
    profile = meta.get("profile") or {}

    def load(name, default):
        path = run / name
        if not path.is_file():
            return default
        return json.loads(path.read_text(encoding="utf-8"))

    representatives = _ns(load("representatives.json", []))
    evidence = _ns(load("evidence.json", []))
    # 施引来源按代表作分组保存在 citing_papers.json，这里按 source_id 去重合并
    source_map: dict[str, object] = {}
    for group in load("citing_papers.json", []):
        for item in group.get("sources") or []:
            key = str(item.get("source_id") or "")
            if key and key not in source_map:
                source_map[key] = _ns(item)
    sources = list(source_map.values())
    coverage = load("coverage.json", {})
    ecosystem = load("ecosystem.json", {})
    snippet_leads = load("snippet_leads.json", [])
    eval_results = None
    if (run / "eval.json").is_file():
        eval_results = load("eval.json", None)
    else:
        # 旧运行目录没有 eval.json：按配置里登记的评测产物补一份，保证"系统评测"不空着
        try:
            from .config import load_config
            from .report.publish import load_eval_reports

            cfg = load_config(args.config)
            eval_results = load_eval_reports(cfg, Path(args.config).resolve().parent.parent) or None
        except Exception:  # noqa: BLE001 - 补不到就不显示，不影响重渲染
            eval_results = None
    html = render_dashboard(
        profile=profile,
        representatives=representatives,
        evidence=evidence,
        sources=sources,
        coverage=coverage,
        ecosystem=ecosystem,
        eval_results=eval_results,
        snippet_leads=snippet_leads,
        decisions=_load_decisions(run),
    )
    (run / "dashboard.html").write_text(html, encoding="utf-8")
    print(f"看板已重渲染: {run / 'dashboard.html'}")
    if not args.report:
        return 0
    _rewrite_report(run, meta, profile, representatives, evidence, sources, coverage, args.config)
    print(f"报告已重渲染: {run / 'report.md'}、{run / 'report.html'}")
    return 0


def _load_decisions(run: Path):
    """读本轮 decisions.jsonl；看板与报告共用，避免两边对同一批决策讲两套话。"""
    from .schemas import DecisionRecord

    decisions = []
    path = run / "decisions.jsonl"
    if not path.is_file():
        return decisions
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        decisions.append(
            DecisionRecord(
                decision_id=str(row.get("decision_id", "")),
                trigger=str(row.get("trigger", "")),
                observation=str(row.get("observation", "")),
                action=str(row.get("action", "")),
                before=str(row.get("before", "")),
                after=str(row.get("after", "")),
                phase=str(row.get("phase", "")),
                timestamp=str(row.get("timestamp", "")),
            )
        )
    return decisions


def _rewrite_report(run, meta, profile, representatives, evidence, sources, coverage, config_path):
    """用当前模板与当前代码重渲染 report.md / report.html。

    只重排已有产物，不重新抓取、不改判定；改动文案（例如身份核验措辞）后
    不必再花十几分钟跑一遍网络。
    """
    from .config import load_config
    from .report.publish import load_eval_reports
    from .report.render.html import markdown_to_html
    from .report.render.markdown import render_report, runtime_limitations

    cfg = load_config(config_path)
    project_root = Path(config_path).resolve().parent.parent
    template = project_root / str(cfg.get("report.template", "src/citation_agent/report/render/template.md"))
    decisions = _load_decisions(run)
    title = str(cfg.get("report.title", "学者引用影响力调研报告"))
    # 缓存口径必须跟着重渲染走：读 cache_usage.json，缺失时退回 run_meta 的 cache 段。
    # 否则 republish 出来的报告会把「本次联网多少次」整段丢掉。
    cache_usage = None
    if (run / "cache_usage.json").is_file():
        cache_usage = json.loads((run / "cache_usage.json").read_text(encoding="utf-8"))
    elif isinstance(meta.get("cache"), dict):
        cache_usage = meta["cache"]
    text = render_report(
        template,
        meta={
            "title": title,
            "scholar": f"{profile.get('name', '')}（{profile.get('affiliation', '')}）",
            "date": str(meta.get("date") or date.today().isoformat()),
            "representative_count": str(len(representatives)),
        },
        representatives=representatives,
        evidence=evidence,
        coverage=coverage,
        decisions=decisions,
        sources=sources,
        limitations=runtime_limitations(evidence, coverage, cache=cache_usage),
        eval_results=load_eval_reports(cfg, project_root) or None,
        ecosystem=json.loads((run / "ecosystem.json").read_text(encoding="utf-8"))
        if (run / "ecosystem.json").is_file()
        else {},
        ablation=None,
    )
    (run / "report.md").write_text(text, encoding="utf-8")
    (run / "report.html").write_text(markdown_to_html(text, title=title), encoding="utf-8")


def _evidence_from_csv_row(row: dict[str, str]) -> EvidenceItem:
    """把 evidence.csv（扁平导出）还原成 EvidenceItem，供 validate 使用。

    CSV 是为人工核对导出的扁表，结构化字段被拆成列，不能直接当 JSON 反序列化。
    """
    def flag(name: str) -> bool:
        return str(row.get(name, "")).strip().lower() in {"true", "1", "yes"}

    return EvidenceItem(
        evidence_id=row.get("evidence_id", ""),
        source_id=row.get("source_id", ""),
        target_paper_id=row.get("target_paper_id", ""),
        read_version=row.get("read_version", ""),
        location={
            "page": row.get("page", ""),
            "paragraph": row.get("paragraph", ""),
            "section_title": row.get("section_title", ""),
            "is_approx": flag("is_approx"),
        },
        quote=row.get("quote", ""),
        labels={
            "object": row.get("object", ""),
            "function": row.get("function", ""),
            "stance": row.get("stance", ""),
        },
        category=row.get("category", ""),
        identity={
            "relation": row.get("identity_relation", ""),
            "anchor": row.get("identity_anchor", ""),
            "confidence": row.get("identity_confidence", ""),
            "titles": [t for t in row.get("titles", "").split(";") if t.strip()],
        },
        verification_source=row.get("verification_source", ""),
        link=row.get("link", ""),
        status=row.get("citation_scope", ""),
        quote_verified=flag("quote_verified"),
        judge_method=row.get("judge_method", ""),
        review_status=row.get("review_status", "") or "not_run",
        quote_complete=flag("quote_complete") if "quote_complete" in row else True,
        low_confidence=flag("low_confidence"),
        judge_cached=flag("judge_cached"),
        judge_model=row.get("judge_model", ""),
        prompt_version=row.get("prompt_version", ""),
    )


def _cmd_validate(args: argparse.Namespace) -> int:
    evidence_path = Path(args.evidence)
    report_path = Path(args.report)
    if not evidence_path.exists() or not report_path.exists():
        print("证据表或报告不存在", file=sys.stderr)
        return 2
    raw = evidence_path.read_text(encoding="utf-8-sig")
    if evidence_path.suffix.lower() == ".csv":
        evidence = [_evidence_from_csv_row(row) for row in csv.DictReader(io.StringIO(raw))]
    else:
        evidence = [EvidenceItem(**row) for row in json.loads(raw)]
    issues = validate_report(
        report_path.read_text(encoding="utf-8"),
        evidence,
        {item.evidence_id: item.quote_verified for item in evidence},
    )
    if issues:
        print(json.dumps({"ok": False, "issues": issues}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"ok": True, "issues": []}, ensure_ascii=False, indent=2))
    return 0


def _add_cache_mode_argument(parser: argparse.ArgumentParser) -> None:
    """缓存口径。默认 network：每次真联网，缓存只在失败时兜底。

    这四个选项对应"手动选择"的全部需求，别再加隐式开关：
    `--offline` 是语料层面的重放（不联网跑既有快照），跟这里是两件事。
    """
    parser.add_argument(
        "--cache-mode",
        choices=["network", "fresh", "prefer-cache", "cache-only", "off"],
        default=None,
        help=(
            "network=联网优先，已有快照直接复用、失败才兜底（默认）；"
            "fresh=不复用任何已有快照，全部重抓（要证明'这次真抓了'时用）；"
            "prefer-cache=命中未过期缓存就不联网；"
            "cache-only=不新发检索请求，只用此前真实下载并落盘的论文数据；"
            "off=不读不写缓存，纯联网"
        ),
    )
    parser.add_argument(
        "--cache-mode-profile",
        choices=["network", "fresh", "prefer-cache", "cache-only", "off"],
        default=None,
        help=(
            "单独指定「个人信息获取」这一路的缓存口径（作者档案、ORCID/DBLP 发表记录、"
            "机构页、头衔名册）；不填则跟随 --cache-mode。"
        ),
    )
    parser.add_argument(
        "--cache-mode-fulltext",
        choices=["network", "fresh", "prefer-cache", "cache-only", "off"],
        default=None,
        help=(
            "单独指定「相关论文全文下载」这一路的缓存口径（元数据检索、全文/PDF、"
            "引文上下文）；不填则跟随 --cache-mode。"
        ),
    )
    parser.add_argument(
        "--llm-mode",
        choices=["auto", "live", "cache-only"],
        default=None,
        help=(
            "判定调用的口径，与抓取分开：auto=命中缓存就用、未命中真调模型（默认）；"
            "live=跳过判定缓存、每条都真调模型（论文数据仍可 --cache-mode cache-only）；"
            "cache-only=只用缓存、未命中按未核验降级。"
            "省搜索配额但要求模型真的跑一遍时用 --cache-mode cache-only --llm-mode live"
        ),
    )


def _add_record_arguments(parser: argparse.ArgumentParser) -> None:
    """运行录像：把这一轮的过程录成 mp4，放在本轮输出目录。"""
    parser.add_argument(
        "--record-video",
        choices=list(RECORD_MODES),
        default="off",
        help=(
            "运行录像（默认 off）：window=按窗口抓帧，浏览器被别的窗口盖住也能录，不占桌面；"
            "render=用本轮进度快照与日志逐帧重绘，后台/锁屏也能录；"
            "screen=抓主屏，录人看到的画面，抓不到时自动退回 render"
        ),
    )
    parser.add_argument(
        "--record-window",
        default="Citation Agent",
        help="window 模式要录的窗口标题（片段匹配），默认录看板页面所在窗口",
    )
    parser.add_argument("--record-fps", type=float, default=2.0, help="录像帧率，默认 2（0.5–10）；调低可再省开销")
    parser.add_argument(
        "--record-max-seconds",
        type=float,
        default=14400.0,
        help=(
            "录像最长秒数，超过即停止取帧并在 recording.json 标注截断；默认 14400（4 小时）。"
            "正常收尾是运行结束就停，这个上限只是兜底——设得比一轮运行短，片尾结果页会在"
            "运行还没出产物时去抓，抓不到"
        ),
    )
    parser.add_argument(
        "--record-target-seconds",
        type=float,
        default=0.0,
        help="另存一份压到指定时长的副本（等距抽帧，原片保留），如 300；0 表示不做，默认 0",
    )
    parser.add_argument(
        "--record-result-seconds",
        type=float,
        default=8.0,
        help="运行结束后切到本轮结果页再录几秒，只对 window 模式生效；0 关闭，默认 8",
    )
    parser.add_argument(
        "--record-hold-seconds",
        type=float,
        default=5.0,
        help="片尾把最后一帧原样停住几秒，播放时能看清结论页；0 关闭，默认 5",
    )
    parser.add_argument(
        "--no-record-log-overlay",
        dest="record_log_overlay",
        action="store_false",
        help="不在画面底部叠加 run.log 实时尾部（默认叠加，用来证明这一轮是真跑出来的）",
    )


def _add_scholar_arguments(parser: argparse.ArgumentParser) -> None:
    """换学者用的覆盖参数：不给任何一项就沿用配置文件里的学者。"""
    group = parser.add_argument_group("学者覆盖（默认沿用配置文件）")
    group.add_argument("--scholar", default="", help="学者姓名（中文或英文），如 --scholar Zhang San")
    group.add_argument("--homepage", default="", help="学者主页或学院教师页 URL")
    group.add_argument("--affiliation", default="", help="任职机构，用于同名消歧")
    group.add_argument("--orcid", default="", help="ORCID，格式 0000-0000-0000-000X（可从 ORCID 页面复制）")
    group.add_argument("--variant", action="append", default=[], help="英文/其他署名词形，可重复")
    group.add_argument("--year-from", type=int, default=None, help="调查起始年份")
    group.add_argument("--year-to", type=int, default=None, help="调查截止年份")
    group.add_argument("--whitelist-file", default="", help="补充调查的论文清单，一行一个标题，# 开头为注释")


def _cmd_new_scholar(args: argparse.Namespace) -> int:
    """为另一位学者生成独立配置，不动默认配置文件。"""
    import re

    import yaml

    overrides = _scholar_overrides(args)
    name = str(overrides["name"]).strip()
    if not name:
        raise SystemExit("必须用 --scholar 指定学者姓名，例如 --scholar 张伟")
    homepage = str(overrides["homepage"]).strip()
    orcid = str(overrides["orcid"]).strip()
    affiliation = str(overrides["affiliation"]).strip()
    if not homepage and not orcid and not affiliation:
        raise SystemExit(
            "机构、主页、ORCID 至少填一个：只给姓名无法确认同名作者"
            "（--affiliation 机构 / --homepage URL / --orcid 0000-…）"
        )
    slug = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fa5]+", "_", name).strip("_") or "scholar"
    out = Path(args.out or f"configs/{slug}.yaml")
    if out.exists() and not args.force:
        raise SystemExit(f"{out} 已存在；确认要覆盖请加 --force")
    out.parent.mkdir(parents=True, exist_ok=True)
    year_from = overrides["year_from"] or 2015
    year_to = overrides["year_to"] or 2026
    data = {
        "schema_version": "0.1.0",
        "scholar": {
            "name": name,
            "name_variants": overrides["variants"] or [],
            "homepage": homepage,
            "affiliation": overrides["affiliation"] or "",
            "orcid": overrides["orcid"] or "",
            "year_from": int(year_from),
            "year_to": int(year_to),
            "focus": "",
            "collaborators": [],
            "whitelist_titles": overrides["whitelist_titles"] or [],
            "budget": {
                # 与默认配置一致：不限量。想给一轮加闸就在生成的文件里改成数字。
                "max_searches": None,
                "max_downloads": None,
                "max_identity_calls": None,
                "max_llm_calls": None,
                "max_wall_seconds": None,
            },
        },
        "identity": {"titles_registry": "", "titles_registry_urls": []},
        "fulltext": {
            "grobid_url": "",
            "download_dir": f"data/fulltext/{slug}",
        },
        "report": {
            "template": "src/citation_agent/report/render/template.md",
            "title": f"{name}代表作引用影响力调研报告",
            "eval_reports": ["examples/eval/eval_pdf_gold/eval_report.json"],
        },
    }
    header = (
        f"# 由 `citation-agent new-scholar` 生成：{name}\n"
        "# 默认学者仍取默认配置文件，本文件是独立档案。\n"
        "# 运行期按 scholar 的姓名/主页/ORCID 与 collection 的年份范围实时抓取；\n"
        "# 代表作由程序从抓到的发表记录里筛选，不在配置中预先指定篇目。\n\n"
    )
    out.write_text(header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"已生成学者配置: {out}", file=sys.stderr)
    print(str(out))
    return 0


def _cmd_env_check(args: argparse.Namespace) -> int:
    """检查密钥与数据源：只报状态，不打印任何密钥原文。"""
    load_env()
    print("密钥与身份信息（统一存放在项目根 .env，模板 .env.example，说明 docs/api_setup.md）")
    print("| 变量 | 状态 | 用途 | 获取方式 |")
    print("|---|---|---|---|")
    missing_required = []
    for name, level, purpose, how in ENV_SPEC:
        value = os.environ.get(name, "")
        state = _masked(value)
        print(f"| `{name}` | {state} | {purpose}（{level}） | {how} |")
        if level == "必填" and not value:
            missing_required.append(name)
    print()
    if os.environ.get("CONTACT_EMAIL"):
        email = os.environ["CONTACT_EMAIL"]
        local, _, domain = email.partition("@")
        shown = f"{local[:2]}…@{domain}" if domain else _masked(email)
        print(f"联系方式（用于 Crossref/arXiv 的 User-Agent）: {shown}")
    else:
        print("联系方式: 未配置（建议设 CONTACT_EMAIL，公开接口的礼貌池要求可联系到人）")
    print()
    status = _probe_sources(quiet=True)
    print()
    print("数据源可达性（200/202 表示可达；429 表示被限流，配 key 或换时段）")
    for name, state in status.items():
        print(f"- {name}: {state}")
    print()
    llm_cfg = load_config(args.config)
    llm = LLMClient(
        base_url=llm_cfg.get("llm.base_url"),
        model=llm_cfg.get("llm.model"),
        api_key=llm_cfg.get("llm.api_key") or None,
        timeout=30,
    )
    if llm.available:
        try:
            llm.chat_json("只回 JSON", '返回 {"ok": true}')
            print(f"LLM: 可用（{llm_cfg.get('llm.base_url')} / {llm_cfg.get('llm.model')}）")
        except Exception as exc:  # noqa: BLE001 - 体检只报状态
            print(f"LLM: 配置齐但调用失败（{type(exc).__name__}: {str(exc)[:120]}）")
    else:
        print("LLM: 未配置或缺少字段（需要 LLM_API_KEY / LLM_BASE_URL / LLM_MODEL）")
    print()
    # 这里必须报"真正生效"的值：yaml 的 fulltext.grobid_url 会覆盖环境变量 GROBID_URL，
    # 只看 os.environ 会在 yaml 留空时打出"可用"的假绿灯（2026-12-17 实测踩过）。
    from_env = os.environ.get("GROBID_URL", "").strip()
    grobid_cfg = load_config(args.config).get("fulltext.grobid_url", "") or ""
    grobid = str(grobid_cfg).strip()
    if not grobid:
        print("GROBID: 未配置 → 引用定位退化为 approx_location（页码 + 字符区间），报告会注明")
        if from_env:
            print(f"        注意：.env 里有 GROBID_URL={from_env}，但 {args.config} 的 fulltext.grobid_url 为空，")
            print("        按配置优先级以 yaml 为准，等于没启用；要启用请改 yaml 那一行。")
        else:
            print("        想启用：tools\\grobid_start.ps1 -WriteEnv（需先装 Docker），见 docs/api_setup.md")
    else:
        alive = ""
        try:
            resp = requests.get(grobid.rstrip("/") + "/api/isalive", timeout=8)
            alive = "true" if resp.ok and "true" in resp.text.lower() else f"HTTP {resp.status_code}"
        except requests.RequestException as exc:
            alive = type(exc).__name__
        source = "yaml" if grobid != from_env else "env/yaml 一致"
        print(f"GROBID: {grobid}（来自 {source}）→ {alive}" + ("（可用）" if alive == "true" else "（不可用，会按近似定位继续）"))
    print()
    if missing_required:
        print("仍有必填项缺失: " + "、".join(missing_required), file=sys.stderr)
        return 1
    return 0


def _cmd_library(args: argparse.Namespace) -> int:
    """全文库治理：按学者/年份看存量，按天或体积清掉冷门篇目，导出清单。"""
    from .fulltext import library

    config = load_config(args.config)
    root = Path(args.dir) if args.dir else resolve(config.get("fulltext.download_dir", "data/fulltext"))
    if args.backfill_run:
        result = library.backfill_from_run(root, args.backfill_run)
        if result["updated"]:
            print(f"已从 {args.backfill_run} 补写 {result['updated']} 篇元数据")
        else:
            print(f"没有可补写的条目：{result['skipped'] or '该运行里没有对应的全文'}")
    if args.assign_scholar:
        result = library.assign_scholar(root, args.assign_scholar, overwrite=args.overwrite)
        print(f"已把 {result['updated']} 篇补记为 {result['scholar']} 名下")
    if args.index or args.assign_scholar:
        built = library.build_catalog(root)
        print(
            f"已重建目录 {built['catalog']}（{built['items']} 篇，"
            f"新建浏览视图 {built['views_created']} 个）"
        )
    if args.export:
        path = library.export_csv(root, args.export)
        print(f"已导出清单 {path}")
    if args.prune_mb is not None or args.prune_days is not None:
        result = library.prune(
            root,
            max_mb=args.prune_mb,
            older_than_days=args.prune_days,
            scholar=args.scholar or None,
            dry_run=args.dry_run,
        )
        verb = "将清理" if result["dry_run"] else "已清理"
        print(
            f"{verb} {result['items']} 篇 / {result['files']} 个文件，"
            f"释放 {result['mb']} MB；剩余 {result['left_mb']} MB"
        )
        if result["sample"]:
            print("样例: " + "，".join(result["sample"]))
        if result["dry_run"]:
            print("这是预演，没有删除任何文件；去掉 --dry-run 才真正清理。")
    if args.prune_orphans:
        result = library.prune_orphans(root, min_age_days=args.orphan_min_days, dry_run=args.dry_run)
        verb = "将清理" if result["dry_run"] else "已清理"
        print(f"{verb}孤立解析缓存 {result['files']} 个文件，释放 {result['mb']} MB")
    if args.list is not None:
        filtered = bool(args.scholar or args.year_from is not None or args.year_to is not None or args.query)
        if filtered:
            rows = library.query(
                root,
                scholar=args.scholar,
                year_from=args.year_from,
                year_to=args.year_to,
                text=args.query,
                limit=args.list or None,
            )
        else:
            rows = library.entries(root, check_parsed=True)[: args.list or None]
        if not rows:
            print("全文库是空的" if not filtered else "没有符合筛选条件的篇目")
        for row in rows:
            mb = float(row["mb"]) if row.get("mb") not in (None, "") else row.get("bytes", 0) / 1024 / 1024
            has_tei = row.get("tei") in (True, "yes", "True")
            has_parsed = row.get("parsed") in (True, "yes", "True")
            print(
                f"{library._fmt_time(row.get('last_used')) or '未知':>10}  "
                f"{mb:6.1f} MB  "
                f"{'TEI' if has_tei else '---'}  "
                f"{'P' if has_parsed else '-'}  "
                f"{row['source_id']}  {str(row.get('year') or '----'):>4}  "
                f"{(row.get('title') or '')[:56]}"
            )
    stats = library.stats(root)
    print(f"全文库: {stats['dir']}")
    print(
        f"篇数 {stats['items']}，体积 {stats['mb']} MB；"
        f"有 TEI {stats['with_tei']} 篇，已解析 {stats['parsed']} 篇，有元数据 {stats['with_meta']} 篇"
    )
    if stats["by_scholar"]:
        print("按学者: " + "，".join(f"{k}={v['files']}篇/{v['mb']}MB" for k, v in stats["by_scholar"].items()))
    if stats["by_decade"]:
        print("按年份: " + "，".join(f"{k}={v}篇" for k, v in stats["by_decade"].items()))
    print("清理看的是「最近使用时间」而不是文件 mtime：被复用的旧 PDF 不会被误判成冷门。")
    print(
        f"按学者/年份浏览: {root / library.SCHOLAR_DIR}"
        "（硬链接，与正文本体同一份数据，不占额外空间）"
    )
    print("这是长期存档而不是缓存：没有 TTL，只有显式 --prune-mb/--prune-days 才会删。")
    return 0


def _cmd_cache(args: argparse.Namespace) -> int:
    """缓存治理：看体积、列条目、打包带走、清空、按上限裁剪。默认只统计不删。"""
    from .utils.cache import DiskCache

    config = load_config(args.config)
    cache = DiskCache(config.cache_dir, ttl=int(config.get("http.cache_ttl", 86400)))
    if args.clear:
        removed = cache.clear()
        print(f"已清空 {cache.root}（删除 {removed} 个文件）")
        return 0
    if args.prune_mb is not None:
        removed = cache.prune(args.prune_mb)
        print(f"按上限 {args.prune_mb} MB 裁剪 {cache.root}（删除 {removed} 个文件）")
    if args.export:
        path = cache.export_zip(args.export)
        print(f"已打包 {path}（{path.stat().st_size / 1024 / 1024:.1f} MB）")
    if args.list is not None:
        rows = cache.entries(limit=args.list or None, namespace=args.namespace or None)
        if not rows:
            print("没有匹配的缓存条目")
        for row in rows:
            flag = "过期" if row["expired"] else "有效"
            print(
                f"{row['age_hours']:>7.1f}h  {row['bytes']:>9,} B  {flag}  "
                f"{row['namespace']}/{row['key']}"
            )
    stats = cache.stats()
    print(f"缓存目录: {stats['root']}")
    print(f"文件数: {stats['files']}，体积: {stats['bytes'] / 1024 / 1024:.1f} MB，TTL: {stats['ttl_seconds']}s")
    if stats["namespaces"]:
        print("按命名空间: " + "，".join(f"{k}={v}" for k, v in stats["namespaces"].items()))
    print("说明：跨运行缓存与 outputs/<run>/cache 的运行快照是两套目录，清这里不影响已产出的运行。")
    print("      缓存是普通 JSON 文件，可直接拷/删；`--export 路径` 打包，`--list` 逐条核对。")
    return 0


def _cmd_review_report(args: argparse.Namespace) -> int:
    """把人工回填的结论收成一份独立记录：改判条目逐条列出，并注明理由。"""
    from .report import review as manual_review

    run = Path(args.run)
    if not run.is_dir():
        print(f"{run} 不是目录", file=sys.stderr)
        return 2
    rows = manual_review.read_sheet(run)
    text = manual_review.render_markdown(rows)
    target = run / manual_review.REPORT_NAME
    target.write_text(text, encoding="utf-8")
    stats = manual_review.summarize(rows)
    print(f"已写出 {target}")
    print(
        f"证据 {stats['total']} 条：维持 {stats['kept']}、改判 {stats['changed']}、"
        f"其他表述 {stats['other']}、未回填 {stats['pending']}"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    # 先加载 .env：LLM/S2/OpenAlex 的密钥都在环境变量里读，不加载就等于没配
    load_env()
    parser = argparse.ArgumentParser(prog="citation-agent", description="学者引用调研智能体")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="端到端运行")
    run_parser.add_argument("--config", default="configs/chenlu.yaml")
    run_parser.add_argument(
        "--offline",
        action="store_true",
        help="不访问网络；只能与 --replay 搭配，用于重放已跑过的元数据快照",
    )
    run_parser.add_argument(
        "--corpus",
        choices=["online"],
        default="online",
        help="语料来源只有 online：论文与引文一律由程序按输入范围运行时下载",
    )
    run_parser.add_argument("--out", default="", help="输出目录")
    run_parser.add_argument(
        "--identity-live",
        action="store_true",
        help=(
            "cache-only 轮里只放行作者档案查询（OpenAlex/S2/ORCID）补一次身份核验；"
            "搜索结果与全文仍只读缓存，补到的档案会写进共享快照库供后续复用"
        ),
    )
    run_parser.add_argument(
        "--stability-threshold",
        type=float,
        default=None,
        help="代表作稳定率门槛（默认取配置 selection.stability_threshold；篇数由入选口径决定）",
    )
    run_parser.add_argument(
        "--repr-mode",
        choices=["band", "score", "rank"],
        default=None,
        help="代表作入选口径：score=分数门槛（默认 6.0）、band=分数自然断点、rank=分数前 N 名",
    )
    run_parser.add_argument(
        "--repr-cut",
        type=float,
        default=None,
        help="配合 --repr-mode：score 填分数门槛（默认 6.0），rank 填前 N 名（默认 5），band 忽略",
    )
    run_parser.add_argument(
        "--read-per-target",
        type=int,
        default=None,
        metavar="N",
        help=(
            "每篇代表作最多取到多少篇施引文献的正文（0 = 不限；默认取配置 retrieval.max_per_target）。"
            "额度按“真的拿到正文”计：拿不到正文的候选不占额度，满额后才跳过该篇后面的候选"
        ),
    )
    run_parser.add_argument(
        "--llm-prefilter",
        action="store_true",
        default=None,
        help=(
            "开启本地预筛选：语境里既没有目标论文的标题词、也没有作者-年份与引用标记时，"
            "直接记 unclear 且不计一次模型调用（默认关；关掉时与原来完全一致）"
        ),
    )
    run_parser.add_argument(
        "--llm-batch-size",
        type=int,
        default=None,
        metavar="N",
        help=(
            "批量判定：把同一篇代表作的多条候选合并成一次模型请求（1 = 逐条，默认取配置 "
            "judgment.batch_size）。只减少调用次数，不改变任何一条的校验与降级路径"
        ),
    )
    run_parser.add_argument(
        "--allow-heuristic",
        action="store_true",
        help="没有 LLM 也允许运行（判定退化为关键词基线，报告会标注；仅用于演示）",
    )
    run_parser.add_argument(
        "--disable-source",
        action="append",
        default=[],
        choices=list(SOURCE_KEYS),
        metavar="SOURCE",
        help="本轮关闭某个数据源（可重复）：" + "、".join(SOURCE_KEYS),
    )
    run_parser.add_argument(
        "--enable-source",
        action="append",
        default=[],
        choices=list(SOURCE_KEYS),
        metavar="SOURCE",
        help="本轮打开某个数据源（可重复），用于临时启用默认关闭的 clarivate",
    )
    run_parser.add_argument("--replay", help="从既有 A 输出目录重放元数据，B/C 正常执行")
    _add_cache_mode_argument(run_parser)
    _add_record_arguments(run_parser)
    _add_scholar_arguments(run_parser)
    run_parser.set_defaults(func=_cmd_run)

    collect_parser = sub.add_parser("collect", help="只跑 A，生成可供全文模块使用的真实元数据")
    collect_parser.add_argument("--config", default="configs/chenlu.yaml")
    collect_parser.add_argument("--out", default="outputs/a")
    collect_parser.add_argument("--replay", help="指定有 cache/ 的调查目录，全程不联网")
    collect_parser.add_argument("--half-budget", action="store_true", help="预算减半实验")
    collect_parser.add_argument("--stability-threshold", type=float, default=None)
    collect_parser.add_argument("--repr-mode", choices=["band", "score", "rank"], default=None)
    collect_parser.add_argument("--repr-cut", type=float, default=None)
    collect_parser.add_argument(
        "--disable-source",
        action="append",
        default=[],
        choices=list(SOURCE_KEYS),
        metavar="SOURCE",
    )
    collect_parser.add_argument(
        "--enable-source",
        action="append",
        default=[],
        choices=list(SOURCE_KEYS),
        metavar="SOURCE",
    )
    _add_cache_mode_argument(collect_parser)
    collect_parser.set_defaults(func=_cmd_collect)

    scholar_parser = sub.add_parser("new-scholar", help="为另一位学者生成独立配置文件")
    scholar_parser.add_argument("--out", default="", help="输出 yaml 路径，默认 configs/<姓名>.yaml")
    scholar_parser.add_argument("--force", action="store_true", help="允许覆盖已存在的文件")
    _add_scholar_arguments(scholar_parser)
    scholar_parser.set_defaults(func=_cmd_new_scholar)

    validate_parser = sub.add_parser("validate", help="校验报告与证据表一致性")
    validate_parser.add_argument("--evidence", required=True)
    validate_parser.add_argument("--report", required=True)
    validate_parser.set_defaults(func=_cmd_validate)

    env_parser = sub.add_parser("env-check", help="体检：密钥是否就绪、数据源是否可达、LLM 是否可用")
    env_parser.add_argument("--config", default="configs/chenlu.yaml")
    env_parser.set_defaults(func=_cmd_env_check)

    cache_parser = sub.add_parser(
        "cache", help="缓存治理：体积统计 / 条目列表 / 打包导出 / 清空 / 按上限裁剪"
    )
    cache_parser.add_argument("--config", default="configs/chenlu.yaml")
    cache_parser.add_argument("--clear", action="store_true", help="清空跨运行缓存")
    cache_parser.add_argument("--prune-mb", type=float, default=None, help="按体积上限裁剪（MB）")
    cache_parser.add_argument(
        "--list",
        nargs="?",
        type=int,
        const=20,
        default=None,
        help="按新到旧列出条目（可给条数，默认 20）：看得到每条的年龄与是否过期",
    )
    cache_parser.add_argument("--namespace", default="", help="配合 --list：只看 http/text/llm/snapshot")
    cache_parser.add_argument(
        "--export",
        default="",
        help="把整个缓存打成 zip（给目录则自动命名），便于清理前备份或换机复查",
    )
    cache_parser.set_defaults(func=_cmd_cache)

    library_parser = sub.add_parser(
        "library", help="全文库治理：按学者/年份看存量、列出篇目、导出清单、按天数或体积清理"
    )
    library_parser.add_argument("--config", default="configs/chenlu.yaml")
    library_parser.add_argument(
        "--dir", default="", help="全文目录，默认取配置里的 fulltext.download_dir"
    )
    library_parser.add_argument(
        "--list",
        nargs="?",
        type=int,
        const=20,
        default=None,
        help="按最近使用时间列出篇目（可给条数，默认 20）",
    )
    library_parser.add_argument("--export", default="", help="把清单导出成 CSV")
    library_parser.add_argument(
        "--index",
        action="store_true",
        help="重建 catalog.csv/catalog.json，并补齐 by-scholar/<学者>/<年份> 浏览视图",
    )
    library_parser.add_argument(
        "--assign-scholar",
        default="",
        help="把还没有归属的旧条目归到该学者名下（已有归属的不动，除非加 --overwrite）",
    )
    library_parser.add_argument("--overwrite", action="store_true", help="配合 --assign-scholar 覆盖已有归属")
    library_parser.add_argument("--year-from", type=int, default=None, help="只看该年份及以后")
    library_parser.add_argument("--year-to", type=int, default=None, help="只看该年份及以前")
    library_parser.add_argument("--query", default="", help="按题名/DOI/来源 ID 关键词筛")
    library_parser.add_argument(
        "--backfill-run", default="", help="用某次运行的 handoff.csv 给已有文件补标题/年份/DOI"
    )
    library_parser.add_argument("--prune-mb", type=float, default=None, help="把总体积裁到该上限（MB）")
    library_parser.add_argument(
        "--prune-days", type=float, default=None, help="清掉超过这么多天没用过的篇目"
    )
    library_parser.add_argument("--scholar", default="", help="只处理某个学者子目录")
    library_parser.add_argument(
        "--prune-orphans", action="store_true", help="清掉没有对应原文的解析缓存（版本升级后的残留）"
    )
    library_parser.add_argument(
        "--orphan-min-days", type=float, default=1.0, help="孤立缓存至少放了几天才清（默认 1）"
    )
    library_parser.add_argument("--dry-run", action="store_true", help="只预演清理，不真的删文件")
    library_parser.set_defaults(func=_cmd_library)

    eval_parser = sub.add_parser("evaluate", help="在人工标注集上评测判定质量（macro-F1）")
    eval_parser.add_argument("--gold", default="examples/eval/gold_pdf_contexts.jsonl")
    eval_parser.add_argument("--config", default="configs/chenlu.yaml")
    eval_parser.add_argument("--out", default="outputs/eval")
    eval_parser.add_argument("--heuristic", action="store_true", help="强制使用关键词基线，不调用 LLM")
    eval_parser.add_argument(
        "--ablations",
        action="store_true",
        help="跑消融：去章节脚手架 / 只给引用句 / 关键词基线对照，写 ablation_report.json",
    )
    eval_parser.add_argument(
        "--mapping",
        choices=["scicite", "aclarc"],
        default=None,
        help="外部数据集类别映射（SciCite / ACL-ARC）；不填则按本项目八类 gold 读取",
    )
    eval_parser.add_argument(
        "--external",
        action="append",
        default=[],
        metavar="NAME:PATH",
        help=(
            "外部对照数据集，可重复：scicite:path/to/dev.jsonl；"
            "输出到 eval_external_report.json，与主 gold 分开报告"
        ),
    )
    eval_parser.set_defaults(func=_cmd_evaluate)

    republish_parser = sub.add_parser(
        "republish", help="只重渲染某次运行的 dashboard.html（模板或脚本改过时用）"
    )
    republish_parser.add_argument("--run", required=True, help="运行目录，如 outputs/live_v21")
    republish_parser.add_argument(
        "--config",
        default="configs/chenlu.yaml",
        help="运行配置，用于补齐旧运行目录缺失的评测报告",
    )
    republish_parser.add_argument(
        "--report",
        action="store_true",
        help="同时用当前模板重渲染 report.md / report.html（只改文案、不重跑抓取时用）",
    )
    republish_parser.set_defaults(func=_cmd_republish)

    review_parser = sub.add_parser(
        "review-report", help="回收人工复核表 review_evidence.csv，生成人工复核记录.md"
    )
    review_parser.add_argument("--run", required=True, help="运行目录，如 outputs/live_final_1216_v7")
    review_parser.set_defaults(func=_cmd_review_report)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
