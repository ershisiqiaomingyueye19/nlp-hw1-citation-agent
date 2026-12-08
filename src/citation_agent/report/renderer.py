"""报告渲染：模板 + 槽位，结论编号由程序填。"""

from __future__ import annotations

from pathlib import Path

from ..schemas import CitationSource, DecisionRecord, EvidenceItem, RepresentativePaper
from ..judgment.classifier import POSITIVE_CATEGORIES


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def representatives_table(representatives: list[RepresentativePaper]) -> str:
    rows = [
        "| 论文 | 年份 | 被引 | 得分 | 扰动稳定性 | 是否入选 |",
        "|---|---|---|---|---|---|",
    ]
    for item in representatives:
        paper = item.paper
        rows.append(
            f"| {_cell(paper.title)} | {paper.year} | {paper.citation_count} | "
            f"{item.score:.2f} | {item.stability:.2f} | {'是' if item.selected else '否'} |"
        )
    return "\n".join(rows)


def evidence_table(evidence: list[EvidenceItem]) -> str:
    rows = [
        "| 编号 | 来源 | 位置 | 短引 | 三维标签 | 导出类别 | 短引校验 |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in evidence:
        location = item.location
        where = f"p.{location.get('page', 0)} / ¶{location.get('paragraph', 0)}"
        labels = item.labels
        label_text = f"{labels.get('object')}/{labels.get('function')}/{labels.get('stance')}"
        rows.append(
            f"| {item.evidence_id} | {_cell(item.source_id)} | {where} | "
            f"{_cell(item.quote)} | {label_text} | {item.category} | "
            f"{'通过' if item.quote_verified else '失败'} |"
        )
    return "\n".join(rows)


def coverage_table(coverage: dict[str, int]) -> str:
    labels = {
        "candidate_total": "候选被引总量",
        "after_dedup": "来源级去重后",
        "fulltext_attempted": "尝试获取全文",
        "fulltext_success": "成功获取全文",
        "located": "定位到目标引用语境",
        "judged": "完成判定",
        "positive": "计入正向支持",
        "data_reuse": "仅数据复用",
        "background_negative": "背景/负向（过滤）",
        "unclear": "未能判定",
        "no_fulltext": "无全文（用途未知）",
        "cited_but_no_context": "有全文但无目标语境",
    }
    rows = ["| 环节 | 数量 |", "|---|---|"]
    for key, label in labels.items():
        rows.append(f"| {label} | {coverage.get(key, 0)} |")
    return "\n".join(rows)


def decisions_table(decisions: list[DecisionRecord]) -> str:
    rows = [
        "| 编号 | 触发条件 | 观察到什么 | 动作 | 结论变化 |",
        "|---|---|---|---|---|",
    ]
    for item in decisions:
        rows.append(
            f"| {item.decision_id} | {_cell(item.trigger)} | {_cell(item.observation)} | "
            f"{_cell(item.action)} | {_cell(item.before)} → {_cell(item.after)} |"
        )
    return "\n".join(rows)


def build_summary(evidence: list[EvidenceItem], sources: list[CitationSource], coverage: dict[str, int]) -> str:
    positive = [e for e in evidence if e.category in POSITIVE_CATEGORIES]
    data_reuse = [e for e in evidence if e.category == "data_reuse"]
    filtered = [e for e in evidence if e.category in {"background", "negative", "comparison"}]
    unknown = coverage.get("no_fulltext", 0)
    total_sources = len({e.source_id for e in evidence})
    if not evidence:
        return "本次运行未形成可判定的证据条目。"

    parts = [
        f"本次共核查 {total_sources} 篇独立文献。",
        f"其中 {len({e.source_id for e in positive})} 篇形成实质性正向支持（方法采用/扩展或明确正面评价）。",
    ]
    if data_reuse:
        parts.append(f"{len({e.source_id for e in data_reuse})} 篇仅复用数据集，未计入方法采用。")
    if filtered:
        parts.append(f"{len({e.source_id for e in filtered})} 篇属于背景提及、对比或负向讨论，已按规则过滤。")
    if unknown:
        parts.append(f"{unknown} 篇因未取得全文，用途未知，未纳入上述统计。")
    parts.append("结论严格限定于本次实际核查材料；未发现不等于不存在。")
    return "".join(parts)


def render_report(
    template_path: str | Path,
    *,
    meta: dict[str, str],
    representatives: list[RepresentativePaper],
    evidence: list[EvidenceItem],
    coverage: dict[str, int],
    decisions: list[DecisionRecord],
    sources: list[CitationSource],
    limitations: str = "",
) -> str:
    template = Path(template_path).read_text(encoding="utf-8")
    slots = {
        "TITLE": meta.get("title", "学者引用影响力调研报告"),
        "SCHOLAR": meta.get("scholar", ""),
        "DATE": meta.get("date", ""),
        "SUMMARY": build_summary(evidence, sources, coverage),
        "REPRESENTATIVES": representatives_table(representatives),
        "EVIDENCE_TABLE": evidence_table(evidence),
        "COVERAGE": coverage_table(coverage),
        "DECISIONS": decisions_table(decisions),
        "LIMITATIONS": limitations or "（由 C 线补充）",
    }
    for key, value in slots.items():
        template = template.replace(f"{{{{{key}}}}}", value)
    return template
