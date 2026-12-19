"""全文获取：五跳回退 + 原因码 + no_fulltext 桶。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from ..ingestion.budget import Budget
from ..schemas import CitationSource
from ..utils.http import HttpClient, HttpError
from ..utils.text import title_in_head
from . import library, parsecache


@dataclass
class FetchAttempt:
    strategy: str
    url: str
    status: str  # success / failed / skipped
    reason: str = ""


@dataclass
class FulltextResult:
    source_id: str
    status: str  # fulltext / no_fulltext
    attempts: list[FetchAttempt] = field(default_factory=list)
    path: str = ""
    reason_codes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_id": self.source_id,
            "status": self.status,
            "attempts": [a.__dict__ for a in self.attempts],
            "path": self.path,
            "reason_codes": self.reason_codes,
        }


def candidate_locations(source: CitationSource) -> list[tuple[str, str]]:
    """按成本排序的五跳候选。只返回已知 URL；未知策略由各线自行补搜索逻辑。"""
    candidates = [
        ("s2_open_access_pdf", source.open_access_pdf),
        ("openalex_best_oa", source.best_oa_location),
        ("arxiv", source.arxiv_url),
        ("venue_repository", ""),  # TODO(B): ACL Anthology / OpenReview / PMLR 定向检索
        ("author_homepage", source.homepage),
    ]
    seen: set[str] = set()
    result: list[tuple[str, str]] = []
    for strategy, url in candidates:
        if url and url not in seen:
            seen.add(url)
            result.append((strategy, url))
    return result


def pdf_head_text(path: str | Path, max_pages: int = 1) -> str:
    """用 PyMuPDF 抽首页文字，给"本地这件 PDF 是不是这篇"做复核。

    PDF 的正文流是压缩的，标题常常压根不在文件前几 KB 的原始字节里。
    只看字节会把缓存里完好的 PDF 判成错件，于是每轮都重新下一遍。
    """
    try:
        import fitz  # type: ignore
    except ImportError:
        return ""
    try:
        with fitz.open(str(path)) as doc:
            pages = min(max_pages, doc.page_count)
            return " ".join(doc.load_page(index).get_text("text") for index in range(pages))
    except Exception:  # noqa: BLE001 - 打不开就按"核对不了"处理，让调用方走网络
        return ""


class FulltextResolver:
    def __init__(
        self,
        config: dict,
        http: HttpClient | None,
        budget: Budget,
        download_dir: str | Path = "data/fulltext",
        cache_mode: str = "network",
        scholar: str = "",
    ) -> None:
        self.config = config
        self.http = http
        self.budget = budget
        self.scholar = scholar
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)
        # 全文这一路的缓存口径（与"个人信息获取"分开配）。
        # cache-only 时整条五跳可以直接跳过：本地库里没有这篇，就不该再逐跳去问缓存，
        # 几百篇各问四五跳只是把磁盘查一遍再把异常吞掉，白耗时间还刷满日志。
        self.cache_mode = cache_mode
        self.local_only = cache_mode == "cache-only"

    def local_miss(self, source: CitationSource) -> FulltextResult:
        """cache-only 且本地库没有这篇：直接收口，不逐跳试探。"""
        return FulltextResult(
            source_id=source.source_id,
            status="no_fulltext",
            attempts=[FetchAttempt("local_library", "", "skipped", "cache_only:local_miss")],
            reason_codes=["cache_only_no_local"],
        )

    def reuse_local(self, source: CitationSource) -> FulltextResult | None:
        """上一次运行已经把这篇下到 data/fulltext、且文首标题对得上，就直接复用。

        复用这一跳不发网络请求、不消耗下载预算，并在 attempts 里记成 cache，
        orchestrator 据此把来源标成"缓存复用"，报告里能说清哪些全文不是本次下的。
        """
        cached = self.download_dir / f"{source.source_id}.pdf"
        if not (cached.exists() and cached.stat().st_size > 0):
            return None
        if source.title:
            try:
                raw_head = cached.read_bytes()[:4000].decode("latin-1", "ignore")
            except OSError:
                raw_head = ""
            # 先看字节（便宜），再看正文（准）。正文优先读解析缓存：
            # 命中时连 PDF 都不用打开，否则每轮都要为 300 多篇各抽一次首页。
            # 有 TEI 的来源，正文是按 XML 解析并缓存的，PDF 那份缓存不存在；
            # 直接读同一篇的 XML 缓存，别为了核标题再开一次 PDF。
            head = raw_head if title_in_head(source.title, raw_head) else ""
            if not head:
                head = parsecache.head_text(cached)
            if not head:
                tei = cached.with_suffix(".xml")
                if tei.is_file():
                    head = parsecache.head_text(tei)
            # 解析缓存里的正文开头与 PDF 原文不总是完全一样（TEI 会切掉页眉），
            # 缓存里找不到标题时仍要开一次 PDF 抽首页复核，否则会把好件判成错件。
            if not title_in_head(source.title, head) and not title_in_head(
                source.title, pdf_head_text(cached)
            ):
                return None
        return FulltextResult(
            source_id=source.source_id,
            status="fulltext",
            path=str(cached),
            attempts=[FetchAttempt("cache", str(cached), "success", "cache_hit")],
        )

    def resolve(self, source: CitationSource, fixture_path: str | None = None) -> FulltextResult:
        """fixture_path 用于离线 smoke test；真实运行走五跳。"""
        if fixture_path and Path(fixture_path).exists():
            return FulltextResult(
                source_id=source.source_id,
                status="fulltext",
                path=str(fixture_path),
                attempts=[FetchAttempt("fixture", fixture_path, "success")],
            )

        # 口径决定先后：缓存优先（cache-only / prefer-cache）先翻本地库；
        # network / fresh 则先联网取，五跳全失败才回落到本地已有全文，
        # 这样"优先联网、失败再用缓存"才名副其实（2026-12-20 实跑发现先查本地就等于缓存优先）。
        cache_first = self.cache_mode in ("cache-only", "prefer-cache")
        if cache_first:
            reuse = self.reuse_local(source)
            if reuse is not None:
                return reuse
        if self.local_only:
            return self.local_miss(source)

        max_mb = int(self.config.get("max_bytes_mb", 80) or 80)
        # 单篇来源的总时限：五跳里只要有一跳是慢站，逐跳各给 120s 会让一篇吃掉十分钟，
        # 后面几十篇候选根本轮不到。到点就把剩余跳记为 skipped:budget:source。
        cap = float(self.config.get("per_source_seconds", 90) or 0)
        source_deadline = time.monotonic() + cap if cap > 0 else None
        attempts: list[FetchAttempt] = []
        for strategy, url in candidate_locations(source):
            if self.http is None:
                attempts.append(FetchAttempt(strategy, url, "skipped", "no_http_client"))
                continue
            # 单跳下载不能吃掉整轮墙钟：按剩余预算收紧总耗时上限（最多 120s）。
            wall_limit = self.budget.limits.get("max_wall_seconds", 0)
            deadline = 120.0
            if source_deadline is not None:
                left_source = source_deadline - time.monotonic()
                if left_source <= 0:
                    attempts.append(FetchAttempt(strategy, url, "skipped", "budget:source"))
                    break
                deadline = min(deadline, max(10.0, left_source))
            if wall_limit:
                left = float(wall_limit) - self.budget.elapsed_seconds() - 15.0
                if left <= 0:
                    attempts.append(FetchAttempt(strategy, url, "skipped", "budget:wall"))
                    break
                deadline = min(deadline, max(5.0, left))
            try:
                content, content_type = self.http.get_bytes(
                    url,
                    max_bytes=max_mb * 1024 * 1024,
                    deadline=deadline,
                    # 只有真去联网的那一跳才计下载预算：命中 PDF 缓存不该吃掉额度，
                    # 否则缓存口径下"复用本地文件"反而把预算耗光（2026-12-17 实测 160 次全是缓存命中也照样超额）。
                    on_live=lambda: self.budget.spend("max_downloads"),
                    scope="fulltext",
                )
            except HttpError as exc:
                reason = "paywall" if exc.status in (401, 402, 403) else "network"
                if exc.status == 413:
                    reason = "too_large"
                elif exc.status == 408:
                    reason = "timeout"
                attempts.append(FetchAttempt(strategy, url, "failed", f"{reason}:{exc.status}"))
                continue
            if not content:
                attempts.append(FetchAttempt(strategy, url, "failed", "empty_body"))
                continue
            suffix = ".pdf" if ("pdf" in content_type or url.lower().endswith(".pdf")) else ".bin"
            target = self.download_dir / f"{source.source_id}{suffix}"
            target.write_bytes(content)
            library.upsert(self.download_dir, source, target, scholar=self.scholar)
            attempts.append(FetchAttempt(strategy, url, "success"))
            return FulltextResult(
                source_id=source.source_id,
                status="fulltext",
                attempts=attempts,
                path=str(target),
            )

        # 联网几跳全没取到：只有在"联网优先"口径下才回头用本地库的旧件兜底，
        # 并把它记成 fallback，报告里能区分"本次真下载"与"本地库兜底"。
        if not cache_first:
            reuse = self.reuse_local(source)
            if reuse is not None:
                reuse.attempts = reuse.attempts + [
                    FetchAttempt("local_library", reuse.path or "", "success", "fallback:local_cache")
                ] + attempts
                return reuse

        reasons = [a.reason for a in attempts if a.reason]
        return FulltextResult(
            source_id=source.source_id,
            status="no_fulltext",
            attempts=attempts,
            reason_codes=reasons or ["no_url"],
        )
