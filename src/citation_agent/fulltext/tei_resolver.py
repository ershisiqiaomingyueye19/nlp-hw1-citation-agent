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
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import requests

from ..ingestion.budget import Budget
from ..schemas import CitationSource
from ..utils.http import HttpClient, HttpError
from . import library, parsecache
from .grobid import GrobidClient, looks_like_tei, tei_has_biblio_anchors
from .parser import is_pdf_payload
from .resolver import FetchAttempt, FulltextResolver, FulltextResult, candidate_locations
from .venue import venue_candidates

logger = logging.getLogger(__name__)

AUTHOR_HOMEPAGE = "author_homepage"

# 一次 GROBID 失败之后隔多久再试：服务临时不可用不该让好文献永久失去 TEI，
# 也不该每轮都拿同一批难转的 PDF 去撞一次（27 篇约 55 秒）。
TEI_RETRY_SECONDS = 3 * 86400

# A 线填的 ``arvix_url`` 是 https://arxiv.org/abs/<id> 这种**落地页**，直接下载只会拿到 HTML。
# 这里归一成 PDF 端点，并只接受真正的 PDF 载荷——否则 load_document 会拿 HTML 当 PDF 解析。
_ARXIV_ABS = re.compile(r"arxiv\.org/abs/([^?#\s]+)", re.IGNORECASE)
_VERSION_SUFFIX = re.compile(r"v\d+$", re.IGNORECASE)
# 这些主机支持 HTTPS，且 http 端口在校园网/运营商侧常被直接丢包（arxiv.org:80 连不上，
# 443 正常）。S2 返回的 openAccessPdf 里有相当一部分是 http://，逐条超时会把预算吃光。
_HTTPS_HOSTS = (
    "arxiv.org",
    "export.arxiv.org",
    "ar5iv.labs.arxiv.org",
    "aclanthology.org",
    "openaccess.thecvf.com",
    "proceedings.mlr.press",
    "openreview.net",
    "www.semanticscholar.org",
)


def normalise_pdf_url(url: str) -> str:
    """把 arXiv 落地页换成 PDF 端点，并纠正可 HTTPS 主机的 http 链接。

    - ``https://arxiv.org/abs/2305.06655`` → ``https://arxiv.org/pdf/2305.06655.pdf``
    - ``http://arxiv.org/pdf/2305.06655`` → ``https://arxiv.org/pdf/2305.06655.pdf``
    其他 URL 原样返回。
    """
    if not url:
        return url
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host in _HTTPS_HOSTS and parsed.scheme != "https":
        url = urlunsplit(("https", parsed.netloc, parsed.path, parsed.query, parsed.fragment))
        parsed = urlsplit(url)
    match = _ARXIV_ABS.search(url)
    if match:
        identifier = _VERSION_SUFFIX.sub("", match.group(1).rstrip("/"))
        return f"https://arxiv.org/pdf/{identifier}.pdf"
    if "arxiv.org" in host and parsed.path.startswith("/pdf/") and not parsed.path.endswith(".pdf"):
        identifier = _VERSION_SUFFIX.sub("", parsed.path[len("/pdf/"):].rstrip("/"))
        return f"https://arxiv.org/pdf/{identifier}.pdf"
    return url



class TeiResolver(FulltextResolver):
    """在五跳全文获取之上接入会议仓库检索与 GROBID 结构化解析。"""

    def __init__(
        self,
        config: dict,
        http: HttpClient | None,
        budget: Budget,
        download_dir: str | Path = "data/fulltext",
        cache_mode: str = "network",
        scholar: str = "",
    ) -> None:
        super().__init__(
            config, http, budget, download_dir=download_dir, cache_mode=cache_mode, scholar=scholar
        )
        self.trace_path = self.download_dir / "attempts.jsonl"
        # 轨迹文件是跨运行追加的；带上 run_id 才能在统计时只算本轮，
        # 否则历史运行（含早期手工语料）会混进本次成功率。
        self.run_id = str(config.get("run_id", "") or "")
        self.grobid = GrobidClient(
            url=str(config.get("grobid_url", "") or ""),
            timeout=int(config.get("grobid_timeout", 120)),
            retries=int(config.get("grobid_retries", 1)),
            user_agent=str(config.get("user_agent")) if config.get("user_agent") else None,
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

        # 本地已有这篇 PDF（上一轮下过）就不再联网：先复用，再就地升级 TEI。
        # 旧写法直接进 _fetch_ordered，把这层复用整个绕过去了，
        # 结果"缓存复用 0 次、每轮重下 127 篇"，缓存口径形同虚设。
        reuse = self.reuse_local(source)
        if reuse is not None:
            result = self._upgrade_to_tei(reuse, source)
            self._record_trace(source, result, fixture=False)
            return result

        if self.local_only:
            # 全文这一路设成 cache-only：本地库里没有就是没有，五跳一跳都不试。
            # 旧写法会让每篇候选各问四五跳缓存（命中率极低），日志被刷满、时间也白花。
            result = self.local_miss(source)
            self._record_trace(source, result, fixture=False)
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
            "run_id": self.run_id,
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
        max_mb = int(self.config.get("max_bytes_mb", 80) or 80)
        # 与 FulltextResolver 同口径：单篇来源累计最多 per_source_seconds 秒，
        # 避免一篇慢站把整轮预算吃光（每个跳各自 120s 是不够的约束）。
        cap = float(self.config.get("per_source_seconds", 90) or 0)
        source_deadline = time.monotonic() + cap if cap > 0 else None
        attempts: list[FetchAttempt] = []
        for strategy, url in candidates:
            url = normalise_pdf_url(url)
            if self.http is None:
                attempts.append(FetchAttempt(strategy, url, "skipped", "no_http_client"))
                continue
            # 单跳下载同样受体积/耗时双闸约束；网络异常只让这一跳失败，
            # 绝不能让 requests 的 ConnectionError 把整轮运行抛崩（旧版就是这样死的）。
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
                content, _content_type = self.http.get_bytes(
                    url,
                    max_bytes=max_mb * 1024 * 1024,
                    deadline=deadline,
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
            except (requests.RequestException, OSError) as exc:
                attempts.append(
                    FetchAttempt(strategy, url, "failed", f"network:{type(exc).__name__}")
                )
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
            library.upsert(self.download_dir, source, target, scholar=self.scholar, run_id=self.run_id)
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

    @staticmethod
    def _read_prov(prov_path: Path) -> dict:
        """读 TEI 的"出身记录"：这份 XML 是由哪一份内容指纹的 PDF 转出来的。"""
        try:
            payload = json.loads(prov_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return payload if isinstance(payload, dict) else {}

    @staticmethod
    def _write_prov(prov_path: Path, payload: dict) -> None:
        try:
            prov_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def _tei_matches_pdf(self, prov: dict, pdf_fp: str, tei_path: Path, pdf_path: Path) -> bool:
        """已有 TEI 能不能直接顶上这份 PDF。

        优先认内容指纹；老文件没有出身记录时退回 mtime 比较（旧行为，只为兼容）。
        原实现只用 mtime，一旦备份工具把 PDF 的 mtime 改新，缓存的 TEI 就被判成过期，
        27 篇每轮各重跑一次 GROBID（约 55 秒），纯属白烧 CPU。
        """
        if prov.get("pdf_fp") and pdf_fp:
            return prov["pdf_fp"] == pdf_fp
        try:
            return tei_path.stat().st_mtime >= pdf_path.stat().st_mtime
        except OSError:
            return False

    def _upgrade_to_tei(self, result: FulltextResult, source: CitationSource) -> FulltextResult:
        """把已下载的 PDF 换成 GROBID TEI；失败则原样退回 PDF 兜底。"""
        path = Path(result.path)
        if path.suffix.lower() not in {".pdf"}:
            # 离线 fixture 通常已是 .xml，不需要也不应该再转
            return result
        if not self.grobid_enabled:
            return result

        tei_path = path.with_suffix(".xml")
        prov_path = path.with_suffix(".tei.json")
        prov = self._read_prov(prov_path)
        try:
            pdf_fp = parsecache.fingerprint(path)
        except OSError:
            pdf_fp = ""
        # 上一轮已经解析好的 TEI 直接复用：GROBID 是在本机 CPU 上跑的，
        # 一篇 10–60 秒，125 篇就是四十多分钟。重跑时再解析一遍纯属浪费。
        if tei_path.exists() and tei_path.stat().st_size > 0:
            try:
                existing = tei_path.read_text(encoding="utf-8")
            except OSError:
                existing = ""
            if looks_like_tei(existing) and self._tei_matches_pdf(prov, pdf_fp, tei_path, path):
                if not prov:
                    # 老缓存补记出身，下次不再靠 mtime 猜
                    self._write_prov(
                        prov_path,
                        {"status": "ok", "pdf_fp": pdf_fp, "at": time.time(), "legacy": True},
                    )
                anchored = tei_has_biblio_anchors(existing)
                result.attempts.append(
                    FetchAttempt(
                        "tei_cache",
                        str(tei_path),
                        "success",
                        "biblio_anchors" if anchored else "no_biblio_anchors",
                    )
                )
                if not anchored:
                    result.reason_codes = list(result.reason_codes) + ["no_biblio_anchors"]
                return FulltextResult(
                    source_id=result.source_id,
                    status="fulltext",
                    attempts=result.attempts,
                    path=str(tei_path),
                    reason_codes=result.reason_codes,
                )

        # 转成功落 TEI，转失败也落一条记录：同一份 PDF 不必每轮都去撞一次失败的 GROBID。
        # 失败记录带重试期限，服务恢复后仍会自动重试。
        failed = prov.get("status") == "failed" and prov.get("pdf_fp") == pdf_fp
        if failed and time.time() - float(prov.get("at", 0) or 0) < TEI_RETRY_SECONDS:
            result.attempts.append(
                FetchAttempt("grobid_tei", self.grobid.endpoint, "skipped", "grobid_failed_cached")
            )
            result.reason_codes = list(result.reason_codes) + ["grobid_unavailable"]
            return result

        started = time.monotonic()
        tei = self.grobid.pdf_to_tei(path)
        seconds = round(time.monotonic() - started, 1)
        if tei is None:
            self._write_prov(prov_path, {"status": "failed", "pdf_fp": pdf_fp, "at": time.time()})
            result.attempts.append(
                FetchAttempt("grobid_tei", self.grobid.endpoint, "failed", "grobid_unavailable")
            )
            result.reason_codes = list(result.reason_codes) + ["grobid_unavailable"]
            return result

        tei_path.write_text(tei, encoding="utf-8")
        anchored = tei_has_biblio_anchors(tei)
        self._write_prov(
            prov_path,
            {
                "status": "ok",
                "pdf_fp": pdf_fp,
                "at": time.time(),
                "anchored": anchored,
                "seconds": seconds,
            },
        )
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
