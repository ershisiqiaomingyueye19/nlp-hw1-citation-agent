"""会议仓库定向检索：从来源元数据推导 OA 全文候选地址。

只做**离线可推导**的映射，不发任何网络请求：

- ACL Anthology：DOI ``10.18653/v1/<anthology_id>`` → ``https://aclanthology.org/<anthology_id>.pdf``
- arXiv：``arxiv_url`` 或 DOI ``10.48550/arXiv.<id>`` → ``https://arxiv.org/pdf/<id>.pdf``
- OpenReview：已有链接指向 ``openreview.net`` 时归一为 ``/pdf?id=`` 端点
- PMLR：已有链接指向 ``proceedings.mlr.press`` 时保留原地址

限制：用标题检索 ACL/PMLR 需要联网，不在本模块范围；这里只把**已经出现在元数据里**
的线索归一成可下载地址，因此不引入额外请求，也不消耗检索预算。
"""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

from ..schemas import CitationSource

_ARXIV_DOI = re.compile(r"10\.48550/arxiv\.(.+)$", re.IGNORECASE)
_ARXIV_URL = re.compile(r"arxiv\.org/(?:abs|pdf)/([^?#\s]+)", re.IGNORECASE)
_ACL_DOI = re.compile(r"^10\.18653/v1/(.+)$", re.IGNORECASE)
_VERSION_SUFFIX = re.compile(r"v\d+$", re.IGNORECASE)

ARXIV_PDF_TEMPLATE = "https://arxiv.org/pdf/{identifier}.pdf"
ACL_PDF_TEMPLATE = "https://aclanthology.org/{identifier}.pdf"
OPENREVIEW_PDF_TEMPLATE = "https://openreview.net/pdf?id={identifier}"


def _clean_identifier(value: str) -> str:
    """去掉 PDF 后缀与版本号（``2305.12345v2.pdf`` → ``2305.12345``）。"""
    return _VERSION_SUFFIX.sub("", re.sub(r"\.pdf$", "", value.strip(), flags=re.IGNORECASE))


def arxiv_identifier(source: CitationSource) -> str:
    """从 ``arxiv_url`` 或 arXiv DOI 取 arXiv 标识符；取不到返回空串。"""
    for candidate in (source.arxiv_url, source.doi, source.url):
        if not candidate:
            continue
        match = _ARXIV_DOI.search(candidate)
        if match:
            return _clean_identifier(match.group(1))
        match = _ARXIV_URL.search(candidate)
        if match:
            return _clean_identifier(match.group(1))
    return ""


def acl_anthology_identifier(source: CitationSource) -> str:
    """从 ACL DOI（``10.18653/v1/2021.acl-long.123``）取 Anthology 标识符。"""
    if not source.doi:
        return ""
    match = _ACL_DOI.match(source.doi.strip())
    return match.group(1).strip() if match else ""


def _openreview_pdf(source: CitationSource) -> str:
    """已有链接落在 openreview.net 时，归一成 PDF 端点。"""
    for candidate in (source.open_access_pdf, source.best_oa_location, source.url):
        if not candidate or "openreview.net" not in candidate.lower():
            continue
        parsed = urlparse(candidate)
        identifier = (parse_qs(parsed.query).get("id") or [""])[0]
        if identifier:
            return OPENREVIEW_PDF_TEMPLATE.format(identifier=identifier)
        if parsed.path.rstrip("/").endswith("/pdf"):
            return candidate
    return ""


def _pmlr_pdf(source: CitationSource) -> str:
    """已有链接落在 PMLR 时直接沿用（PMLR 无 DOI，无法离线推导）。"""
    for candidate in (source.open_access_pdf, source.best_oa_location, source.url):
        if candidate and "proceedings.mlr.press" in candidate.lower():
            return candidate
    return ""


def venue_candidates(source: CitationSource) -> list[tuple[str, str]]:
    """按可信度排序返回第 4 跳（会议仓库）候选，已按 URL 去重。

    返回值形如 ``[("acl_anthology", "https://...pdf"), ...]``，与 ``resolver`` 的
    ``(strategy, url)`` 契约一致。
    """
    ordered: list[tuple[str, str]] = []

    anthology = acl_anthology_identifier(source)
    if anthology:
        ordered.append(("acl_anthology", ACL_PDF_TEMPLATE.format(identifier=anthology)))

    arxiv = arxiv_identifier(source)
    if arxiv:
        ordered.append(("arxiv_pdf", ARXIV_PDF_TEMPLATE.format(identifier=arxiv)))

    openreview = _openreview_pdf(source)
    if openreview:
        ordered.append(("openreview_pdf", openreview))

    pmlr = _pmlr_pdf(source)
    if pmlr:
        ordered.append(("pmlr", pmlr))

    seen: set[str] = set()
    unique: list[tuple[str, str]] = []
    for strategy, url in ordered:
        key = url.strip().lower()
        if key and key not in seen:
            seen.add(key)
            unique.append((strategy, url))
    return unique
