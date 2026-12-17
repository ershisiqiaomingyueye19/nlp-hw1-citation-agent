"""报告一致性校验：编号存在、短引可回查、正向类别在白名单内。"""

from __future__ import annotations

import re

from ..judgment.classifier import CATEGORIES, POSITIVE_CATEGORIES
from ..schemas import EvidenceItem

_EVIDENCE_ID = re.compile(r"\bE\d{2,}\b")
_COVERAGE_MARKER = re.compile(r"<!--\s*coverage:\s*(.*?)\s*-->", re.S)


def validate_coverage(coverage: dict[str, int]) -> list[str]:
    """覆盖统计内部一致性：四类支持单元之和必须等于支持单元总数。"""
    issues: list[str] = []
    parts = ("positive", "data_reuse", "background_negative", "unclear", "heuristic_positive")
    total = sum(int(coverage.get(key, 0)) for key in parts)
    judged = int(coverage.get("judged", 0))
    if total != judged:
        issues.append(f"覆盖统计不一致：四类之和 {total} != 支持单元数 {judged}")
    if judged < 0 or int(coverage.get("no_fulltext", 0)) < 0:
        issues.append("覆盖统计出现负数")
    return issues


def _parse_coverage_marker(report_text: str) -> dict[str, str] | None:
    match = _COVERAGE_MARKER.search(report_text)
    if not match:
        return None
    pairs: dict[str, str] = {}
    for part in match.group(1).split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            pairs[key.strip()] = value.strip()
    return pairs


def validate_report(
    report_text: str,
    evidence: list[EvidenceItem],
    quote_verified: dict[str, bool] | None = None,
    coverage: dict[str, int] | None = None,
) -> list[str]:
    issues: list[str] = []
    index = {item.evidence_id: item for item in evidence}

    # 决策记录（| D01 | ... |）里会写到被剔除证据的编号，那不是正文引用，
    # 扫编号前先删掉这些行，否则"剔除 E43 后重渲染"会把校验自己顶回去。
    scan_text = re.sub(r"(?m)^\|\s*D\d+\s*\|.*$", "", report_text)

    for evidence_id in sorted(set(_EVIDENCE_ID.findall(scan_text))):
        if evidence_id not in index:
            issues.append(f"报告引用了不存在的证据编号: {evidence_id}")

    # 编号连续性：E001..E0nn 不允许跳号（判定异常曾导致 E01→E03）。
    # 按数值比，不按字符串比：历史上 E01…E102 的字典序会把 E100 排到 E10 后面，
    # 于是 100 条以上的运行会被误判成"不连续"。
    expected = [f"E{number:03d}" for number in range(1, len(index) + 1)]
    actual_numbers = sorted(int(key[1:]) for key in index if key[1:].isdigit())
    if actual_numbers != list(range(1, len(index) + 1)):
        issues.append(f"证据编号不连续: {sorted(index)} != {expected}")

    # 正文/附录双向核对：逐篇正文出现的编号集合必须等于附录证据总表。
    # 参考文献条目例外：它们只出现在附录（正文引用语境里没有它们的位置），
    # 所以“附录有但正文未出现”只对正文证据成立。
    anchor = scan_text.find("证据总表（附录）")
    if anchor != -1:
        from ..utils.text import is_bibliography_evidence

        biblio_ids = {
            item.evidence_id
            for item in evidence
            if is_bibliography_evidence(item.location.get("section_title"), item.quote)
        }
        body_ids = set(_EVIDENCE_ID.findall(scan_text[:anchor]))
        appendix_ids = set(_EVIDENCE_ID.findall(scan_text[anchor:]))
        if body_ids != appendix_ids:
            missing_in_body = sorted(appendix_ids - body_ids - biblio_ids)
            missing_in_appendix = sorted(body_ids - appendix_ids)
            if missing_in_body:
                issues.append(f"附录有但正文未出现: {', '.join(missing_in_body)}")
            if missing_in_appendix:
                issues.append(f"正文有但附录未出现: {', '.join(missing_in_appendix)}")
        if appendix_ids != set(index):
            issues.append("附录编号集合与 evidence.json 不一致")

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

    if coverage is not None:
        issues.extend(validate_coverage(coverage))
        marker = _parse_coverage_marker(report_text)
        if marker is None:
            issues.append("报告缺少覆盖统计标记，无法核对数字")
        else:
            for key, value in coverage.items():
                if marker.get(key) != str(value):
                    issues.append(f"报告数字与 coverage.json 不一致: {key}={marker.get(key)} != {value}")

    return issues
