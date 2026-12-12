"""B 线接线层：补齐第 4 跳（会议仓库定向检索），并把 PDF 换成 GROBID TEI。

继承 ``FulltextResolver``，保持原有五跳语义、原因码与预算语义不变，只新增两件事：

1. **第 4 跳真正落地**：用 ``venue_candidates()`` 从元数据推出 ACL Anthology /
   arXiv / OpenReview / PMLR 的可下载地址，插在 ``author_homepage`` 之前，顺序与
   ``docs/architecture.md`` 记录的"五跳"一致（原来这里是一个空字符串占位）。

2. **PDF → TEI**：下载成功后交给 GROBID 转 TEI，成功则把落盘后缀改成 ``.xml``。
   这样 ``parser.load_document`` 既有的**后缀分流**会自动走 ``parse_grobid_tei``，
   于是拿到 ``<ref type="biblio">`` 锚点、``<pb>`` 页码与章节标题——
   ``parser.py`` / ``anchor.py`` 一行都不用改。

GROBID 不可用时保持 ``.pdf``，退回 PyMuPDF 纯文本兜底（无 ref 锚点），
并在 ``attempts`` 里留下原因码，供 ``coverage.json`` 与报告"局限"一节声明。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

from ..ingestion.budget import Budget
from ..schemas import CitationSource
from ..utils.http import HttpClient, HttpError
from .grobid import GrobidClient, tei_has_biblio_anchors
from .parser import is_pdf_payload
from .resolver import FetchAttempt, FulltextResolver, FulltextResult, candidate_locations
from .venue import venue_candidates

logger = logging.getLogger(__name__)

AUTHOR_HOMEPAGE = "author_homepage"

# A 线填的 ``arvix_url`` 是 https://arxiv.org/abs/<id> 这种**落地页**，直接下载只会拿到 HTML。
# 这里归一成 PDF 端点，并只接受真正的 PDF 载荷——否则 load_document 会拿 HTML 当 PDF 解析。
_ARXIV_ABS = re.compile(r"arxiv\.org/abs/([^?#\s]+)", re.IGNORECASE)
_VERSION_SUFFIX = re.compile(r"v\d+$", re.IGNORECASE)


def normalise_pdf_url(url: str) -> str:
    """把 arXiv 落地页换成 PDF 端点；其他 URL 原样返回。"""
    match = _ARXIV_ABS.search(url)
    if not match:
        return url
    identifier = _VERSION_SUFFIX.sub("", match.group(1).rstrip("/"))
    return f"https://arxiv.org/pdf/{identifier}.pdf"



class TeiResolver(FulltextResolver):
    """在五跳全文获取之上接入会议仓库检索与 GROBID 结构化解析。"""

    def __init__(
        self,
        config: dict,
        http: HttpClient | None,
        budget: Budget,
        download_dir: str | Path = "data/fulltext",
    ) -> None:
        super().__init__(config, http, budget, download_dir=download_dir)
        self.trace_path = self.download_dir / "attempts.jsonl"
        self.grobid = GrobidClient(
            url=str(config.get("grobid_url", "") or ""),
            timeout=int(config.get("grobid_timeout", 120)),
            retries=int(config.get("grobid_retries", 1)),
            user_agent=str(config.get("user_agent", "citation-agent/0.1")),
        )

    @property
    def grobid_enabled(self) -> bool:
        return self.grobid.enabled

    # ------------------------------------------------------------------ 五跳顺序

    def ordered_candidates(self, source: CitationSource) -> list[tuple[str, str]]:
        """原五跳候选 + 会议仓库候选，插在作者主页之前，整体按 URL 去重。"""
        base = [(strategy, normalise_pdf_url(url)) for strategy, url in candidate_locations(source)]
        head = [(s, u) for s, u in base if s != AUTHOR_HOMEPAGE]
        tail = [(s, u) for s, u in base if s == AUTHOR_HOMEPAGE]
        merged = head + venue_candidates(source) + tail
        seen: set[str] = set()
        result: list[tuple[str, str]] = []
        for strategy, url in merged:
            key = url.strip().lower()
            if not key or key in seen:
                continue
            seen.add(key)
            result.append((strategy, url))
        return result

    # ------------------------------------------------------------------ 主入口

    def resolve(
        self, source: CitationSource, fixture_path: str | None = None
    ) -> FulltextResult:
        """离线 fixture 直通；真实运行走五跳，成功后尽力升级为 TEI。"""
        if fixture_path and Path(fixture_path).exists():
            result = super().resolve(source, fixture_path=fixture_path)
            self._record_trace(source, result, fixture=True)
            return result

        result = self._fetch_ordered(source, self.ordered_candidates(source))
        if result.status == "fulltext":
            result = self._upgrade_to_tei(result, source)
        self._record_trace(source, result, fixture=False)
        return result

    def _record_trace(self, source: CitationSource, result: FulltextResult, fixture: bool) -> None:
        """逐来源的取全文轨迹写进 ``download_dir/attempts.jsonl``。

        成功路径上的 ``grobid_unavailable`` / ``no_biblio_anchors`` 不会进
        ``decisions.jsonl``（那里只记失败收口），所以 B 线自己留痕，
        供 ``scripts/fulltext_stats.py`` 统计命中率与结构化降级比例。
        """
        record = {
            "source_id": source.source_id,
            "status": result.status,
            "file": Path(result.path).name if result.path else "",
            "read_version": source.read_version,
            "fixture": fixture,
            "grobid_enabled": self.grobid_enabled,
            "reason_codes": list(result.reason_codes),
            "attempts": [attempt.__dict__ for attempt in result.attempts],
        }
        try:
            with self.trace_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:  # 留痕失败不能影响主流程
            logger.warning("写全文轨迹失败: %s", exc)

    # ------------------------------------------------------------------ 下载

    def _fetch_ordered(
        self, source: CitationSource, candidates: list[tuple[str, str]]
    ) -> FulltextResult:
        """按给定顺序逐跳尝试下载，语义与 ``FulltextResolver.resolve`` 保持一致。"""
        attempts: list[FetchAttempt] = []
        for strategy, url in candidates:
            url = normalise_pdf_url(url)
            if self.http is None:
                attempts.append(FetchAttempt(strategy, url, "skipped", "no_http_client"))
                continue
            try:
                self.budget.spend("max_downloads")
                content, _content_type = self.http.get_bytes(url)
            except HttpError as exc:
                reason = "paywall" if exc.status in (401, 402, 403) else "network"
                attempts.append(FetchAttempt(strategy, url, "failed", f"{reason}:{exc.status}"))
                continue
            if not content:
                attempts.append(FetchAttempt(strategy, url, "failed", "empty_body"))
                continue
            if not is_pdf_payload(content):
                # 落地页/错误页/JSON 都不能当全文，继续下一跳
                attempts.append(FetchAttempt(strategy, url, "failed", "not_pdf"))
                continue
            target = self.download_dir / f"{source.source_id}.pdf"
            target.write_bytes(content)
            attempts.append(FetchAttempt(strategy, url, "success"))
            return FulltextResult(
                source_id=source.source_id,
                status="fulltext",
                attempts=attempts,
                path=str(target),
            )

        reasons = [a.reason for a in attempts if a.reason]
        return FulltextResult(
            source_id=source.source_id,
            status="no_fulltext",
            attempts=attempts,
            reason_codes=reasons or ["no_url"],
        )

    # ------------------------------------------------------------------ TEI 升级

    def _upgrade_to_tei(self, result: FulltextResult, source: CitationSource) -> FulltextResult:
        """把已下载的 PDF 换成 GROBID TEI；失败则原样退回 PDF 兜底。"""
        path = Path(result.path)
        if path.suffix.lower() not in {".pdf"}:
            # 离线 fixture 通常已是 .xml，不需要也不应该再转
            return result
        if not self.grobid_enabled:
            return result

        tei = self.grobid.pdf_to_tei(path)
        if tei is None:
            result.attempts.append(
                FetchAttempt("grobid_tei", self.grobid.endpoint, "failed", "grobid_unavailable")
            )
            result.reason_codes = list(result.reason_codes) + ["grobid_unavailable"]
            return result

        tei_path = path.with_suffix(".xml")
        tei_path.write_text(tei, encoding="utf-8")
        anchored = tei_has_biblio_anchors(tei)
        result.attempts.append(
            FetchAttempt(
                "grobid_tei",
                self.grobid.endpoint,
                "success",
                "biblio_anchors" if anchored else "no_biblio_anchors",
            )
        )
        if not anchored:
            # 有结构但没锚点：仍保留 TEI（章节/页码可用），但必须让统计能看见
            result.reason_codes = list(result.reason_codes) + ["no_biblio_anchors"]
            logger.warning("TEI 缺少 biblio 锚点，定位可能落空: %s", source.source_id)
        return FulltextResult(
            source_id=result.source_id,
            status="fulltext",
            attempts=result.attempts,
            path=str(tei_path),
            reason_codes=result.reason_codes,
        )
