"""Stage 4 聚合与落盘：只接证据列表，输出覆盖统计与报告。

接口：evidence + coverage → 写入文件，返回 issues 列表
修掉缺陷 5：limitations 文案删除"当前版本未实现精确页码回填"。
"""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

from ...ingestion.budget import Budget
from ...ingestion.disambiguation import three_state_table
from ...judgment.policy import PolicyEngine, PolicyState
from ...report.renderer import render_report
from ...report.validators import validate_report
from ...schemas import (
    CitationSource,
    EvidenceItem,
    RepresentativePaper,
    ScholarProfile,
)

# 支持单元类别强度：数值越大证据越强，用于"取最强证据"聚合
_CATEGORY_RANK = {
    "method_adopt": 4,
    "method_extend": 4,
    "result_positive": 4,
    "data_reuse": 3,
    "comparison": 2,
    "background": 1,
    "negative": 1,
    "unclear": 0,
}


def _rank(category: str) -> int:
    return _CATEGORY_RANK.get(category, 0)


def assign_support_units(
    evidence: list[EvidenceItem],
    *,
    record_fn: Any = None,
) -> None:
    """把同一 (来源, 代表作) 的多处引用聚合成一个支持单元，并做跨句一致性校验。

    同一支持单元内若某句判为正向而另一句判为负向，记录决策冲突；
    支持单元的最终类别取"最强证据"（正向 > 数据复用 > 背景/负向 > 待定）。
    """
    buckets: dict[tuple[str, str], list[EvidenceItem]] = {}
    for item in evidence:
        buckets.setdefault((item.source_id, item.target_paper_id), []).append(item)

    for (source_id, paper_id), items in buckets.items():
        unit_id = f"{source_id}::{paper_id}"
        for item in items:
            item.support_unit = unit_id
            item.citation_count = len(items)
        categories = {it.category for it in items}
        if len(categories) > 1 and any(_rank(c) >= 4 for c in categories) and any(
            c == "negative" for c in categories
        ):
            if record_fn:
                record_fn(
                    trigger="同一支持单元内引用判定冲突",
                    observation=f"{source_id} 对 {paper_id} 既有正向也有负向判定: {sorted(categories)}",
                    action="保留全部证据并在报告标注冲突，支持单元类别取最强正向证据",
                    before="多句独立判定",
                    after="支持单元=最强证据",
                    phase="judge",
                )
        # 支持单元类别取最强证据
        best = max(items, key=lambda it: _rank(it.category))
        for item in items:
            item.support_category = best.category


def tally_support_units(evidence: list[EvidenceItem], coverage: dict[str, int]) -> None:
    """按支持单元（来源×代表作，取最强证据）统计五桶，避免多处引用重复计数。"""
    by_unit: dict[str, EvidenceItem] = {}
    for item in evidence:
        unit = item.support_unit or item.evidence_id
        if unit not in by_unit or _rank(item.support_category or item.category) > _rank(
            by_unit[unit].support_category or by_unit[unit].category
        ):
            by_unit[unit] = item
    coverage["judged"] = len(by_unit)
    coverage["positive"] = sum(1 for it in by_unit.values() if _rank(it.support_category or it.category) >= 4)
    coverage["data_reuse"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "data_reuse"
    )
    coverage["unclear"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "unclear"
    )
    coverage["background_negative"] = len(by_unit) - coverage["positive"] - coverage["data_reuse"] - coverage["unclear"]


def stage_aggregate(
    evidence: list[EvidenceItem],
    coverage: dict[str, int],
    *,
    record_fn: Any = None,
) -> None:
    """Stage 4 聚合：同 (来源, 代表作) 多处引用合并为支持单元 + 跨句一致性校验。"""
    assign_support_units(evidence, record_fn=record_fn)
    tally_support_units(evidence, coverage)


def stage_final_stop_check(
    coverage: dict[str, int],
    budget_interrupted: bool,
    *,
    config: Any,
    policy: PolicyEngine,
    budget: Budget,
    record_fn: Any = None,
) -> None:
    """收口：no_fulltext 比例或预算耗尽时触发策略机停止。"""
    wall_limit = float(config.get("budget.max_wall_seconds", 0))
    state = PolicyState(
        processed=coverage["fulltext_attempted"],
        no_fulltext=coverage["no_fulltext"],
        budget_exhausted=budget_interrupted or (wall_limit and budget.elapsed_seconds() >= wall_limit),
    )
    stop, reason = policy.should_stop_all(state)
    if stop and record_fn:
        record_fn(
            trigger=reason,
            observation=f"processed={state.processed}, no_fulltext={state.no_fulltext}",
            action="停止继续核查",
            before="继续",
            after="收口",
            phase="stop",
        )


def write_and_validate(
    profile: ScholarProfile,
    representatives: list[RepresentativePaper],
    evidence: list[EvidenceItem],
    all_sources: list[CitationSource],
    coverage: dict[str, int],
    decisions: list[Any],
    *,
    config: Any,
    output_dir: Path,
    decision_log: Any,
    record_fn: Any = None,
    project_root: Path,
) -> list[str]:
    """Stage 5 落盘 + 一致性校验；失败剔除问题证据后重渲染。

    修掉缺陷 5：limitations 文案不再写"当前版本未实现精确页码回填"。
    """
    issues = _write_outputs(
        profile, representatives, evidence, all_sources, coverage, decisions,
        config=config, output_dir=output_dir, decision_log=decision_log, project_root=project_root,
    )
    while issues and evidence:
        bad_ids = {
            ref
            for issue in issues
            for ref in [part.strip() for part in issue.split() if part.startswith("E") and len(part) == 3]
        }
        if not bad_ids:
            break
        removed = [e for e in evidence if e.evidence_id in bad_ids]
        if not removed:
            break
        evidence = [e for e in evidence if e.evidence_id not in bad_ids]
        if record_fn:
            record_fn(
                trigger="报告一致性校验失败",
                observation="; ".join(issues),
                action=f"剔除 {len(removed)} 条无法回查的证据后重渲染",
                before="含问题证据",
                after="剔除后重渲染",
                phase="report",
            )
        assign_support_units(evidence, record_fn=record_fn)
        tally_support_units(evidence, coverage)
        issues = _write_outputs(
            profile, representatives, evidence, all_sources, coverage, decisions,
            config=config, output_dir=output_dir, decision_log=decision_log, project_root=project_root,
        )
    return issues


def _write_outputs(
    profile: ScholarProfile,
    representatives: list[RepresentativePaper],
    evidence: list[EvidenceItem],
    sources: list[CitationSource],
    coverage: dict[str, int],
    decisions: list[Any],
    *,
    config: Any,
    output_dir: Path,
    decision_log: Any,
    project_root: Path,
) -> list[str]:
    report_path = output_dir / "report.md"
    template = Path(config.get("report.template", "src/citation_agent/report/template.md"))
    if not template.is_absolute():
        template = project_root / template
    report_text = render_report(
        template,
        meta={
            "title": config.get("report.title", "学者引用影响力调研报告"),
            "scholar": f"{profile.name}（{profile.affiliation}）",
            "date": date.today().isoformat(),
        },
        representatives=representatives,
        evidence=evidence,
        coverage=coverage,
        decisions=decision_log.records,
        sources=sources,
        limitations=(
            "本脚手架在离线模式下使用合成 demo 数据；真实运行时页码由 GROBID 的 pb 坐标提供，"
            "位置可能标记为近似。未取得全文的来源统一进入 "
            "no_fulltext 桶，不参与正向统计。"
        ),
    )
    report_path.write_text(report_text, encoding="utf-8")

    evidence_json = output_dir / "evidence.json"
    evidence_json.write_text(
        json.dumps([e.to_dict() for e in evidence], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with open(output_dir / "evidence.csv", "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["evidence_id", "source_id", "category", "object", "function", "stance", "quote", "page", "quote_verified"])
        for item in evidence:
            writer.writerow([
                item.evidence_id,
                item.source_id,
                item.category,
                item.labels.get("object"),
                item.labels.get("function"),
                item.labels.get("stance"),
                item.quote,
                item.location.get("page"),
                item.quote_verified,
            ])

    (output_dir / "coverage.json").write_text(
        json.dumps(coverage, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "disambiguation.json").write_text(
        json.dumps(three_state_table(decisions), ensure_ascii=False, indent=2), encoding="utf-8"
    )

    issues = validate_report(
        report_text,
        evidence,
        {item.evidence_id: item.quote_verified for item in evidence},
    )
    (output_dir / "validation.json").write_text(
        json.dumps({"ok": not issues, "issues": issues}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return issues
