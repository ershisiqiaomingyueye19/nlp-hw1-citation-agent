"""同名消歧：结合署名与逐篇归属证据，输出确认 / 排除 / 待定三态。"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..schemas import PaperRecord, ScholarProfile
from ..utils.text import normalize_title, title_similarity_at_least

CONFIRM_THRESHOLD = 3.0
EXCLUDE_THRESHOLD = 0.0


@dataclass
class CandidateDecision:
    paper: PaperRecord
    state: str  # confirmed / excluded / pending
    score: float
    reasons: list[str] = field(default_factory=list)
    # Crossref 逐 DOI 核对署名 ORCID 的结果（运行时证据，取代人工合作者先验）
    orcid_confirmed: bool = False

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
            "orcid_confirmed": self.orcid_confirmed,
        }


def author_names(profile: ScholarProfile) -> set[str]:
    return {normalize_title(n) for n in [profile.name, *profile.name_variants] if n}


def derive_collaborators(
    papers: list[PaperRecord], names: set[str], min_shared: int = 3
) -> list[str]:
    """从本次抓到的候选记录里算出合作者集合（运行时派生，不读配置里的名单）。

    只统计"与目标学者同篇出现 >= min_shared 次"的作者：一篇的合作者只是巧合，
    多篇反复出现才说明是同一课题组。返回原始署名词形，便于写进决策日志披露。
    """
    # 只用"来源本身可核验"的记录派生：ORCID / DBLP / 主页清单里出现的论文是确定属于她的；
    # OpenAlex 作者档案会混入同名的其他领域论文，拿它派生合作者会把同名混淆再扩散一圈。
    precise = [
        p
        for p in papers
        if p.is_whitelist or {"ORCID", "DBLP"} & set(p.source_ids or [])
    ]
    pool = precise if precise else papers
    counts: dict[str, int] = {}
    spellings: dict[str, str] = {}
    for paper in pool:
        authors = {normalize_title(a): a for a in paper.authors if a}
        if not (set(authors) & names):
            continue
        for key, raw in authors.items():
            if key in names:
                continue
            counts[key] = counts.get(key, 0) + 1
            spellings.setdefault(key, raw)
    return [spellings[key] for key, count in counts.items() if count >= min_shared]


def bind_author_credit(profile: ScholarProfile, papers: list[PaperRecord]) -> None:
    """按最终的作者列表与 authorship 明细，重算位次与通讯标记。

    合并后的论文对象可能在打分之后又被补充了 OpenAlex 的 authorship 明细
    （`match_missing_counts` 会按题名回查），此时 is_corresponding 还是旧值、
    甚至整篇都拿不到通讯标记。所以排序前用这一遍统一重算，保证"看到的署名信息"
    与"参与打分的署名信息"是同一份。
    """
    names = author_names(profile)
    for paper in papers:
        positions = [i for i, name in enumerate(paper.authors) if normalize_title(name) in names]
        if len(positions) != 1:
            continue
        pos = positions[0]
        paper.author_position = (
            "first" if pos == 0 else "last" if pos == len(paper.authors) - 1 else "middle"
        )
        matched = [a for a in paper.author_details if normalize_title(a.get("name", "")) in names]
        paper.is_corresponding = any(bool(a.get("corresponding")) for a in matched)


def score_candidate(
    profile: ScholarProfile,
    paper: PaperRecord,
    whitelist_titles: list[str],
    collaborators: list[str] | None = None,
    orcid_confirmed: bool = False,
    topic_gate: bool = True,
    affiliation_aliases: tuple[str, ...] = (),
) -> CandidateDecision:
    score = 0.0
    reasons: list[str] = []

    normalized = normalize_title(paper.title)
    whitelist = {normalize_title(t) for t in whitelist_titles if t}
    paper.is_whitelist = paper.is_whitelist or normalized in whitelist
    if paper.is_whitelist:
        score += 5.0
        reasons.append("题名命中核验清单、主页或 DBLP")
    elif any(title_similarity_at_least(paper.title, t, 0.9) for t in whitelist_titles):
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
            # 通讯作者标记只来自数据源（OpenAlex is_corresponding），不在这里推断。
            # 合并后的 author_details 会保留两个库各一份作者列表（顺序、下标都不对齐），
            # 所以按姓名匹配所有同名的 authorship，任一标了 corresponding 即算通讯。
            matched = [
                a for a in paper.author_details if normalize_title(a.get("name", "")) in names
            ]
            paper.is_corresponding = any(bool(a.get("corresponding")) for a in matched)
    else:
        reasons.append("作者列表未命中目标姓名")

    orgs = [
        org
        for a in paper.author_details
        if normalize_title(a.get("name")) in names
        for org in a.get("institutions", [])
    ]
    accepted_orgs = {normalize_title(org) for org in (profile.affiliation, *affiliation_aliases) if org}
    affiliated = bool(accepted_orgs.intersection(normalize_title(i) for i in orgs if i))
    if affiliated:
        score += 1.0
        reasons.append("同名作者本人署名机构匹配")

    # 合作者只作弱证据：默认用本次抓取记录里派生出来的集合（见 derive_collaborators），
    # 配置里的 collaborators 保持为空，避免"人工先验决定代表作确认"。
    known = {normalize_title(c) for c in (profile.collaborators if collaborators is None else collaborators)}
    peers = sorted({a for a in paper.authors if normalize_title(a) in known})
    overlap = len(peers)
    if overlap:
        score += min(1.5, 0.75 * overlap)
        reasons.append("合作者重叠 " + ", ".join(peers))
    # ORCID 作品号来自目标档案。是否有唯一目标署名、是否在年限内仍由下方统一判断。
    orcid_work = any(paper.source_ids.get("ORCID", []))
    if orcid_work:
        score += 5.0
        reasons.append("目标 ORCID 档案收录该作品（作品号匹配）")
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

    if orcid_confirmed:
        score += 3.0
        reasons.append("Crossref 该 DOI 的署名 ORCID 与目标学者一致")
    # 主题门：题名与研究主题词完全不沾边，且没有任何可核验归属证据时，不许凭姓名定格确认。
    # 这条挡的是同名混淆（实测 OpenAlex 作者档案里混进运筹、医学论文），不是收紧研究口径。
    # 主题门只在配置了研究主题词时启用：没有主题词就无法判断"是否跑题"，
    # 强行套用会把换学者的候选全部压成待定。
    off_topic = (
        topic_gate
        and not paper.is_whitelist
        and not orcid_work
        and not orcid_confirmed
        and not paper.focus_match
    )
    if off_topic:
        score = min(score, 1.0)
        reasons.append("题名不含研究主题词，且无 ORCID/清单证据（暂不确认）")
    anchored = (
        paper.is_whitelist
        or "DBLP" in paper.source_ids
        or orcid_work
        or orcid_confirmed
        or overlap >= 2
        or (affiliated and overlap)
    )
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
    collaborators: list[str] | None = None,
    topic_gate: bool = True,
    affiliation_aliases: tuple[str, ...] = (),
) -> list[CandidateDecision]:
    """对候选论文打分并给出三态。

    llm_judge 只允许裁 pending 的边界样本；返回 True/False/None（None 表示仍不确定）。
    `topic_gate=False` 用于没配置研究主题词的学者：此时没有依据判断跑题，
    不启用"题名不含主题词就压分"的挡板。
    """
    decisions = [
        score_candidate(
            profile, p, profile.whitelist_titles, collaborators,
            topic_gate=topic_gate, affiliation_aliases=affiliation_aliases,
        )
        for p in papers
    ]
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


def check_pending(client, profile, decisions, limit, record, include_scored: bool = True):
    """仅使用论文级 Crossref 署名 ORCID 排除同名，不能把库内混杂的作者 ID 当作证据。

    `include_scored=True` 时对"已按分数倾向确认/待定"的候选也做一次 DOI 级 ORCID 核对：
    这是纯运行时的归属证据，不依赖任何人工名单，因此可以替代此前的合作者先验。
    """
    names = author_names(profile)
    states = {"pending", "confirmed"} if include_scored else {"pending"}
    pending = [d for d in decisions if d.state in states and d.paper.doi]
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
        states_before = [d.state for d in batch]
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
                d.orcid_confirmed = same
                changed.append(f"{d.paper.doi} → {d.state}")
        record(
            trigger="论文级署名复核",
            observation=f"待查 {len(batch)} 篇，Crossref 返回 {len(results)} 篇",
            action="逐 DOI 核对同名署名的 ORCID，缺证维持原判定",
            before=f"待定 {states_before.count('pending')} 篇，已确认 {states_before.count('confirmed')} 篇",
            after="、".join(changed) or "无新增归属证据",
            phase="disambiguate",
        )
