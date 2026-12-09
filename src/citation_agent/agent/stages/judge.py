"""Stage 3 判定：接引用点返回证据。

接口：(source, target, point, document) → EvidenceItem
修掉缺陷 3：身份核验单次调用，不再连续调两次。
"""

from __future__ import annotations

from typing import Any, Callable

from ...fulltext.context import build_context
from ...ingestion.budget import BudgetExceeded
from ...judgment.classifier import classify
from ...judgment.identity import ExternalAuthor, IdentityResult, verify_identity
from ...judgment.review import apply_review
from ...schemas import EvidenceItem, CitationPoint, CitationSource, PaperRecord, new_evidence_id

_RELATION_RANK = {"individual_positive": 3, "coauthor_only": 3, "team_work": 2, "unverified": 0}


def _online_externals(name: str, s2: Any, openalex: Any) -> list[ExternalAuthor]:
    """在线作者档案：S2 优先（ORCID 覆盖更高），缺 ORCID/机构时再问 OpenAlex。

    BudgetExceeded 必须向上抛，不能被当作“查询失败”吞掉。
    """
    externals: list[ExternalAuthor] = []
    if s2 is not None:
        try:
            record = s2.lookup_author(name)
            externals.append(
                ExternalAuthor(
                    source="s2",
                    display_name=record.get("display_name", name),
                    affiliation=record.get("affiliation", ""),
                    orcid=record.get("orcid", ""),
                    paper_count=int(record.get("paper_count", 0)),
                )
            )
        except BudgetExceeded:
            raise
        except Exception:
            pass
    if openalex is not None and not any(ext.orcid or ext.affiliation for ext in externals):
        try:
            record = openalex.lookup_author(name)
            externals.append(
                ExternalAuthor(
                    source="openalex",
                    display_name=record.get("display_name", name),
                    affiliation=record.get("affiliation", ""),
                    orcid=record.get("orcid", ""),
                    paper_count=int(record.get("paper_count", 0)),
                )
            )
        except BudgetExceeded:
            raise
        except Exception:
            pass
    return externals


def _verify_identity_cached(
    source: CitationSource,
    *,
    offline: bool,
    openalex: Any,
    s2: Any = None,
    target_scholar: str = "",
    target_authors: list[str] | None = None,
    target_affiliation: str = "",
    external_lookup: Callable[[str], list[ExternalAuthor]] | None = None,
    registry: dict[str, list[dict[str, str]]] | None = None,
) -> IdentityResult:
    """身份核验：第一作者 + 末位作者都查，取锚点最强的一条。

    末位作者通常是 PI/院士，只看 authors[0] 会直接漏掉。
    """
    if not source.authors:
        return verify_identity("", [], target_scholar=target_scholar)

    candidates = [source.authors[0]]
    if len(source.authors) > 1 and source.authors[-1] != source.authors[0]:
        candidates.append(source.authors[-1])

    best: IdentityResult | None = None
    for name in candidates:
        externals = list(external_lookup(name)) if external_lookup else []
        if not externals and not offline:
            externals = _online_externals(name, s2, openalex)
        result = verify_identity(
            name=name,
            citer_authors=source.authors,
            target_scholar=target_scholar,
            target_authors=target_authors,
            target_affiliation=target_affiliation,
            externals=externals,
            registry=registry,
        )
        if best is None or _RELATION_RANK.get(result.relation, 0) > _RELATION_RANK.get(best.relation, 0):
            best = result
    return best or verify_identity("", [], target_scholar=target_scholar)


def stage_judge_point(
    source: CitationSource,
    target: PaperRecord,
    point: CitationPoint,
    document: Any,
    document_text: str,
    *,
    evidence_index: int,
    llm: Any,
    policy: Any,
    config: Any,
    offline: bool = False,
    openalex: Any = None,
    s2: Any = None,
    target_scholar: str = "",
    target_authors: list[str] | None = None,
    target_affiliation: str = "",
    external_lookup: Callable[[str], list[ExternalAuthor]] | None = None,
    registry: dict[str, list[dict[str, str]]] | None = None,
    identity_result: Any = None,
    record_fn: Any = None,
) -> EvidenceItem:
    """对单个引用语境做三维判定，带 unclear 扩窗回退与四类证据复核。

    identity_result：由调用方按 source 缓存的身份核验结果，避免每条证据两次 HTTP。
    """
    vote_samples = int(config.get("judgment.vote_samples", 1)) if config else 1
    level: int | str = config.get("judgment.default_window", 1) if config else 1
    bundle = build_context(document, point, level)
    judgment = classify(bundle, llm, verify_text=document_text, vote_samples=vote_samples)

    while judgment.category == "unclear":
        next_level = policy.next_window(level) if policy else None
        if next_level is None:
            break
        if record_fn:
            record_fn(
                trigger="判定为 unclear",
                observation=f"{source.source_id} 在窗口 {level} 下证据不足（{judgment.reason}）",
                action=f"扩展上下文窗口到 {next_level}",
                before="unclear",
                after="重新判定",
                phase="judge",
            )
        level = next_level
        bundle = build_context(document, point, level)
        judgment = classify(bundle, llm, verify_text=document_text, vote_samples=vote_samples)

    judgment = apply_review(
        judgment,
        bundle,
        llm,
        source_id=source.source_id,
        record_fn=record_fn,
    )

    # 身份核验：单次调用（缺陷 3 修复）
    if identity_result is None:
        identity_result = _verify_identity_cached(
            source,
            offline=offline,
            openalex=openalex,
            s2=s2,
            target_scholar=target_scholar,
            target_authors=target_authors,
            target_affiliation=target_affiliation,
            external_lookup=external_lookup,
            registry=registry,
        )

    return EvidenceItem(
        evidence_id=new_evidence_id(evidence_index),
        source_id=source.source_id,
        target_paper_id=target.paper_id,
        read_version=source.read_version,
        location={
            "page": point.page,
            "paragraph": point.paragraph,
            "char_start": point.char_start,
            "char_end": point.char_end,
            "section_title": point.section_title,
            "is_approx": point.is_approx,
        },
        quote=judgment.quote,
        labels=judgment.labels,
        category=judgment.category,
        identity=identity_result.to_dict(),
        verification_source=";".join(identity_result.sources),
        link=source.url,
        status="judged",
        quote_verified=judgment.quote_verified,
        note=f"{judgment.source}: {judgment.reason}",
        judge_method=judgment.source,
        review_status=str(judgment.extra.get("review_status", "not_run")),
    )
