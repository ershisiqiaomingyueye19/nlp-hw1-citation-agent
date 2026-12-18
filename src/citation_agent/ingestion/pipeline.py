"""真实元数据调查及 A → B 交接文件。"""

from __future__ import annotations

import csv
import hashlib
from collections import Counter

from ..utils.text import normalize_title
from .disambiguation import (
    author_names,
    bind_author_credit,
    check_pending,
    derive_collaborators,
    disambiguate,
    three_state_table,
)
from .discovery import discover, enrich, match_missing_counts
from .incoming import compare_recall
from .representative import cut_text, fill_features, select_across_sources
from .snapshots import save_json
from .sources import is_enabled, source_policy
from .versions import merge_papers


def prepare(client, profile, config, record, clarivate=None):
    options = config.get("collection", {})
    # 源开关在调用前解析一次并随 options 下传：discover/enrich/collect 都读同一份，
    # 避免"候选用了 6 个源、施引只用了 2 个"这种配置与行为不一致的错觉。
    policy = source_policy(config)
    options = {**options, "_sources": policy}
    start = options.get("citation_year_from", profile.year_from)
    end = options.get("citation_year_to", profile.year_to)
    if profile.year_from > profile.year_to or start > end:
        raise ValueError("起始年份不得晚于截止年份")
    if not 1 <= options.get("page_size", 100) <= 100 or options.get("max_pages", 20) < 1:
        raise ValueError("每页条数应在 1–100 之间，最大页数至少为 1")
    rows, listed = discover(client, profile, options, record, policy, clarivate=clarivate)

    names = author_names(profile)
    # 合作者集合由本次抓到的记录派生，不读配置里的人工名单；派生不出时留空，
    # 代表作确认退回到"题名/机构/ORCID"这些可核验证据上。
    aliases = (config.get("identity.affiliation_aliases") or {}).get(profile.affiliation, [])
    pool = merge_papers(rows)
    for paper in pool:
        paper.is_whitelist = normalize_title(paper.title) in listed
    derived = derive_collaborators(pool, names)
    record(
        trigger="合作者集合派生",
        observation=f"从本次 {len(rows)} 条发表记录派生 {len(derived)} 位高频合作者",
        action="结合目标署名、机构、题名和论文级 ORCID 核对同名候选",
        before="配置内人工合作者名单",
        after="运行时派生合作者集合" + ("（" + "、".join(derived[:10]) + "）" if derived else "（本次为空）"),
        phase="disambiguate",
    )

    def classify(items):
        papers = merge_papers(items)
        for p in papers:
            p.is_whitelist = normalize_title(p.title) in listed
            fill_features(p, options)
        # 主题门只在配置了 focus_terms 时有意义；换学者不填关键词就不硬套。
        return disambiguate(
            profile, papers, collaborators=derived, topic_gate=bool(options.get("focus_terms")),
            affiliation_aliases=tuple(aliases),
        )

    preliminary = classify(rows)
    candidates = [d.paper for d in preliminary if d.state == "confirmed" or d.score > 2.5]
    if client.enrichment_plan == "topic_gate" and options.get("focus_terms"):
        # 保留旧快照实际请求的 DOI 批次；前后两次消歧均按新版作品证据判断。
        before = len(candidates)
        candidates = [p for p in candidates if p.is_whitelist or p.focus_match]
        record(
            trigger="重放旧版 DOI 补查计划",
            observation="原始快照按研究主题与清单限制补查范围",
            action="仅还原批量补查请求，全部候选按现行规则重新消歧",
            before=f"候选 {before} 篇",
            after=f"原补查范围 {len(candidates)} 篇",
            phase="resolve",
        )
    extra = enrich(client, candidates, options, policy)
    rows.extend(p for p in extra if profile.year_from <= p.year <= profile.year_to)
    decisions = classify(rows)
    checks = options.get("crossref_checks", 10) if is_enabled(policy, "crossref") else 0
    check_pending(client, profile, decisions, checks, record)
    confirmed = [d.paper for d in decisions if d.state == "confirmed"]
    match_missing_counts(client, confirmed, profile, options.get("title_lookups", 10), record, policy)
    # 上面两步可能给论文补进新的 authorship 明细，署名信息要在排序前统一重算一次。
    bind_author_credit(profile, confirmed)
    reps, audit = select_across_sources(confirmed, config)
    record(
        trigger="代表作稳定性核验",
        observation=f"确认 {len(confirmed)} 篇，各库计数可用 {audit['scored']}",
        action=(
            f"分库重排，按「{audit['cutoff_label']}」核对 {len(audit['weights'])} 个场景，"
            f"稳定率须达到 {audit['stability_threshold']}"
        ),
        before=f"候选 {len(decisions)} 篇",
        after=f"稳定入选 {len(audit['selected'])} 篇",
        phase="select",
    )
    return decisions, reps, audit


def _review_sheet(out, decisions):
    path = out / "review_sample.csv"
    # 人工复核结果与程序原始输出分开，重跑不覆盖同学已经填写的表。
    if path.exists():
        path = out / "review_sample.generated.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["论文", "年份", "统一键", "系统判定", "判定依据", "来源", "独立复核", "修正理由"])
        for d in sorted(decisions, key=lambda d: hashlib.sha256(d.paper.dedup_key.encode()).digest())[:20]:
            p = d.paper
            links = [loc["landing_page_url"] for loc in p.locations if loc.get("landing_page_url")]
            w.writerow(
                [
                    p.title,
                    p.year,
                    p.dedup_key,
                    d.state,
                    " / ".join(d.reasons),
                    "\n".join(dict.fromkeys(links)),
                    "",
                    "",
                ]
            )


def write_collection(out, profile, config, client, decisions, reps, audit, pairs, coverage, record):
    options = config.get("collection", {})
    policy = source_policy(config)
    recall = compare_recall(client, pairs, options, profile, policy)
    if client.stopped:
        record(
            trigger="采集预算耗尽",
            observation=client.stopped,
            action="停止新请求，保留已采集的页面和失败记录",
            before="继续采集",
            after="覆盖受限",
            phase="stop",
        )
    failures = [r for r in client.manifest.values() if r.get("error")]
    for trace in client.traces:
        if trace["stop"] != "end":
            record(
                trigger="查询未能翻至末页",
                observation=f"{trace['source']} {trace['query']} {trace['stop']}",
                action="保留已获取的结果与停止页",
                before="继续翻页",
                after="覆盖受限",
                phase="collect",
            )
    selected = [r for r in reps if r.selected]
    handoff = [
        {"target": target.to_dict(), "sources": [s.to_dict() for s in sources]} for target, sources in pairs
    ]
    matched = sum(len(x.get("matched", [])) for x in recall)
    total = sum(len(x.get("baseline_dois", [])) for x in recall)
    summary = {
        "scholar": profile.name,
        "publication_years": [profile.year_from, profile.year_to],
        "citation_years": [
            options.get("citation_year_from", profile.year_from),
            options.get("citation_year_to", profile.year_to),
        ],
        "candidate_years": dict(sorted(Counter(d.paper.year for d in decisions).items())),
        "confirmed_years": dict(
            sorted(Counter(d.paper.year for d in decisions if d.state == "confirmed").items())
        ),
        "candidates": len(decisions),
        "states": dict(Counter(d.state for d in decisions)),
        "selected": [r.paper.title for r in selected],
        "raw": coverage["candidate_total"],
        "pairs": coverage["after_dedup"],
        "unique_sources": coverage["unique_sources"],
        "reference_matched": matched,
        "reference_total": total,
        "relative_recall": matched / total if total else None,
        "targets_with_reference": sum(bool(x.get("baseline_dois")) for x in recall),
        "incomplete_queries": [t["query"] + "/" + t["source"] for t in client.traces if t["stop"] != "end"],
        "failed_queries": len(failures),
        "budget_stop": client.stopped,
        "network_calls": client.network_calls,
        "replay": client.replay,
        "enrichment_plan": client.enrichment_plan,
        "sources": policy,
        "budget": client.budget.snapshot(),
    }
    save_json(
        out / "scope.json",
        {
            **summary,
            "profile": profile.to_dict(),
            "options": options,
            "targets": client.scope,
            "pagination": client.traces,
            "failures": failures,
        },
    )
    save_json(out / "disambiguation.json", three_state_table(decisions))
    save_json(out / "whitelist.json", [d.paper.to_dict() for d in decisions if d.state == "confirmed"])
    save_json(out / "ranking.json", audit)
    save_json(out / "representatives.json", [r.to_dict() for r in selected])
    # 只落选中的几篇，事后无法回答"第 4 名差在哪、为什么没过稳定率门槛"。
    # 这里把完整排名（含 selected 标记、名次与未入选原因）单独落一份，供复核与报告引用。
    base_band = {
        key for keys in (audit.get("base_band") or {}).values() for key in keys
    }
    diag = audit.get("band_diag") or {}
    save_json(
        out / "representative_ranking.json",
        {
            "cutoff": audit.get("cutoff"),
            "cutoff_label": audit.get("cutoff_label"),
            "band_diag": diag,
            "stability_threshold": audit.get("stability_threshold"),
            "citations_mode": audit.get("citations_mode"),
            "ranking": [
                {
                    "rank": i + 1,
                    "selected": r.selected,
                    "stability": r.stability,
                    "score": r.score,
                    "sources_scored": (audit.get("sources_scored") or {}).get(r.paper.dedup_key, 0),
                    **{
                        k: r.paper.to_dict().get(k)
                        for k in ("paper_id", "title", "year", "venue", "doi", "citation_count")
                    },
                    "why": (
                        f"入选：在「{audit.get('cutoff_label')}」口径内（{cut_text(diag)}），"
                        f"且 {int(r.stability * 100)}% 的扰动场景仍满足同一口径"
                        if r.selected
                        else (
                            f"落选：稳定率 {r.stability} 低于门槛 {audit.get('stability_threshold')}"
                            if r.paper.dedup_key in base_band
                            else f"落选：不在「{audit.get('cutoff_label')}」口径内（{cut_text(diag)}）"
                        )
                    ),
                    "stability_basis": (
                        "仅 1 个库收录，稳定率只按该库算"
                        if (audit.get("sources_scored") or {}).get(r.paper.dedup_key, 0) == 1
                        else "两个库共同评分"
                    ),
                }
                for i, r in enumerate(reps)
            ],
        },
    )
    save_json(out / "citing_papers.json", handoff)
    save_json(out / "recall.json", recall)
    save_json(out / "source_snapshot.json", list(client.manifest.values()))
    with (out / "ranking.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "论文",
                "年份",
                "作者位次",
                "通讯",
                "会议项",
                "方向项",
                "综述",
                "OA 被引",
                "S2 被引",
                "基准分",
                "稳定率",
                "是否入选",
            ]
        )
        for r in reps:
            p = r.paper
            w.writerow(
                [
                    p.title,
                    p.year,
                    p.author_position,
                    p.is_corresponding,
                    p.venue_tier,
                    p.focus_match,
                    p.is_review,
                    p.citation_counts.get("OA", ""),
                    p.citation_counts.get("S2", ""),
                    r.score,
                    r.stability,
                    r.selected,
                ]
            )
    with (out / "handoff.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "代表作",
                "代表作键",
                "施引论文",
                "年份",
                "作者",
                "施引论文键",
                "来源ID",
                "关系来源",
                "DOI",
                "文献链接",
                "S2 PDF",
                "OA PDF",
                "arXiv",
                "所读版本",
            ]
        )
        for target, sources in pairs:
            for s in sources:
                w.writerow(
                    [
                        target.title,
                        target.dedup_key,
                        s.title,
                        s.year,
                        ", ".join(s.authors),
                        s.dedup_key,
                        s.source_id,
                        "+".join(s.observed_in),
                        s.doi,
                        s.url,
                        s.open_access_pdf,
                        s.best_oa_location,
                        s.arxiv_url,
                        s.read_version,
                    ]
                )
    _review_sheet(out, decisions)
    return summary
