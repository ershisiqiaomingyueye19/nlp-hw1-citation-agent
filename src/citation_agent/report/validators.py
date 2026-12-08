"""报告一致性校验：编号存在、短引可回查、正向类别在白名单内。"""

from __future__ import annotations

import re

from ..schemas import EvidenceItem
from ..judgment.classifier import CATEGORIES, POSITIVE_CATEGORIES

_EVIDENCE_ID = re.compile(r"\bE\d{2,}\b")


def validate_report(
    report_text: str,
    evidence: list[EvidenceItem],
    quote_verified: dict[str, bool] | None = None,
) -> list[str]:
    issues: list[str] = []
    index = {item.evidence_id: item for item in evidence}

    for evidence_id in sorted(set(_EVIDENCE_ID.findall(report_text))):
        if evidence_id not in index:
            issues.append(f"报告引用了不存在的证据编号: {evidence_id}")

    seen: set[str] = set()
    for item in evidence:
        if item.evidence_id in seen:
            issues.append(f"证据编号重复: {item.evidence_id}")
        seen.add(item.evidence_id)

        if item.category not in CATEGORIES:
            issues.append(f"{item.evidence_id} 的类别不在白名单: {item.category}")

        verified = item.quote_verified if quote_verified is None else quote_verified.get(item.evidence_id, False)
        if not verified:
            issues.append(f"{item.evidence_id} 的短引未通过原文回查")

        if item.category in POSITIVE_CATEGORIES:
            labels = item.labels
            if labels.get("stance") == "negative":
                issues.append(f"{item.evidence_id} 立场为 negative 却计入正向")
            if item.category != "result_positive":
                if labels.get("object") != "method":
                    issues.append(f"{item.evidence_id} 计入正向但对象不是 method")
                if labels.get("function") not in {"use", "extend"}:
                    issues.append(f"{item.evidence_id} 计入正向但功能不是 use/extend")
            elif labels.get("object") == "none":
                issues.append(f"{item.evidence_id} 以正面评价计入正向但对象为 none")

    return issues
