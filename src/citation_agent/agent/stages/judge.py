"""Stage 3 判定：接引用点返回证据。

接口：(source, target, point, document) → EvidenceItem
修掉缺陷 3：身份核验单次调用，不再连续调两次。
"""

from __future__ import annotations

from typing import Any

from ...fulltext.context import build_context
from ...judgment.classifier import classify
from ...judgment.identity import verify_identity
from ...schemas import EvidenceItem, CitationPoint, CitationSource, PaperRecord, new_evidence_id


def _verify_identity_cached(
    source: CitationSource,
    *,
    offline: bool,
    openalex: Any,
) -> Any:
    """身份核验：有 OpenAlex 时查第一作者的 ORCID/机构作为锚点。

    单次调用，结果由调用方缓存，避免每条证据两次 HTTP。
    """
    name = source.authors[0] if source.authors else ""
    sources: dict[str, dict[str, str]] = {}
    if not offline and openalex is not None:
        try:
            author = openalex.lookup_author(name)
            sources["openalex"] = {
                "name": author.get("display_name", name),
                "orcid": author.get("orcid", ""),
                "affiliation": author.get("affiliation", ""),
            }
        except Exception:  # 作者查询失败不阻塞判定，身份降级为未核验
            pass
    return verify_identity(name=name, citer_authors=source.authors, author_sources=sources)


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
    identity_result: Any = None,
    record_fn: Any = None,
) -> EvidenceItem:
    """对单个引用语境做三维判定，带 unclear 扩窗回退。每处引用各记一条证据。

    identity_result：由调用方按 source 缓存的身份核验结果，避免每条证据两次 HTTP。
    若未提供则内部调用一次（但仍建议调用方缓存）。
    """
    level: int | str = config.get("judgment.default_window", 1) if config else 1
    bundle = build_context(document, point, level)
    judgment = classify(bundle, llm, verify_text=document_text)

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
        judgment = classify(bundle, llm, verify_text=document_text)

    # 身份核验：单次调用（缺陷 3 修复）
    if identity_result is None:
        identity_result = _verify_identity_cached(
            source, offline=offline, openalex=openalex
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
    )
