"""报告与看板的落盘（渲染 → 写文件）。

这一层只负责"把内存里的结果变成交付物"：报告 Markdown/HTML、交互看板。
证据表、覆盖统计、一致性校验仍在 `agent/stages/aggregate.py`，两者分开后
换模板、换看板样式都不用碰聚合与校验逻辑。
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

from ..schemas import CitationSource, RepresentativePaper, ScholarProfile
from . import review as manual_review
from .render.dashboard import render_dashboard
from .render.html import markdown_to_html
from .render.markdown import render_report, runtime_limitations


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_eval_reports(config: Any, project_root: Path) -> list[dict[str, Any]]:
    """读报告要并排展示的评测产物；缺文件就跳过，不让报告因为缺评测而失败。"""
    raw_paths = config.get("report.eval_reports")
    if not raw_paths:
        raw_paths = [config.get("report.eval_report", "outputs/eval/eval_report.json")]
    results: list[dict[str, Any]] = []
    for raw in raw_paths:
        path = Path(str(raw))
        if not path.is_absolute():
            path = project_root / path
        payload = _load_json(path)
        if not isinstance(payload, dict):
            continue
        payload["_source"] = f"{path.parent.name}/{path.name}"
        results.append(payload)
    return results


def load_ablation(config: Any, project_root: Path) -> dict[str, Any]:
    path = Path(str(config.get("report.ablation_report", "outputs/eval/ablation_report.json")))
    if not path.is_absolute():
        path = project_root / path
    payload = _load_json(path)
    return payload if isinstance(payload, dict) else {}


def load_snippet_leads(output_dir: Path) -> list[dict[str, Any]]:
    payload = _load_json(output_dir / "snippet_leads.json")
    return payload if isinstance(payload, list) else []


def load_ecosystem(output_dir: Path) -> dict[str, Any]:
    payload = _load_json(output_dir / "ecosystem.json")
    return payload if isinstance(payload, dict) else {}


def write_publications(
    *,
    profile: ScholarProfile,
    representatives: list[RepresentativePaper],
    evidence: list[Any],
    sources: list[CitationSource],
    coverage: dict[str, int],
    decisions: list[Any],
    config: Any,
    template: Path,
    output_dir: Path,
    project_root: Path,
) -> str:
    """渲染并写出 report.md / report.html / dashboard.html，返回报告 Markdown。"""
    selected_count = sum(1 for item in representatives if item.selected) or len(representatives)
    eval_results = load_eval_reports(config, project_root)
    ecosystem = load_ecosystem(output_dir)
    ablation = load_ablation(config, project_root)
    title = str(config.get("report.title", "学者引用影响力调研报告"))
    report_text = render_report(
        template,
        meta={
            "title": title,
            "scholar": f"{profile.name}（{profile.affiliation}）",
            "date": date.today().isoformat(),
            "representative_count": str(selected_count),
        },
        representatives=representatives,
        evidence=evidence,
        coverage=coverage,
        decisions=decisions,
        sources=sources,
        limitations=runtime_limitations(evidence, coverage, cache=_load_json(output_dir / "cache_usage.json")),
        eval_results=eval_results,
        ecosystem=ecosystem,
        ablation=ablation,
    )
    (output_dir / "report.md").write_text(report_text, encoding="utf-8")
    manual_review.write_sheet(
        output_dir,
        evidence,
        {
            item.paper.paper_id: item.paper.title
            for item in representatives
            if getattr(item, "paper", None) is not None
        },
    )
    (output_dir / "report.html").write_text(
        markdown_to_html(report_text, title=title), encoding="utf-8"
    )
    (output_dir / "dashboard.html").write_text(
        render_dashboard(
            profile=profile.to_dict(),
            representatives=representatives,
            evidence=evidence,
            sources=sources,
            coverage=coverage,
            ecosystem=ecosystem,
            eval_results=eval_results,
            snippet_leads=load_snippet_leads(output_dir),
            decisions=decisions,
        ),
        encoding="utf-8",
    )
    return report_text