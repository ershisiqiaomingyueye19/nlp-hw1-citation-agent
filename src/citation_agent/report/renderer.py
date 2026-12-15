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
from ..utils.text import is_bibliography_evidence

_RELATION_LABEL = {
    "individual_positive": "个人层面（第一/末位作者）",
    "team_work": "团队层面（中间作者）",
    "team_member": "知名学者仅为中间作者（仅记参与）",
    "coauthor_only": "共同署名（仅记参与）",
    "unverified": "未核验",
}
_RELATION_RANK = {
    "individual_positive": 3,
    "team_work": 2,
    "team_member": 1,
    "coauthor_only": 1,
    "unverified": 0,
}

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


_BIBLIO_SECTIONS = {"references", "bibliography", "works cited", "references & notes"}


def _is_bibliography(item: EvidenceItem) -> bool:
    """section_title 落在参考文献区时标记，单列区别于正文引用语境。"""
    return is_bibliography_evidence(item.location.get("section_title"), item.quote)


def _in_text(evidence: list[EvidenceItem]) -> list[EvidenceItem]:
    """正文引用语境：参考文献条目不计入摘要、逐篇、证据总表与类别统计。"""
    return [item for item in evidence if not _is_bibliography(item)]


def _bibliography(evidence: list[EvidenceItem]) -> list[EvidenceItem]:
    return [item for item in evidence if _is_bibliography(item)]


def _location_text(item: EvidenceItem) -> str:
    location = item.location
    section = location.get("section_title") or "（章节未知）"
    approx = "，近似" if location.get("is_approx") else ""
    biblio = "，参考文献条目" if _is_bibliography(item) else ""
    paragraph = int(location.get("paragraph") or 0)
    # ¶ 只在真正拿到段落序号时才写：纯文本兜底解析没有段落信息，写 0 会被误读成"第 0 段"
    para = f" / ¶{paragraph}" if paragraph > 0 else ""
    return (
        f"p.{location.get('page', 0)}{para} / "
        f"{section}（字符 {location.get('char_start', 0)}–{location.get('char_end', 0)}）{approx}{biblio}"
    )


def _link_with_page(item: EvidenceItem) -> str:
    """来源链接带页码锚点：PDF 链接追加 #page=N，报告里可一键跳转。"""
    link = item.link or ""
    page = int(item.location.get("page") or 0)
    if not link or page <= 0 or "#" in link:
        return link
    return f"{link}#page={page}"


def _identity_text(item: EvidenceItem) -> str:
    """身份核验依据：先给"是谁、第几作者、凭什么"，头衔没有就明说没有。

    之前只写 relation 标签，46 条里 45 条都是"个人层面（第一/末位作者）"，
    读起来像每条都有著名学者背书；实际只有命中头衔的 1 条才算。
    """
    identity = item.identity or {}
    relation = str(identity.get("relation", "unverified"))
    titles = [str(t) for t in (identity.get("titles") or [])]
    name = str(identity.get("name") or "")
    position = int(identity.get("position") or 0)
    evidence = str(identity.get("evidence_quote") or "")

    if titles:
        head = f"头衔={'、'.join(titles)}（{_RELATION_LABEL.get(relation, relation)}，计入高影响力）"
    elif relation == "coauthor_only":
        head = "目标学者本人参与该文（仅记参与，不计入个人评价）"
    else:
        head = f"未命中头衔（{_RELATION_LABEL.get(relation, relation)}，不计入高影响力）"

    parts = [head]
    who = name or "（无作者名）"
    anchor = identity.get("anchor")
    if position:
        parts.append(f"引用文献 {who} 是第 {position} 作者")
    elif who != "（无作者名）":
        parts.append(f"引用文献作者 {who}")
    if anchor:
        parts.append(f"作者名单锚点={anchor}/{identity.get('confidence', 'none')}")
    if identity.get("titles_match"):
        parts.append(f"头衔核对={identity.get('titles_match')}")
    # evidence_quote 是判定链的原始理由，里面已经重复了锚点与作者位次，
    # 只保留它独有的信息（人工同名判定、未命中哪份名单），否则一行里同一件事写两遍。
    for segment in (s.strip() for s in evidence.split("；")):
        if not segment:
            continue
        if segment.startswith("锚点=") or "作者名单取自书目元数据" in segment:
            continue
        if re.search(r"是引用文献第 ?\d+ ?作者$", segment):
            continue
        parts.append(segment)
    parts.append("来源=" + (item.verification_source or "无"))
    return "；".join(parts)


def _context_text(item: EvidenceItem) -> str:
    """语境高亮：把短引在 ±1 句上下文里用 ==…== 标出（HTML 渲染成 <mark>）。"""
    context = str(item.context or "").strip()
    quote = str(item.quote or "").strip()
    if not context:
        return ""
    if quote and quote in context:
        marked = context.replace(quote, f"=={quote}==", 1)
    else:
        marked = f"=={quote}==" if quote else context
    return marked if len(marked) <= 700 else marked[:700] + "…"


def _evidence_block(
    item: EvidenceItem,
    sources_by_id: dict[str, CitationSource],
    conflict_ids: list[str] | None = None,
) -> str:
    source = sources_by_id.get(item.source_id)
    alt = "、".join(source.alt_versions) if source and source.alt_versions else "无"
    link = _link_with_page(item) or (source.url if source else "")
    lines = [
        f"**[{item.evidence_id}]** `{item.category}`（判定来源：{item.judge_method or '未知'}；"
        f"复核：{item.review_status}）",
        f"- 短引：{item.quote}",
        f"- 位置：{_location_text(item)}",
        f"- 身份核验：{_identity_text(item)}",
        f"- 来源链接：{link or '未提供'}",
        f"- 所读版本：{item.read_version or '未知'}（其他版本：{alt}）",
    ]
    context = _context_text(item)
    if context:
        lines.append(f"- 语境（±1 句，高亮为短引）：{context}")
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
    """高影响力引用者按作业口径分组。

    只有"个人明确评价"(individual_positive) 与"团队工作"(team_work) 进高影响力；
    "仅共同署名"(coauthor_only) 单列且不计入；未核验只列姓名，不占正文结论。
    """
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
                "titles_match": identity.get("titles_match", ""),
                "position": int(identity.get("position") or 0),
                "source": item.source_id,
            }
    if not seen:
        return "（无可用身份信息）"

    labels = [
        ("individual_positive", "个人明确评价（计入高影响力）"),
        ("team_work", "团队工作（计入高影响力）"),
    ]
    # 只是"确认了这篇论文的作者是谁"不等于"这是知名学者"：没有头衔命中、
    # 也没有 ORCID/共同作者这类强锚点时，不计入高影响力，单列备查。
    strong = ("orcid", "coauthor_overlap", "affiliation+coauthor")

    def notable(info: dict[str, Any]) -> bool:
        """头衔必须能与引用文献首页的机构对上，或者有 ORCID/共同作者这类强锚点。"""
        if info.get("titles") and info.get("titles_match") in {"confirmed", "confirmed_manual"}:
            return True
        return str(info.get("anchor", "")).startswith(strong)

    lines: list[str] = []
    for relation, heading in labels:
        group = {n: i for n, i in seen.items() if i["relation"] == relation and notable(i)}
        lines.append(f"**{heading}**")
        if not group:
            lines.append("- 无")
            continue
        for name, info in sorted(group.items()):
            titles = "、".join(str(t) for t in info["titles"]) if info["titles"] else "无"
            lines.append(
                f"- {name}（锚点={info['anchor']}/{info['confidence']}，"
                f"头衔={titles}，机构已与引用文献首页核对，来源 {info['source']}）"
            )

    # 名单上有同名的人，但引用文献首页找不到其机构：可能是同名陌生人，也可能是换过单位。
    # 这类一律不进结论正文，只列出来等人工核。
    suspect = {
        n: i
        for n, i in seen.items()
        if i.get("titles")
        and not notable(i)
        and i.get("titles_match") != "different_person"
    }
    if suspect:
        detail = "、".join(
            f"{name}（{'/'.join(str(t) for t in info['titles'])}，"
            f"{'首页未见该机构' if info.get('titles_match') != 'name_only' else '名单无机构字段'}）"
            for name, info in sorted(suspect.items())
        )
        lines.append(f"头衔同名但机构未确认（不计入高影响力）：{detail}")

    unlisted = {
        n: i
        for n, i in seen.items()
        if i["relation"] in {"individual_positive", "team_work"}
        and not notable(i)
        and i.get("titles_match") != "different_person"
    }
    if unlisted:
        names = "、".join(sorted(unlisted))
        lines.append(f"身份已核验但未命中头衔名单（不计入高影响力）：{names}")

    # 人工核过是重名：这类作者会命中头衔名单，但结论必须是"不采信"，不能写成漏检。
    rejected = {n: i for n, i in seen.items() if i.get("titles_match") == "different_person"}
    if rejected:
        names = "、".join(sorted(rejected))
        lines.append(f"同名不同人（已人工核验排除，不计入高影响力）：{names}")

    coauthor = {n: i for n, i in seen.items() if i["relation"] == "coauthor_only"}
    if coauthor:
        names = "、".join(sorted(coauthor.keys()))
        lines.append(f"仅共同署名（不计入高影响力）：{names}")

    members = {n: i for n, i in seen.items() if i["relation"] == "team_member"}
    if members:
        detail = "、".join(
            f"{name}（{'/'.join(str(t) for t in info['titles'])}，第 {info['position']} 作者"
            f"{'；机构已核对' if info.get('titles_match') in {'confirmed', 'confirmed_manual'} else '；同名待核'}"
            if info.get("position")
            else f"{name}（{'/'.join(str(t) for t in info['titles'])}）"
            for name, info in sorted(members.items())
        )
        lines.append(f"知名学者仅为中间作者（仅记参与，不计入高影响力）：{detail}")

    unverified = {n: i for n, i in seen.items() if i["relation"] == "unverified"}
    if unverified:
        names = "、".join(sorted(unverified.keys()))
        # 语料没有作者名时只能列来源编号，措辞要如实
        only_ids = all(re.fullmatch(r"[A-Za-z]+-\d+", name) for name in unverified)
        label = "未核验（未取得作者名，仅列来源编号）" if only_ids else "未核验（仅列姓名，不占正文结论）"
        lines.append(f"{label}：{names}")
    return "\n".join(lines)


def representatives_table(representatives: list[RepresentativePaper]) -> str:
    rows = [
        "| 论文 | 年份 | 被引 | 得分 | 扰动稳定性 | 是否入选 |",
        "|---|---|---|---|---|---|",
    ]
    manual_mode = any(item.paper.source == "manual" for item in representatives)
    for item in representatives:
        paper = item.paper
        citations = "—" if manual_mode else str(paper.citation_count)
        score = "—" if manual_mode else f"{item.score:.2f}"
        rows.append(
            f"| {_cell(paper.title)} | {paper.year} | {citations} | "
            f"{score} | {item.stability:.2f} | {'是' if item.selected else '否'} |"
        )
    if manual_mode:
        rows.append("")
        rows.append(
            "> 人工语料模式：代表作来自人工核验清单，未重新拉取被引数与打分；"
            "筛选规则表述见第三节说明。"
        )
    return "\n".join(rows)


def representative_sections(
    representatives: list[RepresentativePaper],
    evidence: list[EvidenceItem],
    sources: list[CitationSource],
) -> str:
    sources_by_id = {s.source_id: s for s in sources}
    in_text = _in_text(evidence)
    selected = [r for r in representatives if r.selected] or representatives
    blocks: list[str] = []
    for index, representative in enumerate(selected, start=1):
        paper = representative.paper
        items = [e for e in in_text if e.target_paper_id == paper.paper_id]
        stats = _rep_stats(items)
        conflict_refs = _conflict_refs(items)
        components = "、".join(f"{k}={v:.2f}" for k, v in representative.components.items())
        if paper.source == "manual":
            heading = f"### 4.{index} 《{paper.title}》（{paper.year}；人工语料）"
            basis = "- 筛选依据：代表作来自人工核验清单，本轮不重新拉取被引数与打分。"
        else:
            heading = f"### 4.{index} 《{paper.title}》（{paper.year}；被引 {paper.citation_count}）"
            basis = (
                f"- 筛选依据：score={representative.score:.2f}，"
                f"稳定性={representative.stability:.2f}，分项={components or '无'}"
            )
        blocks.append(
            "\n".join(
                [
                    heading,
                    "",
                    basis,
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
    items = _in_text(evidence)
    rows = [
        "| 编号 | 来源 | 类别 | 位置 | 身份 | 所读版本 | 链接 | 短引校验 | 短引 |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for item in items:
        location = item.location
        paragraph = int(location.get("paragraph") or 0)
        where = f"p.{location.get('page', 0)}"
        if paragraph > 0:
            where += f"/¶{paragraph}"
        identity = item.identity or {}
        relation = str(identity.get("relation", "unverified"))
        titles = "、".join(str(t) for t in (identity.get("titles") or []))
        badge = f"{relation}（{titles}）" if titles else f"{relation}（无头衔）"
        rows.append(
            f"| {item.evidence_id} | {_cell(item.source_id)} | {item.category} | {where} | "
            f"{_cell(badge)} | {_cell(item.read_version)} | "
            f"{_cell(_link_with_page(item))} | {'通过' if item.quote_verified else '失败'} | {_cell(item.quote)} |"
        )
    return "\n".join(rows)


def bibliography_table(evidence: list[EvidenceItem]) -> str:
    """参考文献条目单列：它们是"这篇论文确实引用了代表作"的书目证据，不是引用语境。"""
    items = _bibliography(evidence)
    if not items:
        return "（本次没有命中落在参考文献区的条目。）"
    rows = [
        "| 编号 | 来源 | 章节 | 判定 | 短引 |",
        "|---|---|---|---|---|",
    ]
    for item in items:
        rows.append(
            f"| {item.evidence_id} | {_cell(item.source_id)} | "
            f"{_cell(item.location.get('section_title'))} | {item.category} | {_cell(item.quote)} |"
        )
    rows.append("")
    rows.append(
        f"> 共 {len(items)} 条。这类条目只说明被引，不能作为采用/比较/评价的依据，"
        "因此不计入摘要、逐篇分析与覆盖统计；纯文献罗列一律按未判定处理。"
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
    lines = [
        "- 引用方向：仅统计后续论文对代表作的引用（outgoing citations），不含参考文献方向的反向引用。",
        "- 材料范围：仅限可获取全文的文献；无全文来源记 no_fulltext，不推断用途，也不计入正向。",
        "- 引用体例：方括号数字制（如 [12]）与作者-年份制（如 (Cao et al., 2021)）都处理；"
        "作者-年份制要求姓氏与代表作首作者一致，否则不算命中。",
        "- 引用语境：只统计正文；落在 References/Bibliography 的命中单列附录，不计入单元与类别统计。",
        f"- 检索截止：{meta.get('date', '')}；只覆盖 {meta.get('representative_count', '0')} 篇代表作、"
        f"{coverage.get('unique_sources', 0)} 条独立来源。",
        f"- 覆盖规模：支持单元 {coverage.get('judged', 0)} 个；版本归一后来源（按代表作累计）"
        f"{coverage.get('after_dedup', 0)}。",
    ]
    if coverage.get("pdf_corrupt"):
        lines.append(
            f"- 文件完整性：{coverage['pdf_corrupt']} 篇 PDF 结构损坏（截断/无 EOF），"
            "单列为不可解析，不计入成功获取全文。"
        )
    return "\n".join(lines)


def _as_eval_list(eval_results: Any) -> list[dict[str, Any]]:
    if not eval_results:
        return []
    if isinstance(eval_results, dict):
        return [eval_results]
    return [item for item in eval_results if isinstance(item, dict)]


def misjudgment_analysis(
    evidence: list[EvidenceItem],
    eval_results: Any = None,
) -> str:
    """运行内异常信号 + 评测错分对（仅数量，不挂运行证据编号）。

    评测的 gold 集没有 E 编号，不能把 gold 错分对硬挂到本次运行的证据上；
    本节只报可观察项：错分对数量、heuristic 条数、复核状态、扩窗次数。
    """
    lines: list[str] = []
    primary = _as_eval_list(eval_results)
    # 主集要跟系统实际运行的模式对齐：真实运行走 LLM，就把 LLM 那份评测放前面，
    # 关键词基线只作对照，不能拿基线的错分对去解释系统表现。
    primary.sort(key=lambda item: 0 if str(item.get("mode")) == "llm" else 1)
    primary_result = primary[0] if primary else {}

    # 评测错分对（仅数量 + 占比，不挂运行证据编号）
    errors = primary_result.get("errors") or []
    if errors:
        total = len(errors)
        pairs: dict[tuple[str, str], int] = {}
        for error in errors:
            key = (str(error.get("gold_category", "")), str(error.get("pred_category", "")))
            pairs[key] = pairs.get(key, 0) + 1
        top = sorted(pairs.items(), key=lambda kv: -kv[1])[:5]
        source = primary_result.get("_source", "gold 集")
        lines.append(
            f"**评测错分对（{source}，{primary_result.get('n', 0)} 条，"
            f"{primary_result.get('mode', 'unknown')} 模式；非本次运行证据）**"
        )
        for index, ((gold, pred), count) in enumerate(top, start=1):
            pct = count / total * 100
            lines.append(f"{index}. gold={gold} → pred={pred}（{count} 例，占全部错分对 {pct:.0f}%）")
        lines.append("")

    # 运行内可观察信号（只数正文引用语境，参考文献条目单列）
    in_text = _in_text(evidence)
    heuristic = [it for it in in_text if it.judge_method == "heuristic"]
    unclear = [it for it in in_text if it.category == "unclear"]
    skipped = [it for it in in_text if it.review_status == "skipped"]
    rejected = [it for it in in_text if it.review_status == "rejected"]

    lines.append("**运行内异常信号**")
    lines.append(
        f"1. 关键词降级：{len(heuristic)} 条为 heuristic 判定"
        f"（占 {len(heuristic) / max(len(in_text), 1) * 100:.0f}%），不计入正向支持单元。"
    )
    # 单元级 unclear：该单元内所有证据都判不出来，才算真的"未能判定"
    unit_categories: dict[str, list[str]] = {}
    for item in in_text:
        unit_categories.setdefault(item.support_unit or item.evidence_id, []).append(item.category)
    unclear_units = sum(
        1 for cats in unit_categories.values() if cats and all(c == "unclear" for c in cats)
    )
    lines.append(
        f"2. 未能判定：{len(unclear)} 条证据判为 unclear（已尝试扩窗，仍证据不足）；"
        f"按“来源×代表作取最强证据”归并后，纯 unclear 单元 {unclear_units} 个。"
    )
    lines.append(
        f"3. 复核未执行：{len(skipped)} 条标记 skipped；"
        f"复核否决：{len(rejected)} 条标记 rejected（所在单元按最强证据重新归类）。"
    )
    lines.append(
        "4. 身份未核验：头衔留空，不放大为个人评价；仅姓名/弱信号锚点一律视为 unverified。"
    )
    lines.append(
        "以上为可观察的运行信号，非归因结论；真实误判归因需人工逐条读取错例后撰写。"
    )
    return "\n".join(lines)


def evaluation_section(eval_results: Any) -> str:
    results = _as_eval_list(eval_results)
    if not results:
        return (
            "本次未运行评测。可执行：\n\n```bash\n"
            "citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl "
            "--out outputs/eval_pdf_gold\n```\n\n评测产物会写入 `eval_report.json`。"
        )
    # 主集对齐系统实际模式：LLM 在前，关键词基线只作对照
    results.sort(key=lambda item: 0 if str(item.get("mode")) == "llm" else 1)

    def _fidelity(item: dict[str, Any]) -> str:
        value = item.get("quote_fidelity")
        return f"{value:.4f}" if isinstance(value, (int, float)) else "不适用"

    overview = [
        "| 标注集 | n | 模式 | macro-F1 | 95% bootstrap CI | 短引忠实度 |",
        "|---|---|---|---|---|---|",
    ]
    for item in results:
        ci = item.get("macro_f1_ci95", [0, 0])
        overview.append(
            f"| {item.get('_source', '未标注来源')} | {item.get('n', 0)} | "
            f"{item.get('mode', 'unknown')} | {item.get('macro_f1', 0):.4f} | "
            f"[{ci[0]:.4f}, {ci[1]:.4f}] | {_fidelity(item)} |"
        )

    primary = results[0]
    per_class = [
        row for row in primary.get("per_class", [])
        if row.get("support", 0) or row.get("predicted", 0)
    ]
    rows = ["| 类别 | P | R | F1 | support | pred |", "|---|---|---|---|---|---|"]
    for row in per_class:
        rows.append(
            f"| {row['label']} | {row['precision']:.3f} | {row['recall']:.3f} | "
            f"{row['f1']:.3f} | {row['support']} | {row['predicted']} |"
        )

    lines = [
        "第一个标注集为主集，其每类指标见下表；其余列出以便对照，不合并统计。",
        "",
        *overview,
        "",
        f"**主集各类指标（{primary.get('_source', '未标注来源')}）**",
        "",
        *rows,
        "",
    ]

    # 三维标签拆开看：合成类别 macro-F1 会被零支持类别压低，
    # 分维度准确率才说明每个轴到底判得怎么样。
    dims = primary.get("label_accuracy") or {}
    if dims:
        lines.append(
            "**主集分维度准确率**："
            + "；".join(f"{name}={float(value):.3f}" for name, value in dims.items())
            + "。"
        )
        lines.append("")

    confusion = primary.get("confusion_matrix") or {}
    if confusion:
        labels = [
            row["label"] for row in primary.get("per_class", []) if row.get("support", 0)
        ]
        all_labels = [row["label"] for row in primary.get("per_class", [])]
        # 列要覆盖"被判成过的类别"，否则零支持但被误判进去的列（如 method_adopt / unclear）会整列消失
        cols = [label for label in all_labels if any(confusion.get(r, {}).get(label, 0) for r in labels)]
        if labels and cols:
            lines.append("**主集混淆矩阵**（行=gold，列=pred；行只列有支持度的类别，列只列出现过的判定）")
            lines.append("")
            lines.append("| gold \\ pred | " + " | ".join(cols) + " |")
            lines.append("|---" * (len(cols) + 1) + "|")
            for row_label in labels:
                counts = [str(int(confusion.get(row_label, {}).get(col, 0))) for col in cols]
                lines.append(f"| {row_label} | " + " | ".join(counts) + " |")
            lines.append("")
    if any(item.get("mode") == "heuristic" for item in results):
        lines.append(
            "- **限定**：`heuristic` 行是关键词基线，不是 LLM 判定质量；"
            "关键词基线直接复制原句当短引，短引忠实度对该模式不适用。"
        )
    if any(item.get("quote_fidelity") is not None for item in results):
        lines.append(
            "- **限定**：短引忠实度只检查“模型给出的短引是否在同一语境里能找到”，"
            "它证明没有编造，不证明判定正确。"
        )
    lines.append(
        "- **限定**：标注集规模小、类别分布偏斜（真实语料里 method_adopt / negative 可能为 0），"
        "macro-F1 的置信区间很宽，不能当成系统整体准确率。"
    )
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
        "pdf_corrupt": "有文件但不可解析（截断/损坏，不计入成功获取）",
        "cited_but_no_context": "有全文但无目标语境",
        "unverified_identity": "身份未核验证据条数",
        "approx_location": "位置近似证据条数",
        "keyword_located": "方括号制关键词定位（未核对参考文献条目/年份）",
        "author_year_located": "作者-年份制关键词定位（同上，未核对条目）",
        "quote_failed": "短引未通过证据条数",
        "in_text_evidence": "正文引用语境证据条数",
        "in_bibliography": "落在参考文献区的命中（单列，不计入上述统计）",
        "bibliography_sources": "命中参考文献区的来源数（去重）",
        "biblio_only_sources": "正文无语境、只剩参考文献条目的来源数",
        "biblio_duplicates": "与正文重复、已从附录去掉的参考文献条目",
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
    # 并发判定时写盘顺序取决于线程完成先后，渲染前按编号排序，保证表格可读且稳定
    def _order(record: DecisionRecord) -> tuple[int, str]:
        digits = re.sub(r"\D", "", str(record.decision_id))
        return (int(digits) if digits else 0, str(record.decision_id))

    for item in sorted(decisions, key=_order):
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
        f"本次在正文命中 {coverage.get('in_text_evidence', len(evidence))} 处引用，"
        f"按“来源×代表作”归并为 {coverage.get('judged', 0)} 个支持单元。",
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
    if coverage.get("in_bibliography"):
        parts.append(
            f"另有 {coverage['in_bibliography']} 条命中落在参考文献区（涉及 "
            f"{coverage.get('bibliography_sources', 0)} 个来源，其中 "
            f"{coverage.get('biblio_only_sources', 0)} 个来源正文一条语境都没定位到），"
            "只说明被引、无法判定用途，单列于附录。"
        )
    parts.append(f"独立来源 {coverage.get('unique_sources', 0)} 条。")
    parts.append("结论严格限定于本次实际核查材料；未发现不等于不存在。")
    return "".join(parts)


def runtime_limitations(evidence: list[EvidenceItem], coverage: dict[str, int]) -> str:
    in_text = _in_text(evidence)
    lines = ["- 无全文来源：{} 篇，统一进入 no_fulltext，不参与正向统计。".format(coverage.get("no_fulltext", 0))]
    if coverage.get("pdf_corrupt"):
        lines.append(
            "- 文件损坏：{} 篇 PDF 截断或无 EOF，单列为不可解析，不计入成功获取全文。".format(
                coverage["pdf_corrupt"]
            )
        )
    lines.append("- 未能判定（unclear）：{} 个支持单元。".format(coverage.get("unclear", 0)))
    unverified = sum(
        1 for item in in_text if (item.identity or {}).get("relation") == "unverified"
    )
    lines.append("- 身份未核验证据：{} 条，头衔一律留空。".format(unverified))
    notable = sum(1 for item in in_text if (item.identity or {}).get("titles"))
    lines.append(
        "- 命中头衔的证据：{} 条，其余条目标注“未命中头衔”，不放大为著名学者评价。".format(notable)
    )
    approx = sum(1 for item in in_text if item.location.get("is_approx"))
    lines.append("- 位置近似证据：{} 条（关键词定位，未核对参考文献条目与年份）。".format(approx))
    keyword = sum(
        1 for item in in_text if item.location.get("match_method") == "keyword"
    )
    author_year = sum(
        1 for item in in_text if item.location.get("match_method") == "keyword_author_year"
    )
    lines.append(
        "- 关键词降级定位：{} 条按“代表作简称 + 方括号引用标记”、{} 条按作者-年份标记定位；"
        "两者都不核对参考文献条目，属近似匹配。".format(keyword, author_year)
    )
    failed = sum(1 for item in in_text if not item.quote_verified)
    lines.append("- 短引未通过原文回查：{} 条（已剔除或降级）。".format(failed))
    biblio = coverage.get("in_bibliography") or len(_bibliography(evidence))
    if biblio:
        lines.append(
            "- 参考文献条目：{} 条命中落在 References/Bibliography，单列附录，"
            "不计入摘要、逐篇与覆盖统计。".format(biblio)
        )
    lines.append("- 页码来自 PDF 物理页；未接 GROBID 时没有 pb 坐标，位置以页码 + 字符区间给出，不伪造。")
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
    eval_results: Any = None,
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
        "MISJUDGMENT": misjudgment_analysis(evidence, eval_results),
        "EVALUATION": evaluation_section(eval_results),
        "EVIDENCE_TABLE": evidence_table(evidence),
        "BIBLIO_EVIDENCE": bibliography_table(evidence),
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
    (re.compile(r"==(.+?)=="), r"<mark>\1</mark>"),
    (re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)"), r'<a href="\2">\1</a>'),
)
# 裸 URL（含 #page=N）转成可点链接：报告里的"来源链接"要能一键跳到 PDF 对应页
_BARE_URL = re.compile(r"(?<![\"'>=])https?://[^\s<>\"）)]+")


def _inline(text: str) -> str:
    escaped = html.escape(text)
    for pattern, repl in _INLINE:
        escaped = pattern.sub(repl, escaped)
    escaped = _BARE_URL.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', escaped)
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
