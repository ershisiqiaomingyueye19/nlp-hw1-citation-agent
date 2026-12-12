#!/usr/bin/env python
"""B 线验收物生成：全文命中率 / 锚定抽检表 / 定位失败案例集。

对应 ``docs/division_of_work.md`` 里 B 线要求交付的三样东西：

1. **全文命中率统计** —— 读 ``coverage.json`` 与 ``data/fulltext/attempts.jsonl``，
   拆分"拿不到全文"的原因码，并单独统计 GROBID 结构化成功 / 降级比例。
2. **锚定准确率抽检表** —— 从 ``evidence.json`` 确定性抽样（默认 30 条），
   生成带空人工判定列的 CSV，供人工逐条核对"这段短引是否真的指向目标论文"。
3. **定位失败案例集** —— 汇总五跳失败原因码，以及"拿到全文但没定位到目标语境"
   的来源，供报告"局限"一节引用。

用法::

    python scripts/fulltext_stats.py --run outputs/chenlu --out outputs/b-fulltext

不依赖第三方库，只读产物文件，可重复执行。
"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REASON_LABELS = {
    "no_url": "元数据里没有任何可下载地址",
    "paywall": "403/401 付费墙或拒绝访问",
    "network": "网络错误或 4xx/5xx",
    "empty_body": "响应为空",
    "no_http_client": "未构造 HTTP 客户端（离线模式）",
    "grobid_unavailable": "GROBID 不可用，退回 PyMuPDF 纯文本",
    "no_biblio_anchors": "TEI 缺少 biblio 锚点，无法定位 callout",
}

DECISION_REASON = re.compile(r"失败原因码:\s*(\[[^\]]*\])")

SPOTCHECK_COLUMNS = [
    "evidence_id",
    "source_id",
    "target_paper_id",
    "category",
    "judge_method",
    "read_version",
    "page",
    "paragraph",
    "section_title",
    "char_start",
    "char_end",
    "is_approx",
    "quote_verified",
    "quote",
    "link",
    "人工_定位是否正确",
    "人工_失败类型",
    "人工_备注",
]

# evidence.json 把位置信息放在 location 子对象里，导出抽检表时摊平
LOCATION_FIELDS = ("page", "paragraph", "section_title", "char_start", "char_end", "is_approx")


def _load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def _ratio(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4) if denominator else 0.0


def summarise_parse_failures(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """统计"拿到了文件但解析不出来"的来源——作业要求这类必须明确标注。"""
    counter: Counter[str] = Counter()
    for row in rows:
        error = str(row.get("error") or "")
        kind = error.split(":", 1)[0].strip() or "unknown"
        counter[kind] += 1
    return {
        "count": len(rows),
        "by_kind": dict(counter.most_common()),
        "sources": [str(row.get("source_id") or "") for row in rows],
    }


def compute_hit_rate(
    coverage: dict[str, Any], trace: list[dict[str, Any]]
) -> dict[str, Any]:
    """全文命中率 + 结构化成功率 + 原因码分布。fixture 运行不计入真实命中率。"""
    real = [record for record in trace if not record.get("fixture")]
    attempted = int(coverage.get("fulltext_attempted") or len(trace))
    success = int(coverage.get("fulltext_success") or 0)
    if not success:
        success = sum(1 for record in real if record.get("status") == "fulltext")
    if not attempted:
        attempted = len(real)

    reason_counter: Counter[str] = Counter()
    for record in real:
        if record.get("status") == "fulltext":
            continue
        for code in record.get("reason_codes") or []:
            reason_counter[str(code)] += 1

    real_success = [record for record in real if record.get("status") == "fulltext"]
    fallback_counter: Counter[str] = Counter()
    tei_count = 0
    for record in real_success:
        name = str(record.get("file") or "")
        codes = [str(code) for code in (record.get("reason_codes") or [])]
        if name.endswith(".xml"):
            tei_count += 1
        if "no_biblio_anchors" in codes:
            fallback_counter["tei_without_anchors"] += 1
        if "grobid_unavailable" in codes:
            fallback_counter["grobid_unavailable"] += 1
        if name.endswith(".pdf"):
            fallback_counter["pdf_text_fallback"] += 1

    located = int(coverage.get("located") or 0)
    cited_but_no_context = int(coverage.get("cited_but_no_context") or 0)
    return {
        "fulltext_attempted": attempted,
        "fulltext_success": success,
        "hit_rate": _ratio(success, attempted),
        "located": located,
        "anchor_rate_of_fulltext": _ratio(located, success),
        "cited_but_no_context": cited_but_no_context,
        "no_fulltext": int(coverage.get("no_fulltext") or 0),
        "approx_location": int(coverage.get("approx_location") or 0),
        "approx_share_of_located": _ratio(int(coverage.get("approx_location") or 0), located),
        # 页码回填（paginate）之后，近似位置比例应当显著下降
        "page_known_share": round(1 - _ratio(int(coverage.get("approx_location") or 0), located), 4)
        if located
        else 0.0,
        "fail_reason_distribution": dict(reason_counter.most_common()),
        "fail_reason_labels": {code: REASON_LABELS.get(code, "") for code in reason_counter},
        "structured": {
            "real_fulltext_sources": len(real_success),
            "tei_sources": tei_count,
            "tei_rate_of_fulltext": _ratio(tei_count, len(real_success)),
            "pdf_text_fallback": fallback_counter["pdf_text_fallback"],
            "tei_without_anchors": fallback_counter["tei_without_anchors"],
            "grobid_unavailable": fallback_counter["grobid_unavailable"],
        },
        "note": "命中率的分母是 fulltext_attempted；fixture（离线 demo）不计入各项比例。",
    }


def build_spotcheck(evidence: list[dict[str, Any]], sample_size: int, seed: int) -> list[dict[str, Any]]:
    """确定性抽样，生成带空人工判定列的抽检行。

    抽检对象是**已定位到语境**的证据，因为锚定准确率问的是"位置对不对"。
    样本不足 30 条时全取，并在报告里注明样本量。
    """
    pool = sorted(evidence, key=lambda item: str(item.get("evidence_id", "")))
    rng = random.Random(seed)
    picked = rng.sample(pool, min(sample_size, len(pool))) if pool else []
    picked.sort(key=lambda item: str(item.get("evidence_id", "")))
    rows: list[dict[str, Any]] = []
    for item in picked:
        row = {column: "" for column in SPOTCHECK_COLUMNS}
        for column in SPOTCHECK_COLUMNS:
            if column in item:
                row[column] = item[column]
        location = item.get("location") or {}
        for field in LOCATION_FIELDS:
            if field in location:
                row[field] = location[field]
        rows.append(row)
    return rows


def collect_failures(
    trace: list[dict[str, Any]], decisions: list[dict[str, Any]], evidence: list[dict[str, Any]]
) -> dict[str, Any]:
    """定位失败案例集：五跳失败 + 拿到全文却没定位到目标语境的来源。"""
    real = [record for record in trace if not record.get("fixture")]
    no_fulltext = [
        {
            "source_id": record.get("source_id"),
            "reason_codes": record.get("reason_codes") or [],
            "attempts": record.get("attempts") or [],
        }
        for record in real
        if record.get("status") != "fulltext"
    ]

    evidence_sources = {str(item.get("source_id")) for item in evidence}
    located_but_empty = [
        {"source_id": record.get("source_id"), "file": record.get("file")}
        for record in real
        if record.get("status") == "fulltext"
        and str(record.get("source_id")) not in evidence_sources
    ]

    decision_cases = []
    for entry in decisions:
        if "全文" not in str(entry.get("trigger", "")):
            continue
        match = DECISION_REASON.search(str(entry.get("observation", "")))
        codes: list[str] = []
        if match:
            try:
                parsed = ast.literal_eval(match.group(1))
                codes = [str(code) for code in parsed]
            except (ValueError, SyntaxError):
                codes = []
        decision_cases.append(
            {
                "decision_id": entry.get("decision_id"),
                "observation": entry.get("observation"),
                "action": entry.get("action"),
                "reason_codes": codes,
            }
        )

    return {
        "no_fulltext": no_fulltext,
        "fulltext_but_not_located": located_but_empty,
        "decision_log_cases": decision_cases,
        "caveat": (
            "fulltext_but_not_located 的判定口径是「该来源取得全文，但没有为任何代表作产出证据行」；"
            "同一来源可能只对其中一篇代表作有引用，因此这里是**待人工确认的候选集**，"
            "不等于锚定失败。"
        ),
    }


def render_markdown(stats: dict[str, Any], failures: dict[str, Any], sample_rows: int) -> str:
    lines = [
        "# B 线全文与定位验收统计",
        "",
        "## 一、全文命中率",
        "",
        "| 环节 | 数量 | 比例 |",
        "|---|---|---|",
        f"| 尝试获取全文 | {stats['fulltext_attempted']} | — |",
        f"| 成功获取全文 | {stats['fulltext_success']} | {stats['hit_rate']:.2%} |",
        f"| 定位到目标语境 | {stats['located']} | {stats['anchor_rate_of_fulltext']:.2%}（占成功获取） |",
        f"| 有全文但无目标语境 | {stats['cited_but_no_context']} | — |",
        f"| 未取得全文 | {stats['no_fulltext']} | — |",
        f"| 位置近似（is_approx） | {stats['approx_location']} | {stats['approx_share_of_located']:.2%}（占已定位） |",
        f"| 位置精确（有页码且带章节） | {stats['located'] - stats['approx_location']} | {stats['page_known_share']:.2%}（占已定位） |",
        "",
        "## 二、结构化解析（GROBID）",
        "",
        "| 项 | 数量 | 比例 |",
        "|---|---|---|",
        f"| 真实取得全文的来源 | {stats['structured']['real_fulltext_sources']} | — |",
        f"| 升级为 TEI | {stats['structured']['tei_sources']} | {stats['structured']['tei_rate_of_fulltext']:.2%}（占真实来源） |",
        f"| 退回 PDF 纯文本 | {stats['structured']['pdf_text_fallback']} | — |",
        f"| GROBID 不可用 | {stats['structured']['grobid_unavailable']} | — |",
        f"| TEI 但缺 biblio 锚点 | {stats['structured']['tei_without_anchors']} | — |",
        "",
        "> 缺 biblio 锚点的 TEI 仍保留章节与页码，但正文 callout 连不到参考文献条目，",
        "> 定位必然落空。这类来源要在报告「局限」一节如实说明，不能算作「论文没被引用」。",
        "",
        "## 三、未取得全文的原因分布",
        "",
    ]
    distribution = stats["fail_reason_distribution"]
    if distribution:
        lines += ["| 原因码 | 次数 | 含义 |", "|---|---|---|"]
        for code, count in distribution.items():
            lines.append(f"| `{code}` | {count} | {REASON_LABELS.get(code, '')} |")
    else:
        lines.append("本次运行没有失败来源（或没有 attempts.jsonl 留痕）。")

    if not stats["structured"]["real_fulltext_sources"]:
        lines += [
            "",
            (
                "> 本次运行没有真实下载（全部走离线 fixture），结构化比例不适用；"
                "真实运行请在本机或远端起好 GROBID 后重跑本脚本。"
            ),
        ]

    parse_info = stats.get("parse_failures") or {}
    if parse_info.get("count"):
        lines += [
            "",
            "## 三之二、不可解析（已明确标注）",
            "",
            (
                f"共 {parse_info['count']} 个来源拿到了文件但解析失败，按「用途未知」处理，"
                "既不计入正向，也不写成「没有引用」。"
            ),
            "",
            "| 失败类型 | 次数 |",
            "|---|---|",
        ]
        for kind, count in parse_info["by_kind"].items():
            lines.append(f"| `{kind}` | {count} |")

    lines += [
        "",
        "## 四、定位失败案例",
        "",
        f"- 五跳失败来源：{len(failures['no_fulltext'])} 条",
        f"- 有全文但未产出证据的候选：{len(failures['fulltext_but_not_located'])} 条",
        f"- 决策日志中的取全文相关条目：{len(failures['decision_log_cases'])} 条",
        "",
        f"> 口径提醒：{failures['caveat']}",
        "",
        "## 五、锚定准确率抽检",
        "",
        f"本次抽检样本 {sample_rows} 条，见 `anchor_spotcheck.csv`。",
        "人工逐条核对「短引是否真的出现在所读版本原文中、且确实指向目标论文」，",
        "填 `人工_定位是否正确`（正确/错误/存疑）与 `人工_失败类型` 后，",
        "用 `正确 / 已填总数` 得到锚定准确率。",
        "",
    ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="B 线全文与定位验收统计")
    parser.add_argument("--run", default="outputs/demo", help="运行产物目录（含 coverage.json 等）")
    parser.add_argument(
        "--trace",
        default="",
        help="全文轨迹 attempts.jsonl；默认取 <run>/../data/fulltext/attempts.jsonl 或 data/fulltext/attempts.jsonl",
    )
    parser.add_argument("--out", default="outputs/b-fulltext", help="统计产物输出目录")
    parser.add_argument("--sample", type=int, default=30, help="锚定抽检条数")
    parser.add_argument("--seed", type=int, default=20241210, help="抽样随机种子（保证可复现）")
    args = parser.parse_args(argv)

    run_dir = Path(args.run)
    if not run_dir.exists():
        print(f"运行产物目录不存在: {run_dir}", file=sys.stderr)
        return 2

    trace_path = Path(args.trace) if args.trace else Path("data/fulltext/attempts.jsonl")
    coverage = _load_json(run_dir / "coverage.json", {})
    evidence = _load_json(run_dir / "evidence.json", [])
    decisions = _load_jsonl(run_dir / "decisions.jsonl")
    trace = _load_jsonl(trace_path)
    parse_rows = _load_jsonl(trace_path.parent / "parse_failures.jsonl")

    stats = compute_hit_rate(coverage, trace)
    stats["parse_failures"] = summarise_parse_failures(parse_rows)
    stats["trace_file"] = str(trace_path)
    stats["trace_available"] = trace_path.exists()
    sample_rows = build_spotcheck(evidence if isinstance(evidence, list) else [], args.sample, args.seed)
    failures = collect_failures(trace, decisions, evidence if isinstance(evidence, list) else [])

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "fulltext_hit_rate.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "locate_failures.json").write_text(
        json.dumps(failures, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (out_dir / "anchor_spotcheck.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=SPOTCHECK_COLUMNS)
        writer.writeheader()
        writer.writerows(sample_rows)
    (out_dir / "fulltext_report.md").write_text(
        render_markdown(stats, failures, len(sample_rows)), encoding="utf-8"
    )

    print(f"全文命中率: {stats['fulltext_success']}/{stats['fulltext_attempted']} "
          f"= {stats['hit_rate']:.2%}")
    print(f"锚定率（占取得全文）: {stats['located']}/{stats['fulltext_success']} "
          f"= {stats['anchor_rate_of_fulltext']:.2%}")
    structured = stats["structured"]
    if structured["real_fulltext_sources"]:
        print(f"TEI 结构化率: {structured['tei_sources']}/{structured['real_fulltext_sources']} "
              f"= {structured['tei_rate_of_fulltext']:.2%}")
    else:
        print("TEI 结构化率: 本次运行全为离线 fixture，不适用")
    if stats["parse_failures"]["count"]:
        print(f"不可解析（已标注为用途未知）: {stats['parse_failures']['count']} 个来源")
    if not stats["trace_available"]:
        print(f"[提示] 未找到轨迹文件 {trace_path}，原因码分布与结构化比例将为空", file=sys.stderr)
    print(f"抽检样本: {len(sample_rows)} 条 → {out_dir / 'anchor_spotcheck.csv'}")
    print(f"统计产物: {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
