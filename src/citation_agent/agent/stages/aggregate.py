"""Stage 4 聚合与落盘：只接证据列表，输出覆盖统计与报告。

接口：evidence + coverage → 写入文件，返回 issues 列表
修掉缺陷 5：limitations 文案删除"当前版本未实现精确页码回填"。
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from ...ingestion.budget import Budget
from ...ingestion.disambiguation import three_state_table
from ...judgment.policy import PolicyEngine, PolicyState
from ...report.publish import write_publications
from ...report.validate import validate_report
from ...schemas import (
    CitationSource,
    EvidenceItem,
    RepresentativePaper,
    ScholarProfile,
)
from ...utils.text import is_bibliography_evidence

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
    调用方只应传入正文引用语境：参考文献条目没有"用途/立场"，不参与聚合。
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
    """按支持单元（版本归一后的来源×代表作，取最强证据）统计，避免重复计数。"""
    groups: dict[str, list[EvidenceItem]] = {}
    for item in evidence:
        groups.setdefault(item.support_unit or item.evidence_id, []).append(item)

    by_unit: dict[str, EvidenceItem] = {}
    for unit, items in groups.items():
        best = max(
            items,
            key=lambda it: _rank(it.support_category or it.category),
        )
        by_unit[unit] = best

    coverage["judged"] = len(by_unit)
    # 关键词降级判出的正向不计入正向单元，单列出来，避免与 LLM 判定同权
    coverage["heuristic_judged"] = sum(
        1 for it in by_unit.values() if it.judge_method == "heuristic"
    )
    coverage["heuristic_positive"] = sum(
        1
        for it in by_unit.values()
        if _rank(it.support_category or it.category) >= 4 and it.judge_method == "heuristic"
    )
    coverage["positive"] = sum(
        1
        for it in by_unit.values()
        if _rank(it.support_category or it.category) >= 4 and it.judge_method != "heuristic"
    )
    coverage["data_reuse"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "data_reuse"
    )
    # 背景段里出现“excellent results”“排名第一”这类正面措辞的单元：单独计数，
    # 不并入正向影响力（那是泛泛评价），但报告要能看到它，避免把“没读出来”与
    # “读了但没有实质评价”混成一句“没有正面评价”。
    coverage["background_praise"] = sum(
        1
        for it in by_unit.values()
        if (it.support_category or it.category) == "background"
        and (getattr(it, "labels", {}) or {}).get("stance") == "positive"
    )
    coverage["unclear"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "unclear"
    )
    # 三类过滤项分开计数：报告里"背景/对比/负向 255"这种合并写法会被读成
    # "255 个负向引用"，实际上负向只占很小一部分，必须拆开写。
    coverage["background_units"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "background"
    )
    coverage["comparison_units"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "comparison"
    )
    coverage["negative_units"] = sum(
        1 for it in by_unit.values() if (it.support_category or it.category) == "negative"
    )
    coverage["background_negative"] = (
        len(by_unit)
        - coverage["positive"]
        - coverage["data_reuse"]
        - coverage["unclear"]
        - coverage["heuristic_positive"]
    )

    # 冲突单元单列计数：同一支持单元既有正向又有负向
    coverage["conflict_units"] = sum(
        1
        for items in groups.values()
        if any(_rank(it.category) >= 4 for it in items) and any(it.category == "negative" for it in items)
    )
    # 运行时局限所需计数
    coverage["unverified_identity"] = sum(
        1 for item in evidence if (item.identity or {}).get("relation") == "unverified"
    )
    coverage["approx_location"] = sum(1 for item in evidence if item.location.get("is_approx"))
    coverage["quote_failed"] = sum(1 for item in evidence if not item.quote_verified)
    # 判定质量与缓存 provenance：线上复跑时能看出短引截断、低置信、缓存复用的比例
    coverage["quote_incomplete"] = sum(1 for item in evidence if not item.quote_complete)
    coverage["low_confidence"] = sum(1 for item in evidence if item.low_confidence)
    coverage["judge_cached"] = sum(
        1 for item in evidence if item.judge_method in {"llm", "llm_fallback"} and item.judge_cached
    )
    coverage["judge_live"] = sum(
        1 for item in evidence if item.judge_method in {"llm", "llm_fallback"} and not item.judge_cached
    )


# 我们八类 → S2 三类意图（background / methodology / result）的对照。
# S2 的标签是独立第三方产物，用它交叉核验自己的判定，比自说自话更有说服力；
# negative / unclear 在 S2 侧没有对应标签，不参与比较。
_S2_INTENT_MAP = {
    "background": {"background"},
    "method_adopt": {"methodology"},
    "method_extend": {"methodology"},
    "data_reuse": {"methodology"},
    "comparison": {"result"},
    "result_positive": {"result"},
}


def intent_agreement(evidence: list[EvidenceItem]) -> dict[str, Any]:
    """统计与 S2 意图标签一致的比例（只比双方都有标签的条目）。

    一致的定义是交集非空：S2 一条引用可能同时标 methodology 与 result，
    我们取的是单一类别，用"命中其一"比较才不会把多标签条目误判成不一致。
    """
    detail = []
    compared = agree = 0
    for item in evidence:
        expected = _S2_INTENT_MAP.get(item.category)
        if not expected or not item.s2_intents:
            continue
        compared += 1
        hit = bool(expected & {i.lower() for i in item.s2_intents})
        agree += int(hit)
        detail.append(
            {
                "evidence_id": item.evidence_id,
                "category": item.category,
                "s2_intents": list(item.s2_intents),
                "agree": hit,
            }
        )
    return {
        "compared": compared,
        "agree": agree,
        "rate": round(agree / compared, 4) if compared else None,
        "note": "仅统计双方都有标签的条目；negative/unclear 无 S2 对应标签，不参与",
        "detail": detail,
    }


def identity_eminence(evidence: list[EvidenceItem], h_index_cutoff: int = 40) -> dict[str, int]:
    """按来源去重统计两类"高价值引用者"：正式头衔命中、h-index 高。

    头衔分两档，不能合成一个数字：
    - `titled_sources`：名单命中且机构在引用文献首页核对过（confirmed/人工确认），
      这才是"知名学者"的硬证据；
    - `titled_name_only`：名册命中但机构没核对上（名册无机构字段、或首页对不上），
      只能算“疑似”，报告里必须与上一档分栏，不能拿来撑结论。
    h-index 只在锚点 confidence ≥ medium 时采信（同名者指标不能跨人）。
    阈值走配置 `identity.highly_cited_h_index`：不同学科的量级差很多，
    写死在代码里会让"0"分不清是数据没抓到还是阈值太严。
    """
    titled: set[str] = set()
    titled_name_only: set[str] = set()
    titled_orcid: set[str] = set()
    highly_cited: set[str] = set()
    with_metrics: set[str] = set()
    with_id_anchor: set[str] = set()
    for item in evidence:
        identity = item.identity or {}
        relation = identity.get("relation", "unverified")
        if relation in {"individual_positive", "team_work", "team_member"}:
            if identity.get("titles"):
                match = str(identity.get("titles_match") or "")
                if match in {"confirmed", "confirmed_manual", "orcid_confirmed"}:
                    titled.add(item.source_id)
                    if match == "orcid_confirmed":
                        titled_orcid.add(item.source_id)
                elif match in {"name_only", "no_affiliation", "unconfirmed"}:
                    # unconfirmed 也要单列：机构对不上不等于没关系，但更不能当已确认
                    titled_name_only.add(item.source_id)
            metric_confidence = identity.get("metric_confidence")
            confidence_ok = (
                metric_confidence in {"high", "medium"}
                if metric_confidence is not None
                else identity.get("confidence") in {"high", "medium"}
            )
            if int(identity.get("h_index") or 0) >= h_index_cutoff and confidence_ok:
                highly_cited.add(item.source_id)
            if int(identity.get("h_index") or 0) > 0 and confidence_ok:
                with_metrics.add(item.source_id)
        # 身份锚点覆盖率：报告要能回答"多少篇的作者真的查到了人"
        anchor = str(identity.get("anchor") or "")
        if anchor.startswith("orcid:") or anchor == "openalex_id":
            with_id_anchor.add(item.source_id)
    return {
        "titled_sources": len(titled),
        "titled_name_only": len(titled_name_only),
        "titled_orcid_confirmed": len(titled_orcid),
        "highly_cited_sources": len(highly_cited),
        "identity_with_metrics": len(with_metrics),
        "identity_hard_anchor": len(with_id_anchor),
    }


def _quote_key(quote: str, keep: int = 80) -> str:
    """短引去重用的归一化键：空白与大小写不敏感，只取前 80 字符。

    同一句话在两处命中时，两边的短引可能一段长一段短（回查兜底会裁前缀），
    按前缀比才不会漏掉重复。
    """
    from ...utils.text import normalize_ws

    return normalize_ws(quote).casefold()[:keep]


def stage_aggregate(
    evidence: list[EvidenceItem],
    coverage: dict[str, int],
    *,
    record_fn: Any = None,
) -> None:
    """Stage 4 聚合：同 (来源, 代表作) 多处引用合并为支持单元 + 跨句一致性校验。

    只聚合正文引用语境；落在 References/Bibliography 的命中单列计数，
    既不进单元、也不进类别统计——那里只有书名条目，没有用途与立场可言。
    """
    in_text = [
        item
        for item in evidence
        if not is_bibliography_evidence(item.location.get("section_title"), item.quote)
    ]
    biblio = [item for item in evidence if is_bibliography_evidence(item.location.get("section_title"), item.quote)]

    # 同一句话既在正文命中、又在参考文献区命中（参考文献条目里常带着标题句，
    # 关键词会在两处各匹配一次）：附录里再列一遍属于重复计数，去掉参考文献那份。
    in_text_keys = {(item.source_id, _quote_key(item.quote)) for item in in_text}
    duplicated = [item for item in biblio if (item.source_id, _quote_key(item.quote)) in in_text_keys]
    if duplicated:
        drop_ids = {id(item) for item in duplicated}
        evidence[:] = [item for item in evidence if id(item) not in drop_ids]
        # 编号必须连续，否则报告校验与 evidence.json 会对不上
        for number, item in enumerate(evidence, start=1):
            item.evidence_id = f"E{number:03d}"
        biblio = [item for item in biblio if id(item) not in drop_ids]
        coverage["biblio_duplicates"] = len(duplicated)
        if record_fn:
            record_fn(
                trigger="正文与参考文献重复命中",
                observation=f"{len(duplicated)} 条证据的短引已作为正文语境计入",
                action="删除附录里的参考文献重复条目，编号重排",
                before=f"{coverage['in_bibliography']} 条参考文献条目",
                after=f"{len(biblio)} 条参考文献条目",
                phase="aggregate",
            )

    coverage["in_text_evidence"] = len(in_text)
    # 定位方式按证据重算一遍：locate 阶段是按"每个代表作一次"累加的，
    # 同一来源对上两个代表作会重复计数，和证据条数对不上。
    coverage["keyword_located"] = sum(
        1 for item in in_text if item.location.get("match_method") == "keyword"
    )
    coverage["author_year_located"] = sum(
        1 for item in in_text if item.location.get("match_method") == "keyword_author_year"
    )
    coverage["in_bibliography"] = len(biblio)
    coverage["bibliography_sources"] = len({item.source_id for item in biblio})
    # "只剩参考文献条目"的来源：正文一条语境都没定位到，只在参考文献里出现过。
    # 这个数字比"命中参考文献的来源数"更能说明覆盖缺口，单独给。
    coverage["biblio_only_sources"] = len(
        {item.source_id for item in biblio} - {item.source_id for item in in_text}
    )
    assign_support_units(in_text, record_fn=record_fn)
    tally_support_units(in_text, coverage)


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
    wall_limit = float(config.get("budget.max_wall_seconds") or 0)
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
            action="材料不足就停手：停止继续核查，仅用已获取材料出报告",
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
        # 就地过滤：rebind 会让调用方仍拿着旧列表，run_meta 的 evidence_count
        # 与 run22 的 coverage 就会比实际落盘多 1 条。
        evidence[:] = [e for e in evidence if e.evidence_id not in bad_ids]
        # 剔除后重排编号，保证 E01..E0n 连续；否则校验会因为跳号一直不过。
        for number, item in enumerate(evidence, start=1):
            item.evidence_id = f"E{number:03d}"
        if record_fn:
            record_fn(
                trigger="报告一致性校验失败",
                observation=(
                    f"短引未通过原文回查（{len(removed)} 条，来源 "
                    f"{'、'.join(sorted({e.source_id for e in removed}))}）"
                ),
                action=f"剔除 {len(removed)} 条无法回查的证据、重排编号后重渲染",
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
    template = Path(config.get("report.template", "src/citation_agent/report/render/template.md"))
    if not template.is_absolute():
        template = project_root / template
    report_text = write_publications(
        profile=profile,
        representatives=representatives,
        evidence=evidence,
        sources=sources,
        coverage=coverage,
        decisions=decision_log.records,
        config=config,
        template=template,
        output_dir=output_dir,
        project_root=project_root,
    )

    evidence_json = output_dir / "evidence.json"
    evidence_json.write_text(
        json.dumps([e.to_dict() for e in evidence], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    with open(output_dir / "evidence.csv", "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "evidence_id", "source_id", "target_paper_id", "category",
            "object", "function", "stance", "quote",
            "page", "paragraph", "section_title", "is_approx",
            "identity_relation", "identity_anchor", "identity_confidence",
            "titles", "verification_source", "link", "read_version", "quote_verified",
            "judge_method", "review_status", "citation_scope",
            "quote_complete", "low_confidence", "judge_cached", "judge_model", "prompt_version",
        ])
        for item in evidence:
            identity = item.identity or {}
            writer.writerow([
                item.evidence_id,
                item.source_id,
                item.target_paper_id,
                item.category,
                item.labels.get("object"),
                item.labels.get("function"),
                item.labels.get("stance"),
                item.quote,
                item.location.get("page"),
                item.location.get("paragraph"),
                item.location.get("section_title"),
                item.location.get("is_approx"),
                identity.get("relation", "unverified"),
                identity.get("anchor", "none"),
                identity.get("confidence", "none"),
                "、".join(str(t) for t in identity.get("titles") or []),
                item.verification_source,
                item.link,
                item.read_version,
                item.quote_verified,
                item.judge_method,
                item.review_status,
                "bibliography"
                if is_bibliography_evidence(item.location.get("section_title"), item.quote)
                else "in_text",
                item.quote_complete,
                item.low_confidence,
                item.judge_cached,
                item.judge_model,
                item.prompt_version,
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
        coverage=coverage,
    )
    (output_dir / "validation.json").write_text(
        json.dumps({"ok": not issues, "issues": issues}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return issues
