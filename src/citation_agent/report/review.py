"""人工复核表：把每条证据变成一行可核查的条目，并回收人工结论。

作业要求“人工修正须另行标明理由”，因此这里做三件事：
1. 生成 ``review_evidence.csv``（程序判定 + 待核要点，人工列留空），重跑不覆盖已填写的表；
2. 读取人工回填结果，把“维持/改判/无法判断”与理由逐条列出；
3. 渲染 ``人工复核记录.md``：人工结论与程序判定不一致的条目单独成表，标明差异与理由。
"""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

SHEET_NAME = "review_evidence.csv"
REPORT_NAME = "人工复核记录.md"
HEADER = [
    "编号",
    "代表作",
    "来源",
    "类别",
    "置信度",
    "位置",
    "短引",
    "待核要点",
    "人工结论（维持/改判/无法判断）",
    "修正理由",
]
VERDICT_COLUMN = "人工结论（维持/改判/无法判断）"
REASON_COLUMN = "修正理由"
KEEP_WORDS = {"维持", "确认", "keep", "ok", "一致"}
REJECT_WORDS = {"改判", "修正", "推翻", "降级", "change"}


def _checks(item: Any) -> list[str]:
    """把“这条证据最可能出错的地方”显式写出来，人工只盯这几列就能核。"""
    checks: list[str] = []
    if getattr(item, "is_approx", False):
        checks.append("位置为近似匹配，需核对页码/段落是否真指向该文")
    location = getattr(item, "location", {}) or {}
    quote = str(getattr(item, "quote", "") or "")
    if location.get("quote_unverified") or location.get("quote_verified") is False:
        checks.append("短引未能在所读版本原文本地化，需人工确认是否截断或改写")
    elif quote and len(quote) < 120:
        checks.append("短引偏短，判断所依上下文可能不完整")
    identity = getattr(item, "identity", {}) or {}
    if str(identity.get("relation", "")) in {"unverified", ""}:
        checks.append("引用者身份未核验（同名风险）")
    if (
        str(identity.get("name_rarity", "")) == "ambiguous"
        and str(identity.get("titles_match", "")) == "confirmed"
    ):
        checks.append("名册中该姓名挂靠多个机构（确实存在同名者），头衔确认需人工复核")
    judge_mode = getattr(item, "judge_method", "") or getattr(item, "judge_mode", "")
    if str(judge_mode or "") == "heuristic":
        checks.append("关键词降级判定，未经 LLM")
    if getattr(item, "quote_complete", True) is False:
        checks.append("短引未覆盖完整句（quote_complete=false），须核对是否截断")
    if getattr(item, "low_confidence", False):
        checks.append("多票不一致或复核不确定性（low_confidence），建议人工确认")
    if str(getattr(item, "category", "")) in {"positive_support", "method_adopt", "method_extend"}:
        checks.append("正向结论，须回查原文确认是正面评价/采用而非仅提及")
    return checks


def build_rows(evidence: list[Any], target_titles: dict[str, str] | None = None) -> list[list[str]]:
    titles = target_titles or {}
    rows: list[list[str]] = []
    for item in evidence:
        location = getattr(item, "location", {}) or {}
        page = int(location.get("page") or 0)
        paragraph = int(location.get("paragraph") or 0)
        where = f"p.{page}" if page else "—"
        if paragraph:
            where += f"/¶{paragraph}"
        identity = getattr(item, "identity", {}) or {}
        rows.append(
            [
                str(getattr(item, "evidence_id", "")),
                titles.get(str(getattr(item, "target_paper_id", "")), ""),
                str(getattr(item, "source_id", "")),
                str(getattr(item, "category", "")),
                str(getattr(item, "confidence", "") or identity.get("confidence", "")),
                where,
                " ".join(str(getattr(item, "quote", "") or "").split())[:300],
                "；".join(_checks(item)) or "无特殊风险，按需抽查",
                "",
                "",
            ]
        )
    return rows


def write_sheet(output_dir: Path, evidence: list[Any], target_titles: dict[str, str] | None = None) -> Path:
    """写复核表；已存在则改名另存，避免覆盖人工已填的内容。"""
    path = output_dir / SHEET_NAME
    if path.exists():
        path = output_dir / SHEET_NAME.replace(".csv", ".generated.csv")
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(build_rows(evidence, target_titles))
    return path


def read_sheet(output_dir: Path) -> list[dict[str, str]]:
    path = output_dir / SHEET_NAME
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _verdict(value: str) -> str:
    text = (value or "").strip().lower()
    if not text:
        return "pending"
    if any(word in text for word in REJECT_WORDS):
        return "changed"
    if any(word in text for word in KEEP_WORDS):
        return "kept"
    return "other"


def summarize(rows: list[dict[str, str]]) -> dict[str, Any]:
    buckets = {"pending": 0, "kept": 0, "changed": 0, "other": 0}
    changed: list[dict[str, str]] = []
    for row in rows:
        state = _verdict(row.get(VERDICT_COLUMN, ""))
        buckets[state] += 1
        if state in {"changed", "other"}:
            changed.append(row)
    return {"total": len(rows), **buckets, "changed_rows": changed}


def render_markdown(rows: list[dict[str, str]], *, source: str = SHEET_NAME) -> str:
    stats = summarize(rows)
    lines = ["# 人工复核记录", ""]
    if not rows:
        return "\n".join(
            lines
            + [
                f"未找到 `{source}`。先运行一次 `citation-agent run`，再回填该表的“人工结论”“修正理由”两列。",
                "",
            ]
        )
    lines += [
        f"数据来源：`{source}`（共 {stats['total']} 条证据）。",
        "",
        f"- 已回填结论：{stats['kept'] + stats['changed'] + stats['other']} 条"
        f"（维持 {stats['kept']}、改判 {stats['changed']}、其他表述 {stats['other']}）",
        f"- 尚未回填：{stats['pending']} 条",
        "",
    ]
    if stats["pending"]:
        lines += [
            "> 未回填的条目在报告中一律按程序原始判定呈现，不视为已人工确认。",
            "",
        ]
    changed = stats["changed_rows"]
    lines += ["## 一、人工修正（与程序判定不一致）", ""]
    if not changed:
        lines += ["本次没有与程序判定不一致的人工结论。", ""]
    else:
        lines += [
            "| 编号 | 代表作 | 类别 | 程序置信度 | 人工结论 | 修正理由 |",
            "|---|---|---|---|---|---|",
        ]
        for row in changed:
            reason = row.get(REASON_COLUMN, "").strip() or "（未填理由，需补齐）"
            lines.append(
                f"| {row.get('编号', '')} | {row.get('代表作', '')} | {row.get('类别', '')} | "
                f"{row.get('置信度', '')} | {row.get(VERDICT_COLUMN, '')} | {reason} |"
            )
        lines += [
            "",
            "> 上表所列条目的结论已由人工改写，报告正文中的原始判定不再代表最终口径；"
            "引述这些条目时须连同修正理由一并说明。",
            "",
        ]
    lines += ["## 二、逐条复核台账", "", "| 编号 | 类别 | 位置 | 人工结论 | 待核要点 |", "|---|---|---|---|---|"]
    for row in rows:
        lines.append(
            f"| {row.get('编号', '')} | {row.get('类别', '')} | {row.get('位置', '')} | "
            f"{row.get(VERDICT_COLUMN, '') or '未回填'} | {row.get('待核要点', '')} |"
        )
    lines.append("")
    return "\n".join(lines)
