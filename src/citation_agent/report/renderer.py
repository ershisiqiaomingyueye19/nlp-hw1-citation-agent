"""报告渲染：逐代表作一节 + 五要素证据块 + 运行时局限 + HTML 打印版。

Markdown 是中间产物；HTML 为交付形态（带打印 CSS，浏览器可直接导出 PDF）。
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from ..judgment.classifier import POSITIVE_CATEGORIES
from ..schemas import CitationSource, DecisionRecord, EvidenceItem, RepresentativePaper

_RELATION_LABEL = {
    "individual_positive": "个人层面（第一/末位作者）",
    "team_work": "团队层面（中间作者）",
    "coauthor_only": "共同署名（仅记参与）",
    "unverified": "未核验",
}
_RELATION_RANK = {"individual_positive": 3, "team_work": 2, "coauthor_only": 1, "unverified": 0}

_GROUP_TITLES = (
    ("method_adopt", "方法采用"),
    ("method_extend", "方法扩展"),
    ("result_positive", "正面评价"),
    ("data_reuse", "仅数据复用"),
    ("comparison", "对比（过滤）"),
    ("background", "背景（过滤）"),
    ("negative", "负向（过滤）"),
    ("unclear", "未能判定"),
)


def _cell(value: object) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def _location_text(item: EvidenceItem) -> str:
    location = item.location
    section = location.get("section_title") or "（章节未知）"
    approx = "，近似" if location.get("is_approx") else ""
    return (
        f"p.{location.get('page', 0)} / ¶{location.get('paragraph', 0)} / "
        f"{section}（字符 {location.get('char_start', 0)}–{location.get('char_end', 0)}）{approx}"
    )


def _identity_text(item: EvidenceItem) -> str:
    identity = item.identity or {}
    relation = str(identity.get("relation", "unverified"))
    parts = [f"{relation}（{_RELATION_LABEL.get(relation, '未知')}）"]
    if identity.get("anchor"):
        parts.append(f"锚点={identity.get('anchor')}/{identity.get('confidence', 'none')}")
    titles = identity.get("titles") or []
    parts.append("头衔=" + ("、".join(str(t) for t in titles) if titles else "无"))
    parts.append("来源=" + (item.verification_source or "无"))
    if relation == "unverified" and identity.get("evidence_quote"):
        parts.append(str(identity["evidence_quote"]))
    return "；".join(parts)


def _evidence_block(
    item: EvidenceItem,
    sources_by_id: dict[str, CitationSource],
    conflict_ids: list[str] | None = None,
) -> str:
    source = sources_by_id.get(item.source_id)
    alt = "、".join(source.alt_versions) if source and source.alt_versions else "无"
    link = item.link or (source.url if source else "")
    lines = [
        f"**[{item.evidence_id}]** `{item.category}`（判定来源：{item.judge_method or '未知'}；"
        f"复核：{item.review_status}）",
        f"- 短引：{item.quote}",
        f"- 位置：{_location_text(item)}",
        f"- 身份核验：{_identity_text(item)}",
        f"- 来源链接：{link or '未提供'}",
        f"- 所读版本：{item.read_version or '未知'}（其他版本：{alt}）",
    ]
    if conflict_ids:
        lines.append(f"- 本单元另有相反判定：{'、'.join(f'[{eid}]' for eid in conflict_ids)}")
    return "\n".join(lines)


def _category_rank(category: str) -> int:
    return {
        "method_adopt": 4,
        "method_extend": 4,
        "result_positive": 4,
        "data_reuse": 3,
        "comparison": 2,
        "background": 1,
        "negative": 1,
        "unclear": 0,
    }.get(category, 0)


def _rep_stats(items: list[EvidenceItem]) -> dict[str, int]:
    units: dict[str, list[EvidenceItem]] = {}
    for item in items:
        units.setdefault(item.support_unit or item.evidence_id, []).append(item)
    categories: list[str] = []
    for unit_items in units.values():
        best = max(unit_items, key=lambda it: _category_rank(it.support_category or it.category))
        category = best.support_category or best.category
        # 与全局口径一致：关键词降级的正向单列
        if _category_rank(category) >= 4 and best.judge_method == "heuristic":
            category = "heuristic_positive"
        categories.append(category)
    return {
        "units": len(units),
        "positive": sum(1 for c in categories if c in POSITIVE_CATEGORIES),
        "heuristic_positive": sum(1 for c in categories if c == "heuristic_positive"),
        "data_reuse": sum(1 for c in categories if c == "data_reuse"),
        "filtered": sum(1 for c in categories if c in {"comparison", "background", "negative"}),
        "unclear": sum(1 for c in categories if c == "unclear"),
    }


def _high_impact_citers(items: list[EvidenceItem]) -> str:
    """高影响力引用者分两组：已核验（high/medium）重点列，未核验仅列姓名。"""
    seen: dict[str, dict[str, Any]] = {}
    for item in items:
        identity = item.identity or {}
        name = str(identity.get("name", "")) or item.source_id
        current = seen.get(name)
        if current is None or _RELATION_RANK.get(identity.get("relation", "unverified"), 0) > _RELATION_RANK.get(
            current.get("relation", "unverified"), 0
        ):
            seen[name] = {
                "relation": identity.get("relation", "unverified"),
                "anchor": identity.get("anchor", "none"),
                "confidence": identity.get("confidence", "none"),
                "titles": identity.get("titles") or [],
                "source": item.source_id,
            }
    if not seen:
        return "（无可用身份信息）"

    verified = {n: i for n, i in seen.items() if i["confidence"] in {"high", "medium"}}
    unverified = {n: i for n, i in seen.items() if i["confidence"] not in {"high", "medium"}}

    lines: list[str] = []
    if verified:
        lines.append("已核验（high/medium 锚点）：")
        for name, info in sorted(verified.items(), key=lambda kv: (-_RELATION_RANK.get(kv[1]["relation"], 0), kv[0])):
            titles = "、".join(str(t) for t in info["titles"]) if info["titles"] else "无"
            lines.append(
                f"  - {name}（{info['relation']}，锚点={info['anchor']}/{info['confidence']}，"
                f"头衔={titles}，来源 {info['source']}）"
            )
    else:
        lines.append("已核验（high/medium 锚点）：无")
    if unverified:
        names = "、".join(sorted(unverified.keys()))
        lines.append(f"未核验（仅列姓名，不占正文结论）：{names}")
    return "\n".join(lines)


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


def representative_sections(
    representatives: list[RepresentativePaper],
    evidence: list[EvidenceItem],
    sources: list[CitationSource],
) -> str:
    sources_by_id = {s.source_id: s for s in sources}
    selected = [r for r in representatives if r.selected] or representatives
    blocks: list[str] = []
    for index, representative in enumerate(selected, start=1):
        paper = representative.paper
        items = [e for e in evidence if e.target_paper_id == paper.paper_id]
        stats = _rep_stats(items)
        conflict_refs = _conflict_refs(items)
        components = "、".join(f"{k}={v:.2f}" for k, v in representative.components.items())
        blocks.append(
            "\n".join(
                [
                    f"### 3.{index} 《{paper.title}》（{paper.year}；被引 {paper.citation_count}）",
                    "",
                    f"- 筛选依据：score={representative.score:.2f}，稳定性={representative.stability:.2f}，"
                    f"分项={components or '无'}",
                    "",
                    "**高影响力引用者**",
                    "",
                    _high_impact_citers(items),
                    "",
                ]
            )
        )
        for category, title in _GROUP_TITLES:
            group = [e for e in items if e.category == category]
            if not group:
                continue
            blocks.append(f"#### {title}\n")
            for item in group:
                blocks.append(_evidence_block(item, sources_by_id, conflict_refs.get(item.evidence_id)))
                blocks.append("")
        if not items:
            blocks.append("_本篇未形成可判定证据。_\n")
        blocks.append(
            "\n".join(
                [
                    "#### 本篇覆盖统计",
                    "",
                    "| 指标 | 数量 |",
                    "|---|---|",
                    f"| 支持单元 | {stats['units']} |",
                    f"| 正向支持（LLM） | {stats['positive']} |",
                    f"| 关键词降级正向（不计入） | {stats['heuristic_positive']} |",
                    f"| 仅数据复用 | {stats['data_reuse']} |",
                    f"| 背景/对比/负向（过滤） | {stats['filtered']} |",
                    f"| 未能判定 | {stats['unclear']} |",
                    "",
                ]
            )
        )
    return "\n".join(blocks)


def evidence_table(evidence: list[EvidenceItem]) -> str:
    rows = [
        "| 编号 | 来源 | 类别 | 位置 | 身份 | 所读版本 | 链接 | 短引校验 | 短引 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for item in evidence:
        location = item.location
        where = f"p.{location.get('page', 0)}/¶{location.get('paragraph', 0)}"
        identity = item.identity or {}
        rows.append(
            f"| {item.evidence_id} | {_cell(item.source_id)} | {item.category} | {where} | "
            f"{identity.get('relation', 'unverified')} | {_cell(item.read_version)} | "
            f"{_cell(item.link)} | {'通过' if item.quote_verified else '失败'} | {_cell(item.quote)} |"
        )
    return "\n".join(rows)


def _conflict_refs(items: list[EvidenceItem]) -> dict[str, list[str]]:
    """同一支持单元内正负冲突：给每条证据标注相反判定的编号。"""
    units: dict[str, list[EvidenceItem]] = {}
    for item in items:
        units.setdefault(item.support_unit or item.evidence_id, []).append(item)
    refs: dict[str, list[str]] = {}
    for group in units.values():
        positives = [it.evidence_id for it in group if _category_rank(it.category) >= 4]
        negatives = [it.evidence_id for it in group if it.category == "negative"]
        if not positives or not negatives:
            continue
        for item in group:
            opposite = negatives if item.evidence_id in positives else positives
            if opposite:
                refs[item.evidence_id] = opposite
    return refs


def applicability(meta: dict[str, str], coverage: dict[str, int]) -> str:
    return "\n".join(
        [
            "- 引用方向：仅统计后续论文对代表作的引用（outgoing citations），不含参考文献方向的反向引用。",
            "- 材料范围：仅限可获取全文的文献；无全文来源记 no_fulltext，不推断用途，也不计入正向。",
            "- 引用体例：仅处理数字引用制（如 [12]）的正文语境；作者-年份制不在本次范围。",
            f"- 检索截止：{meta.get('date', '')}；只覆盖 {meta.get('representative_count', '0')} 篇代表作、"
            f"{coverage.get('unique_sources', 0)} 条独立来源。",
            f"- 覆盖规模：支持单元 {coverage.get('judged', 0)} 个；版本归一后来源（按代表作累计）"
            f"{coverage.get('after_dedup', 0)}。",
        ]
    )


def misjudgment_analysis(
    evidence: list[EvidenceItem],
    eval_result: dict[str, Any] | None = None,
) -> str:
    """运行内异常信号 + 评测错分对（仅数量，不挂运行证据编号）。

    评测的 gold 集没有 E 编号，不能把 gold 错分对硬挂到本次运行的证据上；
    本节只报可观察项：错分对数量、heuristic 条数、复核状态、扩窗次数。
    """
    lines: list[str] = []

    # 评测错分对（仅数量 + 占比，不挂运行证据编号）
    errors = (eval_result or {}).get("errors") or []
    if errors:
        total = len(errors)
        pairs: dict[tuple[str, str], int] = {}
        for error in errors:
            key = (str(error.get("gold_category", "")), str(error.get("pred_category", "")))
            pairs[key] = pairs.get(key, 0) + 1
        top = sorted(pairs.items(), key=lambda kv: -kv[1])[:5]
        lines.append("**评测错分对（gold 集，非本次运行证据）**")
        for index, ((gold, pred), count) in enumerate(top, start=1):
            pct = count / total * 100
            lines.append(f"{index}. gold={gold} → pred={pred}（{count} 例，占 {pct:.0f}%）")
        lines.append("")

    # 运行内可观察信号
    heuristic = [it for it in evidence if it.judge_method == "heuristic"]
    unclear = [it for it in evidence if it.category == "unclear"]
    skipped = [it for it in evidence if it.review_status == "skipped"]
    rejected = [it for it in evidence if it.review_status == "rejected"]

    lines.append("**运行内异常信号**")
    lines.append(
        f"1. 关键词降级：{len(heuristic)} 条为 heuristic 判定"
        f"（占 {len(heuristic) / max(len(evidence), 1) * 100:.0f}%），不计入正向支持单元。"
    )
    lines.append(
        f"2. 未能判定：{len(unclear)} 条判为 unclear（已尝试扩窗，仍证据不足）。"
    )
    lines.append(
        f"3. 复核未执行：{len(skipped)} 条标记 skipped；"
        f"复核否决：{len(rejected)} 条标记 rejected 并降级 unclear。"
    )
    lines.append(
        "4. 身份未核验：头衔留空，不放大为个人评价；仅姓名/弱信号锚点一律视为 unverified。"
    )
    lines.append(
        "以上为可观察的运行信号，非归因结论；真实误判归因需人工逐条读取错例后撰写。"
    )
    return "\n".join(lines)


def evaluation_section(eval_result: dict[str, Any] | None) -> str:
    if not eval_result:
        return (
            "本次未运行评测。可执行：\n\n```bash\n"
            "citation-agent evaluate --gold examples/eval/gold_labels.jsonl --out outputs/eval\n"
            "```\n\n评测产物会写入 `outputs/eval/eval_report.json`。"
        )
    ci = eval_result.get("macro_f1_ci95", [0, 0])
    per_class = [
        row for row in eval_result.get("per_class", [])
        if row.get("support", 0) or row.get("predicted", 0)
    ]
    rows = [
        "| 类别 | P | R | F1 | support | pred |",
        "|---|---|---|---|---|---|",
    ]
    for row in per_class:
        rows.append(
            f"| {row['label']} | {row['precision']:.3f} | {row['recall']:.3f} | "
            f"{row['f1']:.3f} | {row['support']} | {row['predicted']} |"
        )
    mode = eval_result.get("mode", "unknown")
    lines = [
        f"- 标注集规模：{eval_result.get('n', 0)} 条（{mode} 模式）",
        f"- 类别 macro-F1：{eval_result.get('macro_f1', 0):.4f}，95% bootstrap CI "
        f"[{ci[0]:.4f}, {ci[1]:.4f}]",
        f"- 短引回查忠实度：{eval_result.get('quote_fidelity', 0):.4f}",
    ]
    if mode == "heuristic":
        lines.append(
            "- **注意**：以上为关键词基线在模板自造 seed 集上的成绩，"
            "gold 的 context 与 sentence 相同，短引忠实度恒为 1.0 无信息量；"
            "该数字不代表系统真实判定质量，正式报告需替换为人工独立标注集并重跑。"
        )
    lines.extend(["", *rows])
    return "\n".join(lines)


def coverage_table(coverage: dict[str, int]) -> str:
    labels = {
        "candidate_total": "候选被引总量",
        "after_dedup": "版本归一后来源数（按代表作累计）",
        "unique_sources": "独立来源数（全局去重）",
        "fulltext_attempted": "尝试获取全文",
        "fulltext_success": "成功获取全文",
        "located": "定位到目标引用语境",
        "judged": "支持单元数（来源×代表作）",
        "positive": "正向支持单元（LLM 判定）",
        "heuristic_positive": "关键词降级判出的正向（不计入正向）",
        "heuristic_judged": "关键词降级的支持单元",
        "data_reuse": "仅数据复用单元",
        "background_negative": "背景/对比/负向（过滤）",
        "unclear": "未能判定单元",
        "conflict_units": "含正负冲突的支持单元",
        "no_fulltext": "无全文（用途未知）",
        "cited_but_no_context": "有全文但无目标语境",
        "unverified_identity": "身份未核验证据条数",
        "approx_location": "位置近似证据条数",
        "quote_failed": "短引未通过证据条数",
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


def build_summary(evidence: list[EvidenceItem], coverage: dict[str, int]) -> str:
    """摘要数字全部来自支持单元统计，与覆盖表、正文保持同一口径。"""
    if not evidence and not coverage.get("no_fulltext"):
        return "本次运行未形成可判定的证据条目。"
    parts = [
        f"本次共形成 {coverage.get('judged', 0)} 个支持单元（来源×代表作）。",
        f"其中正向支持 {coverage.get('positive', 0)} 个、仅数据复用 {coverage.get('data_reuse', 0)} 个、"
        f"背景/对比/负向 {coverage.get('background_negative', 0)} 个、未能判定 {coverage.get('unclear', 0)} 个。",
    ]
    if coverage.get("conflict_units"):
        parts.append(f"另有 {coverage['conflict_units']} 个支持单元存在正负冲突，已单列标注。")
    if coverage.get("heuristic_positive"):
        parts.append(
            f"另有 {coverage['heuristic_positive']} 个单元由关键词降级判为正向，单列且不计入正向支持。"
        )
    if coverage.get("no_fulltext"):
        parts.append(f"{coverage['no_fulltext']} 篇未取得全文，用途未知，未纳入上述统计。")
    parts.append(f"独立来源 {coverage.get('unique_sources', 0)} 条。")
    parts.append("结论严格限定于本次实际核查材料；未发现不等于不存在。")
    return "".join(parts)


def runtime_limitations(evidence: list[EvidenceItem], coverage: dict[str, int]) -> str:
    lines = ["- 无全文来源：{} 篇，统一进入 no_fulltext，不参与正向统计。".format(coverage.get("no_fulltext", 0))]
    lines.append("- 未能判定（unclear）：{} 个支持单元。".format(coverage.get("unclear", 0)))
    unverified = sum(
        1 for item in evidence if (item.identity or {}).get("relation") == "unverified"
    )
    lines.append("- 身份未核验证据：{} 条，头衔一律留空。".format(unverified))
    approx = sum(1 for item in evidence if item.location.get("is_approx"))
    lines.append("- 位置近似证据：{} 条（无精确 pb 坐标时按段落回退）。".format(approx))
    failed = sum(1 for item in evidence if not item.quote_verified)
    lines.append("- 短引未通过原文回查：{} 条（已剔除或降级）。".format(failed))
    lines.append("- 页码来自 GROBID `<pb n>` 累计；无坐标时标记近似，不伪造。")
    return "\n".join(lines)


def _coverage_marker(coverage: dict[str, int]) -> str:
    pairs = "; ".join(f"{key}={value}" for key, value in sorted(coverage.items()))
    return f"<!-- coverage: {pairs} -->"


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
    eval_result: dict[str, Any] | None = None,
) -> str:
    template = Path(template_path).read_text(encoding="utf-8")
    slots = {
        "TITLE": meta.get("title", "学者引用影响力调研报告"),
        "SCHOLAR": meta.get("scholar", ""),
        "DATE": meta.get("date", ""),
        "SUMMARY": build_summary(evidence, coverage),
        "REPRESENTATIVES": representatives_table(representatives),
        "APPLICABILITY": applicability(meta, coverage),
        "REPRESENTATIVE_SECTIONS": representative_sections(representatives, evidence, sources),
        "MISJUDGMENT": misjudgment_analysis(evidence, eval_result),
        "EVALUATION": evaluation_section(eval_result),
        "EVIDENCE_TABLE": evidence_table(evidence),
        "COVERAGE": coverage_table(coverage),
        "DECISIONS": decisions_table(decisions),
        "LIMITATIONS": limitations or runtime_limitations(evidence, coverage),
    }
    for key, value in slots.items():
        template = template.replace(f"{{{{{key}}}}}", value)
    return _coverage_marker(coverage) + "\n" + template


# ---------- HTML ----------

_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0 auto; max-width: 980px; padding: 40px 28px 80px;
  font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.75; color: #1f2328; background: #fff; font-size: 15px;
}
h1 { font-size: 26px; border-bottom: 2px solid #d0d7de; padding-bottom: 10px; }
h2 { font-size: 21px; margin-top: 34px; border-left: 4px solid #0969da; padding-left: 10px; }
h3 { font-size: 17px; margin-top: 26px; color: #0b4f9e; }
h4 { font-size: 15px; margin: 18px 0 6px; color: #444; }
ul { padding-left: 22px; }
li { margin: 2px 0; }
code { background: #f3f4f6; padding: 1px 5px; border-radius: 4px; font-size: 13px; }
table { border-collapse: collapse; width: 100%; margin: 10px 0 18px; font-size: 13px; }
th, td { border: 1px solid #d0d7de; padding: 6px 8px; vertical-align: top; }
th { background: #f6f8fa; text-align: left; }
blockquote { margin: 10px 0; padding: 8px 14px; border-left: 4px solid #d0d7de; color: #57606a; background: #f6f8fa; }
pre { background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto; }
.weak { color: #8c959f; }
@media print {
  body { max-width: none; padding: 0; font-size: 11pt; }
  h2, h3 { page-break-after: avoid; }
  h2 { page-break-before: always; }
  h2:first-of-type { page-break-before: auto; }
  table, .evidence { page-break-inside: avoid; }
  a { color: inherit; text-decoration: none; }
}
"""

_INLINE = (
    (re.compile(r"\*\*(.+?)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)"), r'<a href="\2">\1</a>'),
)


def _inline(text: str) -> str:
    escaped = html.escape(text)
    for pattern, repl in _INLINE:
        escaped = pattern.sub(repl, escaped)
    return escaped


def markdown_to_html(markdown_text: str, *, title: str = "") -> str:
    """把报告 Markdown 转换成自包含 HTML（覆盖本项目用到的语法子集）。"""
    lines = markdown_text.splitlines()
    out: list[str] = []
    in_code = False
    in_ul = False
    table_rows: list[list[str]] = []

    def flush_table() -> None:
        nonlocal table_rows
        if not table_rows:
            return
        out.append("<table>")
        for index, row in enumerate(table_rows):
            tag = "th" if index == 0 else "td"
            cells = "".join(f"<{tag}>{_inline(cell.strip())}</{tag}>" for cell in row)
            out.append(f"<tr>{cells}</tr>")
        out.append("</table>")
        table_rows = []

    def close_list() -> None:
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()

        if in_code:
            if stripped.startswith("```"):
                out.append("</code></pre>")
                in_code = False
            else:
                out.append(html.escape(raw))
            continue

        if stripped.startswith("<!--"):
            continue

        if stripped.startswith("```"):
            close_list()
            flush_table()
            out.append("<pre><code>")
            in_code = True
            continue

        if not stripped:
            close_list()
            flush_table()
            continue

        if stripped.startswith("|"):
            close_list()
            if re.match(r"^\|[\s:|-]+\|$", stripped):
                continue
            cells = [cell.replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", stripped.strip("|"))]
            table_rows.append(cells)
            continue

        flush_table()

        if stripped.startswith("#"):
            close_list()
            level = len(stripped) - len(stripped.lstrip("#"))
            out.append(f"<h{level}>{_inline(stripped[level:].strip())}</h{level}>")
        elif stripped.startswith(("- ", "* ")):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline(stripped[2:])}</li>")
        elif stripped.startswith(">"):
            close_list()
            out.append(f"<blockquote>{_inline(stripped.lstrip('> '))}</blockquote>")
        else:
            close_list()
            out.append(f"<p>{_inline(stripped)}</p>")

    close_list()
    flush_table()
    if in_code:
        out.append("</code></pre>")

    body = "\n".join(out)
    page_title = html.escape(title or "学者引用影响力调研报告")
    return (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>{page_title}</title>\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )
