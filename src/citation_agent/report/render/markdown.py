"""报告渲染：逐代表作一节 + 五要素证据块 + 运行时局限 + HTML 打印版。

Markdown 是中间产物；HTML 为交付形态（带打印 CSS，浏览器可直接导出 PDF）。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ...ingestion.representative import COMPONENT_LABEL, cut_text
from ...judgment.classifier import POSITIVE_CATEGORIES
from ...schemas import (
    DECISION_CATEGORY_ORDER,
    CitationSource,
    DecisionRecord,
    EvidenceItem,
    RepresentativePaper,
    decision_category,
)
from ...utils.text import is_bibliography_evidence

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

    match = str(identity.get("titles_match") or "")
    # 头衔能不能"计入"要看核验结果，不能只看有没有命中名册：
    # unconfirmed/name_only 只是疑似，team_member 只是参与，都不算个人层面的知名学者背书。
    title_counted = (
        bool(titles)
        and match in {"confirmed", "confirmed_manual", "orcid_confirmed"}
        and relation in {"individual_positive", "team_work"}
    )
    if title_counted:
        head = f"头衔={'、'.join(titles)}（{_RELATION_LABEL.get(relation, relation)}，计入高影响力）"
    elif titles:
        head = (
            f"头衔={'、'.join(titles)}（{_RELATION_LABEL.get(relation, relation)}，"
            f"核对={match or '未核对'}，不计入高影响力）"
        )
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


def _high_impact_citers(items: list[EvidenceItem], h_index_cutoff: int = 40) -> str:
    """高影响力引用者：引用类别与身份双闸门，不再由作者位次单独决定。

    旧实现只看 `identity.relation`（第一/末位作者），于是一批 background/comparison
    甚至 negative 的引用者被写进"个人明确评价（计入高影响力）"，与同一份报告里
    `positive=0` 自相矛盾。现在必须同时满足：

    1. 该作者至少有一条证据落在正向类别（method_adopt / method_extend / result_positive），
       且该条证据不是关键词兜底（judge_method != heuristic）；
    2. 身份达到门槛：头衔与引用文献首页机构对上，或 h-index >= 配置阈值。

    两条不满足都不进"已核验的正面引用者"，只单列备查。因此 positive=0 时该节为空，
    这是正确结果，不是漏检。
    """
    positive = [
        item
        for item in items
        if item.category in POSITIVE_CATEGORIES
        and getattr(item, "judge_method", "llm") != "heuristic"
    ]
    seen: dict[str, dict[str, Any]] = {}
    for item in items:
        identity = item.identity or {}
        name = str(identity.get("name") or "") or item.source_id
        info = seen.setdefault(
            name,
            {
                "sources": [],
                "relations": set(),
                "anchors": set(),
                "titles": [],
                "titles_match": "",
                "h_index": 0,
                "categories": set(),
                "positive": False,
                "position": 0,
            },
        )
        info["sources"].append(item.source_id)
        info["relations"].add(identity.get("relation", "unverified"))
        info["anchors"].add(str(identity.get("anchor") or "none"))
        if not info["position"]:
            info["position"] = int(identity.get("position") or 0)
        if not info["titles_match"]:
            info["titles_match"] = str(identity.get("titles_match") or "")
        info["h_index"] = max(info["h_index"], int(identity.get("h_index") or 0))
        info["categories"].add(item.category)
        if not info["titles"]:
            info["titles"] = list(identity.get("titles") or [])
        if any(item is pos for pos in positive):
            info["positive"] = True
    if not seen:
        return "（无可用身份信息）"

    def titled(info: dict[str, Any]) -> bool:
        return bool(info["titles"]) and info["titles_match"] in {
            "confirmed",
            "confirmed_manual",
            "orcid_confirmed",
        }

    def high_cited(info: dict[str, Any]) -> bool:
        return info["h_index"] >= h_index_cutoff

    def individual(info: dict[str, Any]) -> bool:
        # 作业口径：知名学者出现在共同作者名单里只算参与，不算个人评价。
        # 中间作者即使 h-index 再高，也不能进"已核验的正面引用者"。
        return not info["relations"] <= {"team_member", "team_work"}

    def describe(name: str, info: dict[str, Any]) -> str:
        titles = "、".join(str(t) for t in info["titles"]) if info["titles"] else "未命中头衔名单"
        anchors = "/".join(sorted(info["anchors"]))
        return (
            f"- {name}（锚点={anchors}，h-index={info['h_index'] or '未取得'}，"
            f"头衔={titles}，引用类别={'、'.join(sorted(info['categories']))}，"
            f"来源 {_cell(info['sources'][0])}）"
        )

    lines: list[str] = []
    verified = {
        n: i
        for n, i in seen.items()
        if i["positive"] and individual(i) and (titled(i) or high_cited(i))
    }
    lines.append(f"**已核验的正面引用者（正向类别 + 身份门槛：头衔命中或 h-index >= {h_index_cutoff}）**")
    if verified:
        lines.extend(describe(n, i) for n, i in sorted(verified.items()))
    else:
        lines.append("- 无：本次证据里没有同时满足正向类别与身份门槛的引用者")

    team_only = {
        n: i
        for n, i in seen.items()
        if i["positive"] and i["relations"] <= {"team_member", "team_work"}
    }
    if team_only:
        detail = "、".join(
            f"{n}（第 {i.get('position') or '—'} 作者）" for n, i in sorted(team_only.items())
        )
        lines.append(f"仅团队参与（中间作者，不作个人评价）：{detail}")

    positive_weak = {
        n: i for n, i in seen.items() if i["positive"] and n not in verified and n not in team_only
    }
    if positive_weak:
        detail = "、".join(
            f"{n}（{'h-index=' + str(i['h_index']) if i['h_index'] else '未取得可核验计量'}）"
            for n, i in sorted(positive_weak.items())
        )
        lines.append(f"有正向引用但学术身份未能核验（不计入高影响力）：{detail}")

    only_filtered = {
        n: i
        for n, i in seen.items()
        if not i["positive"] and i["categories"] & {"background", "comparison", "negative", "data_reuse"}
    }
    if only_filtered:
        detail = "、".join(
            f"{n}（{'、'.join(sorted(i['categories']))}）" for n, i in sorted(only_filtered.items())
        )
        lines.append(f"仅有背景/对比/负向引用（不计入高影响力）：{detail}")

    coauthor = {n: i for n, i in seen.items() if i["relations"] == {"coauthor_only"}}
    if coauthor:
        names = "、".join(sorted(coauthor))
        lines.append(f"仅共同署名（不计入高影响力）：{names}")

    rejected = {n: i for n, i in seen.items() if i["titles_match"] == "different_person"}
    if rejected:
        names = "、".join(sorted(rejected))
        lines.append(f"同名不同人（已核验排除，不计入高影响力）：{names}")

    unverified = {n: i for n, i in seen.items() if i["relations"] == {"unverified"} and not i["positive"]}
    if unverified:
        names = "、".join(sorted(unverified))
        only_ids = all(re.fullmatch(r"[A-Za-z]+-\d+", name) for name in unverified)
        label = "未核验（未取得作者名，仅列来源编号）" if only_ids else "未核验（仅列姓名，不占正文结论）"
        lines.append(f"{label}：{names}")
    return "\n".join(lines)


def representatives_table(representatives: list[RepresentativePaper]) -> str:
    rows = [
        "| 论文 | 年份 | 署名 | 被引 | 得分 | 扰动稳定性 | 是否入选 |",
        "|---|---|---|---|---|---|---|",
    ]
    for item in representatives:
        paper = item.paper
        role = "通讯" if getattr(paper, "is_corresponding", False) else {
            "first": "一作",
            "last": "末位",
            "middle": "中间",
        }.get(paper.author_position, "—")
        rows.append(
            f"| {_cell(paper.title)} | {paper.year} | {role} | {paper.citation_count} | "
            f"{item.score:.2f} | {item.stability:.2f} | {'是' if item.selected else '否'} |"
        )
    return "\n".join(rows)


def representative_sections(
    representatives: list[RepresentativePaper],
    evidence: list[EvidenceItem],
    sources: list[CitationSource],
    h_index_cutoff: int = 40,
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
        components = "、".join(
            f"{COMPONENT_LABEL.get(k, k)}={v:.2f}" for k, v in representative.components.items()
        )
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
                    _high_impact_citers(items, h_index_cutoff),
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


def selection_rule(coverage: dict[str, Any]) -> str:
    """"代表作筛选"一节的规则说明：口径、门槛、最终篇数全部来自本次运行的审计结果。"""
    label = coverage.get("selection_label") or "未记录口径"
    cutoff = coverage.get("selection_cutoff") or ""
    if isinstance(cutoff, dict):  # 早期产物里这里存的是整份规则
        cutoff = cutoff.get("cutoff") or ""
    detail = cut_text(coverage.get("selection_band_diag") or {})
    count = coverage.get("representative_count")
    threshold = coverage.get("selection_stability_threshold")
    how = {
        "score": "只收加权总分不低于门槛的论文",
        "band": "按分数曲线的自然断点划一档，断点之前全部入选",
        "rank": "按加权总分取前几名",
    }.get(cutoff, "按加权总分排序")
    parts = [
        "筛选规则：代表作由程序在运行时从抓到的发表记录中筛选、打分，篇数是结果而不是输入——"
        "权重覆盖被引、作者位次、会议/期刊等级与方向匹配，并对每个权重做 ±20% 扰动；"
        "排序在扰动下稳不住的论文不进入核查。",
        f"本次入选口径：**{label}**（{how}）；各库得分分布：{detail}。",
    ]
    if threshold is not None:
        parts.append(f"另叠加稳定率门槛 {threshold}：扰动后仍满足同一口径的比例低于它就不入选。")
    if count is not None:
        parts.append(f"按此规则本次入选 **{count} 篇**。逐名次的分数、稳定率与落选理由见 `representative_ranking.json`。")
    return "".join(parts)


def applicability(meta: dict[str, str], coverage: dict[str, int]) -> str:
    lines = [
        "- 引用方向：仅统计后续论文对代表作的引用（outgoing citations），不含参考文献方向的反向引用。",
        "- 材料范围：仅限可获取全文的文献；无全文来源记 no_fulltext，不推断用途，也不计入正向。",
        "- 引用体例：方括号数字制（如 [12]）与作者-年份制（如 (第一作者 et al., 2021)）都处理；"
        "作者-年份制要求姓氏与代表作首作者一致，否则不算命中。",
        "- 引用语境：只统计正文；落在 References/Bibliography 的命中单列附录，不计入单元与类别统计。",
        f"- 检索截止：{meta.get('date', '')}；只覆盖 {meta.get('representative_count', '0')} 篇代表作、"
        f"{coverage.get('unique_sources', 0)} 条独立来源。",
        f"- 覆盖规模：支持单元 {coverage.get('judged', 0)} 个；版本归一后来源（按代表作累计）"
        f"{coverage.get('after_dedup', 0)}。"
        f"仅片段未读正文 {coverage.get('snippet_only', 0)} 条，单列为线索、不计证。",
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
    lines.append(
        "- **口径**：116 条扩标集由原 46 条人工标注加 70 条按同一判定口径补标组成，"
        "补标逐条写了理由，句子全部在解析正文里逐字命中；"
        "标注人不同，故同一提示词下的两套结果分开列，不合并上报。"
    )
    return "\n".join(lines)


ABLATION_LABELS: dict[str, str] = {
    "baseline": "完整流水线（章节脚手架 + 上下文窗口 + 边界规则）",
    "no_section": "去章节标题脚手架",
    "no_window": "只给引用句（去上下文窗口）",
    "heuristic_ref": "关键词基线（不调用模型）",
    "naive_llm": "通用大模型单轮直接判（无边界规则/示例/脚手架）",
}


def ablation_section(ablation: dict[str, Any] | None) -> str:
    """消融与对照：同一标注集上逐项关掉模块，看 macro-F1 掉多少。"""
    if not ablation:
        return (
            "本次未运行消融实验。可执行 `citation-agent evaluate --ablations`，"
            "结果写入 `ablation_report.json`。"
        )
    rows = [
        "| 变体 | macro-F1 | 95% bootstrap CI | 短引忠实度 |",
        "|---|---|---|---|",
    ]
    base = float((ablation.get("baseline") or {}).get("macro_f1") or 0)
    for key, item in ablation.items():
        if not isinstance(item, dict):
            continue
        f1 = item.get("macro_f1")
        if not isinstance(f1, (int, float)):
            continue
        ci = item.get("macro_f1_ci95") or [0, 0]
        fidelity = item.get("quote_fidelity")
        delta = ""
        if key != "baseline" and base:
            delta = f"（{f1 - base:+.4f}）"
        rows.append(
            f"| {ABLATION_LABELS.get(key, key)} | {f1:.4f}{delta} | "
            f"[{ci[0]:.4f}, {ci[1]:.4f}] | "
            f"{f'{fidelity:.4f}' if isinstance(fidelity, (int, float)) else '不适用'} |"
        )
    if len(rows) <= 2:
        return "消融结果为空，未形成可比的对照表。"
    lines = [
        "同一标注集、同一判定提示词，只改一个变量；括号内是相对完整流水线的差值。",
        "",
        *rows,
        "",
        "- **对照口径**：`naive_llm` 把同一条引用句直接丢给通用大模型，只给八类标签空间，"
        "不给章节标题、上下文窗口、边界规则与示例，用来量化“分阶段流水线 + 显式规则”的增益。",
        "- **限定**：单次运行的差值受标注集规模限制，只能看方向，不能当显著性结论。",
    ]
    return "\n".join(lines)


def ecosystem_section(ecosystem: dict[str, Any] | None) -> str:
    """论文之外的影响力（开源生态 / 产业界）。数字全部来自本次运行的 ecosystem.json。"""
    if not ecosystem:
        return "本轮未采集论文之外的影响力维度（配置 `ecosystem.enabled` 关闭或采集失败）。"
    if ecosystem.get("error"):
        return f"生态影响力采集失败，本轮不做估算：`{ecosystem['error']}`"
    lines = [
        "| 代表作 | 检索词 | GitHub 仓库 | 前列累计星标 | 模型/数据集托管 |",
        "|---|---|---|---|---|",
    ]
    for rep in ecosystem.get("representatives", []):
        gh = rep.get("github") or {}
        host = rep.get("hosting") or {}
        repos = f"{gh.get('total_count', 0)} 个" if gh.get("status") == "ok" else "不可用"
        stars = str(gh.get("stars", 0)) if gh.get("status") == "ok" else "—"
        if host.get("status") == "ok":
            n_models = len(host.get("models") or [])
            n_data = len(host.get("datasets") or [])
            if n_models or n_data:
                hosting = f"模型 {n_models} / 数据集 {n_data}"
            else:
                hosting = "0（该关键词下无托管）"
        else:
            hosting = "不可用"
        lines.append(f"| {_cell(rep.get('title'))} | `{rep.get('keyword')}` | {repos} | {stars} | {hosting} |")
    tops = [
        repo
        for rep in ecosystem.get("representatives", [])
        for repo in (rep.get("github") or {}).get("top", [])[:3]
    ]
    if tops:
        lines += ["", "**代表性开源项目（按星标，未核实是否作者本人维护）**", ""]
        for repo in sorted(tops, key=lambda r: -r.get("stars", 0))[:6]:
            lines.append(
                f"- [{repo['name']}]({repo['url']})　★{repo['stars']}　最近推送 {repo.get('pushed_at') or '未知'}"
            )
    industry = ecosystem.get("industry") or {}
    if industry.get("share") is not None:
        lines += [
            "",
            f"- 产业界引用：有机构信息的来源 {industry['sources_with_affiliation']} 条，"
            f"其中公司来源 {industry['industry_sources']} 条（{industry['share']:.0%}）。",
            f"- 口径说明：{industry.get('note', '')}",
        ]
    host_notes = {
        (rep.get("hosting") or {}).get("endpoint_note")
        for rep in ecosystem.get("representatives", [])
        if (rep.get("hosting") or {}).get("endpoint_note")
    }
    if host_notes:
        lines += ["", f"- 托管平台端点：{'；'.join(sorted(host_notes))}。"
                  "检索为平台公开检索接口，按方法名精确匹配，0 条即该关键词下确实没有对应模型/数据集。"]
    lines += [
        "",
        "- 口径：GitHub 检索是按代表作方法名/数据集名做的**复用代理指标**，只说明仓库提到了该方法，"
        "不等于代码来自作者；方法名本身是通用技术词时（如某通用技术词）仓库数会混入同名噪声，"
        "以“前列项目 + 星标”为准，仓库总数只作量级参考。"
        "托管平台不可达时记不可用，不用其他数字替代。",
    ]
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
        "background_negative": "背景/对比/负向（过滤，合计）",
        "background_units": "　其中背景陈述",
        "comparison_units": "　其中对比/基线",
        "negative_units": "　其中明确负向",
        "identity_with_metrics": "取得可核验计量的来源数（身份核验覆盖）",
        "identity_hard_anchor": "身份有硬锚点（署名 ORCID / OpenAlex 作者 id）的来源数",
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
        "snippet_only": "仅有 S2 引用片段、未读正文（只作线索，不计证）",
        "s2_influential_sources": "S2 标记为具影响力的来源（用于排序）",
        "titles_registry_lists": "本轮实际核验的头衔名册份数",
        "titles_registry_people": "名册覆盖的姓名数（合并去重后）",
        "titled_sources": "命中头衔且身份已核对的引用者（去重；机构或 ORCID 对上）",
        "titled_orcid_confirmed": "其中按作者 ORCID 与 Wikidata 奖项记录核实的人数",
        "titled_name_only": "名册命中但机构没核对上（疑似，单列，不计入上一行）",
        "highly_cited_sources": "高被引引用者（h-index ≥ 40 且锚点 ≥ medium）",
        "s2_intent_compared": "与 S2 意图标签可比的证据条数",
        "s2_intent_agree": "其中与 S2 标签一致的条数",
    }
    rows = ["| 环节 | 数量 |", "|---|---|"]
    for key, label in labels.items():
        rows.append(f"| {label} | {coverage.get(key, 0)} |")
    if not (coverage.get("titled_sources") or coverage.get("titled_name_only")):
        # 0 不是"引用者都没头衔"，要说清是哪一步没成，免得被读成结论
        lists = coverage.get("titles_registry_lists")
        if lists is None:
            why = "本轮未配置头衔名册"
        elif int(lists) == 0:
            why = "名册一份也没取到（抓取失败，或本轮按既有数据运行、未新取这份名册）"
        else:
            why = f"名册取到 {int(lists)} 份，但没有引用者姓名命中"
        rows += [
            "",
            f"> 注：头衔两项为 0 是因为{why}，不是“施引者都没有 Fellow/院士头衔”。"
            "身份核验改用 h-index 与同名判定，结论里不写头衔。",
        ]
    return "\n".join(rows)


_DECISION_HINT = {
    "补查与召回": "候选不够、档案对不上、取不到全文时，先补哪一路材料",
    "身份核验": "同名、机构不可核对、作者档案缺失时，这条引用算不算数",
    "过滤修正": "判定结果与正文对不上时，改判或降级",
    "停止决策": "材料、预算或收益到了边界，停止继续投入",
}


def decisions_table(decisions: list[DecisionRecord]) -> str:
    """按四类分组列出决策；组内保留 decisions.jsonl 的原始条目，不重写措辞。"""
    # 并发判定时写盘顺序取决于线程完成先后，渲染前按编号排序，保证表格可读且稳定
    def _order(record: DecisionRecord) -> tuple[int, str]:
        digits = re.sub(r"\D", "", str(record.decision_id))
        return (int(digits) if digits else 0, str(record.decision_id))

    if not decisions:
        return "本轮没有留下决策记录：材料一次到位，也没有需要改判或提前收口的环节。"

    grouped: dict[str, list[DecisionRecord]] = {name: [] for name in DECISION_CATEGORY_ORDER}
    for item in sorted(decisions, key=_order):
        grouped[decision_category(str(getattr(item, "phase", "")))].append(item)

    rows = [
        f"本轮留下 {len(decisions)} 条决策，每条在 `decisions.jsonl` 里都有编号可查。"
        "按它把流程推向哪里分为四类：",
        "",
        "| 类别 | 条数 | 这一类回答什么 |",
        "|---|---|---|",
    ]
    for name in DECISION_CATEGORY_ORDER:
        rows.append(f"| {name} | {len(grouped[name])} | {_DECISION_HINT.get(name, '')} |")

    for name in DECISION_CATEGORY_ORDER:
        items = grouped[name]
        if not items:
            continue
        rows += [
            "",
            f"### {name}（{len(items)} 条）",
            "",
            "| 编号 | 触发条件 | 观察到什么 | 动作 | 结论变化 |",
            "|---|---|---|---|---|",
        ]
        for item in items:
            rows.append(
                f"| {item.decision_id} | {_cell(item.trigger)} | {_cell(item.observation)} | "
                f"{_cell(item.action)} | {_cell(item.before)} → {_cell(item.after)} |"
            )
    return "\n".join(rows)


def build_summary(evidence: list[EvidenceItem], coverage: dict[str, int]) -> str:
    """摘要数字全部来自支持单元统计，与覆盖表、正文保持同一口径。"""
    if not evidence and not coverage.get("no_fulltext"):
        return (
            "本次运行未形成可判定的证据条目。候选池里没有论文能同时对上姓名与机构，"
            "系统没有用同名者的论文或任何本地资料来补足。"
            "建议补充 ORCID、教师主页 URL，或在配置里补上机构的英文名/缩写别名后重跑。"
        )
    parts = [
        f"本次在正文命中 {coverage.get('in_text_evidence', len(evidence))} 处引用，"
        f"按“来源×代表作”归并为 {coverage.get('judged', 0)} 个支持单元。",
        f"其中正向支持 {coverage.get('positive', 0)} 个、仅数据复用 {coverage.get('data_reuse', 0)} 个、"
        f"背景/对比/负向合计 {coverage.get('background_negative', 0)} 个"
        f"（背景 {coverage.get('background_units', 0)}、对比 {coverage.get('comparison_units', 0)}、"
        f"负向 {coverage.get('negative_units', 0)}）、未能判定 {coverage.get('unclear', 0)} 个。",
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


def runtime_limitations(
    evidence: list[EvidenceItem], coverage: dict[str, int], cache: dict[str, Any] | None = None
) -> str:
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
    lines.append("- 身份未核验（relation=unverified）证据：{} 条，不写成著名学者评价。".format(unverified))
    # 头衔分三档：已核验 / 同名待核 / 未命中。之前把"带候选头衔"的条目也算进
    # "命中头衔"，报告读起来像每条都有背书，实际只有第一档能计入高影响力。
    confirmed_titles = sum(
        1
        for item in in_text
        if (item.identity or {}).get("titles")
        and str((item.identity or {}).get("titles_match") or "")
        in {"confirmed", "confirmed_manual", "orcid_confirmed"}
    )
    pending_titles = sum(
        1
        for item in in_text
        if (item.identity or {}).get("titles")
        and str((item.identity or {}).get("titles_match") or "") == "unconfirmed"
    )
    no_titles = sum(1 for item in in_text if not (item.identity or {}).get("titles"))
    lines.append(
        "- 头衔已核验的证据：{} 条（来源可指，计入高影响力门槛）；"
        "同名待核：{} 条（只记候选头衔，不计入）；未命中头衔：{} 条。".format(
            confirmed_titles, pending_titles, no_titles
        )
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
    lines.extend(_cache_limitation_lines(cache))
    return "\n".join(lines)


def _cache_limitation_lines(cache: dict[str, Any] | None) -> list[str]:
    """缓存口径的如实交代：哪部分是这次真抓的，哪部分是上次的旧响应。

    作业允许"缓存与失败重试等常规操作"和"演示用本地缓存应对网络波动"，但不允许
    把缓存结果表述成本次真实抓取。所以模式、联网成功数、兜底数三项全部写出，
    并指向同目录的 cache_usage.json（逐条 URL 与年龄）。
    """
    if not cache:
        return []
    from ...utils.cache import LLM_MODE_LABEL, MODE_LABEL

    mode = str(cache.get("mode") or "network")
    lines = [
        "- 缓存口径：{}（`--cache-mode`）。本次联网成功 {} 次请求，未过期缓存命中 {} 次，"
        "过期缓存兜底 {} 次，逐条明细见 `cache_usage.json`。".format(
            MODE_LABEL.get(mode, mode),
            cache.get("http_live_requests", 0),
            cache.get("http_cache_hits", 0),
            cache.get("http_stale_fallbacks", 0),
        )
    ]
    llm_mode = str(cache.get("llm_mode") or "auto")
    # 两段细口径只在被单独指定时才多写一行：跟随时不必复述同一句话。
    scope_lines = []
    for key, label in (("cache_mode_fulltext", "论文全文下载"), ("cache_mode_profile", "个人信息获取")):
        value = str(cache.get(key) or "")
        if value and value != mode:
            scope_lines.append(
                "- 分段口径：{}单独设为 {}（`--{}`），其余部分仍按总口径。".format(
                    label, MODE_LABEL.get(value, value), key.replace("_", "-")
                )
            )
    lines.extend(scope_lines)
    lines.append(
        "- 判定调用口径：{}（`--llm-mode`）。真调模型 {} 次，判定缓存命中 {} 次。".format(
            LLM_MODE_LABEL.get(llm_mode, llm_mode),
            cache.get("llm_live_calls", 0),
            cache.get("llm_cache_hits", 0),
        )
    )
    if mode == "cache-only":
        lines.append(
            "- 本轮按既有论文数据运行：没有再向检索接口发请求，所用元数据快照与原文都取自"
            "此前联网下载并落盘的部分，逐条的请求地址、下载时间与命中情况见 `cache_usage.json`。"
        )
    elif mode == "prefer-cache":
        lines.append(
            "- 本轮缓存优先：未过期的缓存不再联网，过期或没有的照常真发并回写；"
            "两类各多少条见 `cache_usage.json`。"
        )
    if llm_mode == "cache-only":
        lines.append(
            "- 本轮判定只读缓存：未命中的判定按“未核验”降级并计入覆盖统计，没有用模型现推。"
        )
    if cache.get("http_cache_misses"):
        lines.append(
            "- 仅用缓存模式下缺失的请求：{} 次，按“未核验/不可用”降级，未用任何替代数据填充。".format(
                cache["http_cache_misses"]
            )
        )
    return lines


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
    ecosystem: dict[str, Any] | None = None,
    ablation: dict[str, Any] | None = None,
) -> str:
    template = Path(template_path).read_text(encoding="utf-8")
    slots = {
        "TITLE": meta.get("title", "学者引用影响力调研报告"),
        "SCHOLAR": meta.get("scholar", ""),
        "DATE": meta.get("date", ""),
        "SUMMARY": build_summary(evidence, coverage),
        "REPRESENTATIVES": representatives_table(representatives),
        "SELECTION_RULE": selection_rule(coverage),
        "APPLICABILITY": applicability(meta, coverage),
        "REPRESENTATIVE_SECTIONS": representative_sections(
            representatives,
            evidence,
            sources,
            h_index_cutoff=int(coverage.get("highly_cited_cutoff") or 40),
        ),
        "MISJUDGMENT": misjudgment_analysis(evidence, eval_results),
        "EVALUATION": evaluation_section(eval_results),
        "EVIDENCE_TABLE": evidence_table(evidence),
        "BIBLIO_EVIDENCE": bibliography_table(evidence),
        "COVERAGE": coverage_table(coverage),
        "DECISIONS": decisions_table(decisions),
        "LIMITATIONS": limitations or runtime_limitations(evidence, coverage),
        "ECOSYSTEM": ecosystem_section(ecosystem),
        "ABLATION": ablation_section(ablation),
    }
    for key, value in slots.items():
        template = template.replace(f"{{{{{key}}}}}", value)
    return _coverage_marker(coverage) + "\n" + template


