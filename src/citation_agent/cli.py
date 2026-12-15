"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

from .agent.llm import LLMClient
from .agent.orchestrator import CitationAgent
from .config import load_config
from .judgment.evaluation import (
    evaluate,
    format_summary,
    load_external,
    load_gold,
    run_ablations,
    write_evaluation,
)
from .report.validators import validate_report
from .schemas import EvidenceItem
from .utils.env import load_env


DBLP_PROBE = "https://dblp.org/search/publ/api?q=WebSRC&format=json&h=1"


def _assert_online_sources_reachable(corpus: str) -> None:
    """在线链路的第一跳是 dblp（学者作品列表）。

    dblp 对脚本常返 202 反爬挑战页；一旦拿不到，在线线跑满预算也不会有任何候选。
    与其等半小时交白卷，不如十秒内告诉用户换 `--corpus manual`。
    放在 CLI 层而不是编排层，是为了不打扰用假 HttpClient 的单测。
    """
    if corpus != "online":
        return
    try:
        response = requests.get(DBLP_PROBE, timeout=10, headers={"User-Agent": "citation-agent/0.1"})
    except requests.RequestException as exc:
        raise SystemExit(
            f"在线采集入口 dblp.org 连接失败（{type(exc).__name__}）。"
            "在线线依赖 dblp 取学者作品列表；请改用 --corpus manual，"
            "或先恢复对 dblp 的访问后再跑在线线。"
        ) from exc
    if response.status_code != 200:
        raise SystemExit(
            f"在线采集入口 dblp.org 返回 HTTP {response.status_code}（多为反爬挑战页）。"
            "在线线拿不到作品列表就无法产生候选；请改用 --corpus manual，"
            "或在可访问 dblp 的网络下先执行 `citation-agent collect` 生成 cache 供 --replay 使用。"
        )


def _scholar_overrides(args: argparse.Namespace) -> dict:
    """收集命令行里显式给出的学者字段；默认（不给）就是 configs/chenlu.yaml 里的陈露。"""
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
        "citlist": getattr(args, "citlist", "") or "",
        "fulltext_dir": getattr(args, "fulltext_dir", "") or "",
        "authors_csv": getattr(args, "authors_csv", "") or "",
    }


def _cmd_run(args: argparse.Namespace) -> int:
    _assert_online_sources_reachable("online" if args.corpus == "auto" and not args.offline else args.corpus)
    overrides = _scholar_overrides(args)
    agent = CitationAgent(
        args.config,
        offline=args.offline,
        output_dir=args.out or None,
        corpus=args.corpus,
        overrides=overrides,
    )
    profile = agent.config.get("scholar", {})
    print(f"目标学者：{profile.get('name', '')}（{profile.get('affiliation', '未填机构')}）", file=sys.stderr)
    meta = agent.run(replay=args.replay)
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
    agent = CitationAgent(args.config, output_dir=args.out)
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
            timeout=int(config.get("llm.timeout", 60)),
            temperature=float(config.get("llm.temperature", 0.0)),
            cache=DiskCache(config.cache_dir, ttl=int(config.get("http.cache_ttl", 86400))),
        )
    gold = load_external(args.gold, args.mapping) if args.mapping else load_gold(args.gold)
    if args.ablations:
        results = run_ablations(gold, llm)
        out_dir = Path(args.out or "outputs/eval")
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "ablation_report.json"
        path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
        print("| 变体 | n | 模式 | macro-F1 |")
        print("|---|---|---|---|")
        for name, result in results.items():
            print(f"| {name} | {result['n']} | {result['mode']} | {result['macro_f1']:.4f} |")
        print(f"消融报告: {path}")
        return 0
    result = evaluate(gold, llm)
    path = write_evaluation(result, args.out or "outputs/eval")
    print(format_summary(result))
    print(f"评测报告: {path}")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    evidence_path = Path(args.evidence)
    report_path = Path(args.report)
    if not evidence_path.exists() or not report_path.exists():
        print("证据表或报告不存在", file=sys.stderr)
        return 2
    rows = json.loads(evidence_path.read_text(encoding="utf-8"))
    evidence = [EvidenceItem(**row) for row in rows]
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


def _add_scholar_arguments(parser: argparse.ArgumentParser) -> None:
    """换学者用的覆盖参数：不给任何一项就沿用配置文件（默认陈露）。"""
    group = parser.add_argument_group("学者覆盖（默认沿用配置文件）")
    group.add_argument("--scholar", default="", help="学者姓名，如 --scholar 陈露")
    group.add_argument("--homepage", default="", help="学者主页或学院教师页 URL")
    group.add_argument("--affiliation", default="", help="任职机构，用于同名消歧")
    group.add_argument("--orcid", default="", help="ORCID，如 0000-0001-8687-4806")
    group.add_argument("--variant", action="append", default=[], help="英文/其他署名词形，可重复")
    group.add_argument("--year-from", type=int, default=None, help="调查起始年份")
    group.add_argument("--year-to", type=int, default=None, help="调查截止年份")
    group.add_argument("--whitelist-file", default="", help="代表作清单文件，一行一个标题，# 开头为注释")
    group.add_argument("--citlist", default="", help="manual 语料的 downloads.csv 路径")
    group.add_argument("--fulltext-dir", default="", help="manual 语料的 PDF 目录")
    group.add_argument("--authors-csv", default="", help="manual 语料的作者侧表（可选）")


def _cmd_new_scholar(args: argparse.Namespace) -> int:
    """为另一位学者生成独立配置，不动 configs/chenlu.yaml（默认仍是陈露）。"""
    import re

    import yaml

    overrides = _scholar_overrides(args)
    name = str(overrides["name"]).strip()
    if not name:
        raise SystemExit("必须用 --scholar 指定学者姓名，例如 --scholar 张伟")
    homepage = str(overrides["homepage"]).strip()
    if not homepage:
        raise SystemExit(
            "必须用 --homepage 指定学者主页或学院教师页：在线线首跳要读主页作品列表"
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
                "max_searches": 200,
                "max_downloads": 80,
                "max_identity_calls": 1200,
                "max_llm_calls": 2000,
                "max_wall_seconds": 1800,
            },
        },
        "identity": {"titles_registry": "examples/identity/titles_registry_production.json"},
        "fulltext": {
            "grobid_url": "",
            "download_dir": f"data/fulltext/{slug}",
        },
        "report": {
            "template": "src/citation_agent/report/template.md",
            "title": f"{name}代表作引用影响力调研报告",
            "eval_reports": ["examples/eval/eval_pdf_gold/eval_report.json"],
        },
        "manual": {
            "citlist": f"examples/scholars/{slug}/citlist/downloads.csv",
            "fulltext_dir": f"examples/scholars/{slug}/fulltext",
            "health": f"examples/scholars/{slug}/citlist/pdf_health.json",
            "authors_csv": f"examples/scholars/{slug}/citlist/authors.csv",
            "representatives": {},
        },
    }
    header = (
        f"# 由 `citation-agent new-scholar` 生成：{name}\n"
        "# 默认学者仍是 configs/chenlu.yaml 里的陈露，本文件是独立档案。\n"
        "# 在线线还需补 collection.anchor_doi / dblp_pid（见 README「换一位学者」）；\n"
        "# manual 线需先建 citlist/downloads.csv 与 fulltext/，并把 representatives 填全。\n\n"
    )
    out.write_text(header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(f"已生成学者配置: {out}", file=sys.stderr)
    print(str(out))
    return 0


def main(argv: list[str] | None = None) -> int:
    # 先加载 .env：LLM/S2/OpenAlex 的密钥都在环境变量里读，不加载就等于没配
    load_env()
    parser = argparse.ArgumentParser(prog="citation-agent", description="学者引用调研智能体")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="端到端运行")
    run_parser.add_argument("--config", default="configs/chenlu.yaml")
    run_parser.add_argument("--offline", action="store_true", help="不访问网络（demo 语料）")
    run_parser.add_argument(
        "--corpus",
        choices=["auto", "demo", "manual", "online"],
        default="auto",
        help="语料来源：auto（offline 用 demo）/ demo / manual（人工下载清单+本地 PDF）/ online",
    )
    run_parser.add_argument("--out", default="", help="输出目录")
    run_parser.add_argument("--replay", help="从既有 A 输出目录重放元数据，B/C 正常执行")
    _add_scholar_arguments(run_parser)
    run_parser.set_defaults(func=_cmd_run)

    collect_parser = sub.add_parser("collect", help="只跑 A，生成可供全文模块使用的真实元数据")
    collect_parser.add_argument("--config", default="configs/chenlu.yaml")
    collect_parser.add_argument("--out", default="outputs/a")
    collect_parser.add_argument("--replay", help="指定有 cache/ 的调查目录，全程不联网")
    collect_parser.add_argument("--half-budget", action="store_true", help="预算减半实验")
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

    eval_parser = sub.add_parser("evaluate", help="在人工标注集上评测判定质量（macro-F1）")
    eval_parser.add_argument("--gold", default="examples/eval/gold_labels.jsonl")
    eval_parser.add_argument("--config", default="configs/demo.yaml")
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
    eval_parser.set_defaults(func=_cmd_evaluate)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
