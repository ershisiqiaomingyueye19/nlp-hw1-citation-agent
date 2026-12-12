"""同名消歧：以标题集合为主键，输出确认 / 排除 / 待定三态。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..schemas import PaperRecord, ScholarProfile
from ..utils.text import normalize_title, title_similarity

CONFIRM_THRESHOLD = 3.0
EXCLUDE_THRESHOLD = 0.0


@dataclass
class CandidateDecision:
    paper: PaperRecord
    state: str  # confirmed / excluded / pending
    score: float
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "paper_id": self.paper.paper_id,
            "dedup_key": self.paper.dedup_key,
            "doi": self.paper.doi,
            "source_ids": self.paper.source_ids,
            "title": self.paper.title,
            "year": self.paper.year,
            "state": self.state,
            "score": round(self.score, 3),
            "reasons": self.reasons,
        }


def author_names(profile: ScholarProfile) -> set[str]:
    return {normalize_title(n) for n in [profile.name, *profile.name_variants] if n}


def score_candidate(
    profile: ScholarProfile, paper: PaperRecord, whitelist_titles: list[str]
) -> CandidateDecision:
    score = 0.0
    reasons: list[str] = []

    normalized = normalize_title(paper.title)
    whitelist = {normalize_title(t) for t in whitelist_titles if t}
    paper.is_whitelist = paper.is_whitelist or normalized in whitelist
    if paper.is_whitelist:
        score += 5.0
        reasons.append("题名命中核验清单、主页、DBLP 或 ORCID")
    elif any(title_similarity(paper.title, t) >= 0.9 for t in whitelist_titles):
        score += 4.0
        reasons.append("标题与白名单高度相似")

    names = author_names(profile)
    positions = [i for i, name in enumerate(paper.authors) if normalize_title(name) in names]
    if positions:
        score += 2.0
        reasons.append("作者姓名与目标学者一致")
        if len(positions) == 1:
            pos = positions[0]
            paper.author_position = (
                "first" if pos == 0 else "last" if pos == len(paper.authors) - 1 else "middle"
            )
    else:
        reasons.append("作者列表未命中目标姓名")

    orgs = [
        org
        for a in paper.author_details
        if normalize_title(a.get("name")) in names
        for org in a.get("institutions", [])
    ]
    affiliated = normalize_title(profile.affiliation) in {normalize_title(i) for i in orgs}
    if affiliated:
        score += 1.0
        reasons.append("同名作者本人署名机构匹配")

    known = {normalize_title(c) for c in profile.collaborators}
    peers = sorted({a for a in paper.authors if normalize_title(a) in known})
    overlap = len(peers)
    if overlap:
        score += min(1.5, 0.75 * overlap)
        reasons.append("合作者重叠 " + ", ".join(peers))
    if "DBLP" in paper.source_ids:
        score += 5.0
        reasons.append("DBLP 档案含核验 DOI，逐篇作者 PID 一致")

    # 缺年份（S2 未给出，year=0）不直接判负，避免误排除同名记录
    if not paper.year:
        reasons.append("缺少年份，不据年份排除（缺省不判负）")
    elif profile.year_from <= paper.year <= profile.year_to:
        score += 0.5
        reasons.append("发表年份落在调查区间")
    else:
        score -= 3.0
        reasons.append("发表年份在调查区间之外")

    anchored = paper.is_whitelist or "DBLP" in paper.source_ids or overlap >= 2 or (affiliated and overlap)
    if paper.year and not profile.year_from <= paper.year <= profile.year_to:
        state = "excluded"
    elif paper.year and len(positions) == 1 and anchored and score >= CONFIRM_THRESHOLD:
        state = "confirmed"
    elif score <= EXCLUDE_THRESHOLD and paper.authors and not positions:
        state = "excluded"
    else:
        state = "pending"
    return CandidateDecision(paper=paper, state=state, score=score, reasons=reasons)


def disambiguate(
    profile: ScholarProfile,
    papers: list[PaperRecord],
    llm_judge: Callable[[PaperRecord], bool | None] | None = None,
) -> list[CandidateDecision]:
    """对候选论文打分并给出三态。

    llm_judge 只允许裁 pending 的边界样本；返回 True/False/None（None 表示仍不确定）。
    描述不符时保持 pending，绝不自动确认。
    """
    decisions = [score_candidate(profile, p, profile.whitelist_titles) for p in papers]
    if llm_judge is not None:
        for decision in decisions:
            if decision.state != "pending" or not decision.paper.year:
                continue
            verdict = llm_judge(decision.paper)
            if verdict is True:
                decision.state = "confirmed"
                decision.reasons.append("LLM 边界裁定：同一人")
            elif verdict is False:
                decision.state = "excluded"
                decision.reasons.append("LLM 边界裁定：非同一人")
            else:
                decision.reasons.append("LLM 未能裁定，保留待定")
    return decisions


def three_state_table(decisions: list[CandidateDecision]) -> list[dict]:
    return [d.to_dict() for d in decisions]


def check_pending(client, profile, decisions, limit, record):
    """仅使用论文级 Crossref 署名 ORCID 排除同名，不能把库内混杂的作者 ID 当作证据。"""
    names = author_names(profile)
    pending = [d for d in decisions if d.state == "pending" and d.paper.doi]
    pending.sort(key=lambda d: (-d.paper.citation_count, d.paper.doi))
    pending = pending[:limit]
    for i in range(0, len(pending), 20):
        batch = pending[i : i + 20]
        if client.stopped:
            break
        filters = ",".join("doi:" + d.paper.doi for d in batch)
        data = client.get(
            "https://api.crossref.org/works", {"filter": filters, "select": "DOI,author", "rows": len(batch)}
        )
        items = ((data or {}).get("message") or {}).get("items", [])
        results = {x["DOI"].lower(): x.get("author", []) for x in items if x.get("DOI")}
        changed = []
        for d in batch:
            people = results.get(d.paper.doi, [])
            matches = [
                a for a in people if normalize_title(f"{a.get('given', '')} {a.get('family', '')}") in names
            ]
            orcids = {a["ORCID"].rsplit("/", 1)[-1] for a in matches if a.get("ORCID")}
            if len(matches) == 1 and orcids and profile.orcid:
                same = profile.orcid in orcids
                d.state = "confirmed" if same else "excluded"
                d.reasons.append(
                    "Crossref 同名作者 ORCID "
                    + ", ".join(sorted(orcids))
                    + (" 与目标一致" if same else " 与目标不符")
                )
                changed.append(f"{d.paper.doi} → {d.state}")
        record(
            trigger="归属证据不足",
            observation=f"待查 {len(batch)} 篇，Crossref 返回 {len(results)} 篇",
            action="逐 DOI 核对同名署名的 ORCID，缺证保留待定",
            before="pending",
            after="、".join(changed) or "无新增归属证据",
            phase="disambiguate",
        )
