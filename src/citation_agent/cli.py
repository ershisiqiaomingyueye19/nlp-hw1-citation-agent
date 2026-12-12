"""命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .agent.llm import LLMClient
from .agent.orchestrator import CitationAgent
from .config import load_config
from .judgment.evaluation import evaluate, format_summary, load_external, load_gold, write_evaluation
from .report.validators import validate_report
from .schemas import EvidenceItem


def _cmd_run(args: argparse.Namespace) -> int:
    agent = CitationAgent(args.config, offline=args.offline, output_dir=args.out or None)
    meta = agent.run(replay=args.replay)
    print(json.dumps(
        {
            "output_dir": str(agent.output_dir),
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
        llm = LLMClient(
            base_url=config.get("llm.base_url"),
            model=config.get("llm.model"),
            timeout=int(config.get("llm.timeout", 60)),
            temperature=float(config.get("llm.temperature", 0.0)),
        )
    gold = load_external(args.gold, args.mapping) if args.mapping else load_gold(args.gold)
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="citation-agent", description="学者引用调研智能体")
    sub = parser.add_subparsers(dest="command", required=True)

    run_parser = sub.add_parser("run", help="端到端运行")
    run_parser.add_argument("--config", default="configs/chenlu.yaml")
    run_parser.add_argument("--offline", action="store_true", help="使用 examples/demo 的合成数据")
    run_parser.add_argument("--out", default="", help="输出目录")
    run_parser.add_argument("--replay", help="从既有 A 输出目录重放元数据，B/C 正常执行")
    run_parser.set_defaults(func=_cmd_run)

    collect_parser = sub.add_parser("collect", help="只跑 A，生成可供全文模块使用的真实元数据")
    collect_parser.add_argument("--config", default="configs/chenlu.yaml")
    collect_parser.add_argument("--out", default="outputs/a")
    collect_parser.add_argument("--replay", help="指定有 cache/ 的调查目录，全程不联网")
    collect_parser.add_argument("--half-budget", action="store_true", help="预算减半实验")
    collect_parser.set_defaults(func=_cmd_collect)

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
