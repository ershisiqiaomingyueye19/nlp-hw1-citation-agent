"""同名消歧：以标题集合为主键，输出确认 / 排除 / 待定三态。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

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
            "title": self.paper.title,
            "year": self.paper.year,
            "state": self.state,
            "score": round(self.score, 3),
            "reasons": self.reasons,
        }


def _author_name_hit(profile: ScholarProfile, paper: PaperRecord) -> bool:
    variants = {profile.name, *profile.name_variants}
    lowered = {v.lower() for v in variants if v}
    return any((author or "").lower() in lowered for author in paper.authors)


def _coauthor_overlap(profile: ScholarProfile, paper: PaperRecord) -> int:
    known = {c.lower() for c in profile.collaborators if c}
    return sum(1 for a in paper.authors if (a or "").lower() in known)


def score_candidate(
    profile: ScholarProfile, paper: PaperRecord, whitelist_titles: list[str]
) -> CandidateDecision:
    score = 0.0
    reasons: list[str] = []

    normalized = normalize_title(paper.title)
    whitelist = {normalize_title(t) for t in whitelist_titles if t}
    if paper.is_whitelist or normalized in whitelist:
        score += 5.0
        reasons.append("命中个人主页/白名单标题")
    elif any(title_similarity(paper.title, t) >= 0.9 for t in whitelist_titles):
        score += 4.0
        reasons.append("标题与白名单高度相似")

    if _author_name_hit(profile, paper):
        score += 2.0
        reasons.append("作者姓名与目标学者一致")
    else:
        reasons.append("作者列表未命中目标姓名")

    if profile.affiliation and any(
        profile.affiliation in (inst or "") for inst in paper.institutions
    ):
        score += 1.0
        reasons.append("机构匹配")

    overlap = _coauthor_overlap(profile, paper)
    if overlap:
        score += min(1.5, 0.75 * overlap)
        reasons.append(f"合作者重叠 {overlap} 人")

    # 缺年份（S2 未给出，year=0）不直接判负，避免误排除同名记录
    if not paper.year:
        reasons.append("缺少年份，不据年份排除（缺省不判负）")
    elif profile.year_from <= paper.year <= profile.year_to:
        score += 0.5
        reasons.append("发表年份落在调查区间")
    else:
        score -= 3.0
        reasons.append("发表年份在调查区间之外")

    if score >= CONFIRM_THRESHOLD:
        state = "confirmed"
    elif score <= EXCLUDE_THRESHOLD:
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
            if decision.state != "pending":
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
