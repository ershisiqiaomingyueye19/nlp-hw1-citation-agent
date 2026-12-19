"""Semantic Scholar 与 OpenAlex 的最小客户端。

只负责“取数 + 映射成契约对象”，不做消歧与去重。分页、限流、退避由 HttpClient 负责。
"""

from __future__ import annotations

import os
import re
from typing import Any

from ..schemas import CitationSource, PaperRecord
from ..utils.http import HttpClient
from .budget import Budget, BudgetExceeded, spend_call

S2_BASE = "https://api.semanticscholar.org/graph/v1"
OPENALEX_BASE = "https://api.openalex.org"

S2_CITATION_FIELDS = (
    "contexts,intents,isInfluential,"
    "title,year,venue,externalIds,authors,citationCount,openAccessPdf,url,publicationTypes"
)

S2_PAPER_FIELDS = (
    "title,year,venue,externalIds,authors,citationCount,openAccessPdf,"
    "abstract,publicationVenue,publicationTypes"
)


def normalize_doi(value: str | None) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", (value or "").strip().lower())


def oa_params(params: dict[str, Any] | None = None) -> dict[str, Any]:
    """OpenAlex 请求统一带认证参数。

    `mailto` 进礼貌池；`api_key` 是 2026-12 起真正决定配额的那个——免费池按出口 IP
    共享，额度用尽后连礼貌池都返 429，只有自带 key 才稳。两个都从 `.env` 读。
    """
    out = dict(params or {})
    mailto = os.getenv("OPENALEX_MAILTO", "")
    if mailto:
        out["mailto"] = mailto
    key = os.getenv("OPENALEX_API_KEY", "")
    if key:
        out["api_key"] = key
    return out


class SemanticScholarClient:
    def __init__(self, http: HttpClient, budget: Budget, api_key: str | None = None) -> None:
        self.http = http
        self.budget = budget
        self.api_key = api_key or os.getenv("S2_API_KEY", "")
        self.headers = {"x-api-key": self.api_key} if self.api_key else {}

    def search_papers(self, query: str, limit: int = 20) -> list[PaperRecord]:
        spend_call(self.budget, self.http, "max_searches")
        data = self.http.get_json(
            f"{S2_BASE}/paper/search",
            params={"query": query, "limit": limit, "fields": S2_PAPER_FIELDS},
            headers=self.headers,
        )
        return [self._to_paper(item) for item in data.get("data", [])]

    def author_papers(self, author_id: str, limit: int = 100) -> list[PaperRecord]:
        spend_call(self.budget, self.http, "max_searches")
        data = self.http.get_json(
            f"{S2_BASE}/author/{author_id}/papers",
            params={"limit": limit, "fields": S2_PAPER_FIELDS},
            headers=self.headers,
            scope="profile",
        )
        return [self._to_paper(item) for item in data.get("data", [])]

    @staticmethod
    def _author_record(author: dict[str, Any], fallback_name: str = "") -> dict[str, Any]:
        external = author.get("externalIds") or {}
        affiliations = author.get("affiliations") or []
        return {
            "display_name": author.get("name", fallback_name),
            "author_id": author.get("authorId") or "",
            "orcid": external.get("ORCID") or "",
            "affiliation": affiliations[0] if affiliations else "",
            "paper_count": int(author.get("paperCount") or 0),
            # 计量指标由 S2 给出，用于识别"高被引引用者"；它不等于头衔，
            # 报告里必须分开写，不能把 h-index 包装成 Fellow/院士。
            "h_index": int(author.get("hIndex") or 0),
            "citation_count": int(author.get("citationCount") or 0),
        }

    def lookup_author(self, name: str) -> dict[str, Any]:
        """S2 作者检索：返回 display_name / affiliation / orcid / paper_count。

        S2 的 externalIds 里 ORCID 覆盖高于 OpenAlex，作为第一优先锚点。
        单独计 max_identity_calls 额度，不与引文采集抢 max_searches。
        paper_count 用于 ORCID 交叉校验（名下作品数过少则锚点不可信）。
        """
        spend_call(self.budget, self.http, "max_identity_calls")
        data = self.http.get_json(
            f"{S2_BASE}/author/search",
            params={
                "query": name,
                "limit": 1,
                "fields": "name,affiliations,externalIds,paperCount,hIndex,citationCount",
            },
            headers=self.headers,
            scope="profile",
        )
        results = data.get("data") or []
        if not results:
            raise LookupError(f"S2 未找到作者: {name}")
        return self._author_record(results[0], fallback_name=name)

    def lookup_author_by_id(self, author_id: str) -> dict[str, Any]:
        """按 S2 authorId 取计量，避免同名作者错配。"""
        spend_call(self.budget, self.http, "max_identity_calls")
        data = self.http.get_json(
            f"{S2_BASE}/author/{author_id}",
            params={
                "fields": "name,affiliations,externalIds,paperCount,hIndex,citationCount",
            },
            headers=self.headers,
            scope="profile",
        )
        if not data or not data.get("name"):
            raise LookupError(f"S2 未找到作者 ID: {author_id}")
        return self._author_record(data)

    def citations(self, paper_id: str, offset: int = 0, limit: int = 100) -> list[CitationSource]:
        spend_call(self.budget, self.http, "max_searches")
        data = self.http.get_json(
            f"{S2_BASE}/paper/{paper_id}/citations",
            params={"offset": offset, "limit": limit, "fields": S2_CITATION_FIELDS},
            headers=self.headers,
        )
        sources: list[CitationSource] = []
        for row in data.get("data", []):
            paper = row.get("citingPaper") or {}
            # 引用片段/意图/影响力标记是 row 级字段，必须在 fields 里显式要到，
            # 否则永远是空（早期只请求了 citingPaper 的字段，兜底一直是死代码）。
            contexts = row.get("contexts") or []
            if isinstance(contexts, str):
                contexts = [contexts] if contexts else []
            intents = row.get("intents") or []
            source = self._to_source(
                paper,
                contexts=[c for c in contexts if c],
                intents=[i for i in intents if i],
                influential=bool(row.get("isInfluential")),
            )
            if source is not None:
                sources.append(source)
        return sources

    @staticmethod
    def _to_paper(
        item: dict[str, Any],
        context: str = "",
        contexts: list[str] | None = None,
        intents: list[str] | None = None,
        influential: bool = False,
    ) -> PaperRecord:
        external = item.get("externalIds") or {}
        oa = (item.get("openAccessPdf") or {}).get("url", "")
        arxiv_id = external.get("ArXiv") or ""
        pid = str(item.get("paperId") or external.get("CorpusId") or "")
        return PaperRecord(
            paper_id=pid,
            source_ids={"S2": [pid]},
            citation_counts={"S2": int(item["citationCount"])}
            if item.get("citationCount") is not None
            else {},
            author_details=[
                {"name": a.get("name"), "id": a.get("authorId"), "source": "S2"}
                for a in item.get("authors") or []
            ],
            locations=[
                {
                    "landing_page_url": item.get("url") or f"https://www.semanticscholar.org/paper/{pid}",
                    "pdf_url": oa,
                    "version": None,
                    "source": "S2",
                    "doi": normalize_doi(external.get("DOI")),
                }
            ],
            title=item.get("title") or "",
            year=int(item.get("year") or 0),
            venue=item.get("venue") or "",
            doi=normalize_doi(external.get("DOI")),
            source="semantic_scholar",
            authors=[a.get("name", "") for a in item.get("authors") or []],
            citation_count=int(item.get("citationCount") or 0),
            abstract=item.get("abstract") or "",
            open_access_pdf=oa,
            arxiv_url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else "",
            citation_context=context or ((contexts or [""])[0]),
            s2_contexts=list(contexts or []),
            s2_intents=list(intents or []),
            s2_influential=influential,
            is_review="Review" in (item.get("publicationTypes") or []),
        )

    @classmethod
    def _to_source(
        cls,
        item: dict[str, Any],
        context: str = "",
        contexts: list[str] | None = None,
        intents: list[str] | None = None,
        influential: bool = False,
    ) -> CitationSource | None:
        if not item.get("paperId"):
            return None
        paper = cls._to_paper(
            item, context=context, contexts=contexts, intents=intents, influential=influential
        )
        return CitationSource(
            source_id=paper.paper_id,
            title=paper.title,
            year=paper.year,
            doi=paper.doi,
            locations=paper.locations,
            author_details=paper.author_details,
            source_ids=paper.source_ids,
            url=f"https://www.semanticscholar.org/paper/{paper.paper_id}",
            open_access_pdf=paper.open_access_pdf,
            arxiv_url=paper.arxiv_url,
            s2_id=paper.paper_id,
            authors=paper.authors,
            venue=paper.venue,
            s2_contexts=paper.s2_contexts,
            s2_intents=paper.s2_intents,
            s2_influential=paper.s2_influential,
        )


class OpenAlexClient:
    def __init__(self, http: HttpClient, budget: Budget, mailto: str | None = None) -> None:
        self.http = http
        self.budget = budget
        self.mailto = mailto or os.getenv("OPENALEX_MAILTO", "")
        # 2026-12 起 OpenAlex 的免费池按出口 IP 共享，额度耗尽后连礼貌池也 429；
        # 申请免费 key 后所有请求都要带 api_key，mailto 仍然保留。
        self.api_key = os.getenv("OPENALEX_API_KEY", "")
        # 2026-12 出口 IP 额度耗尽后连礼貌池也 429。连续 429 达到阈值就整轮停用
        # 这个源，避免把 max_identity_calls 全花在退避上（实测 563 次兜底里大半是它）。
        self.consecutive_429 = 0
        self.exhausted = False

    def _get(self, url: str, params: dict[str, Any], scope: str | None = None) -> Any:
        if self.exhausted:
            raise LookupError("OpenAlex 本轮额度已耗尽，已停用该源")
        try:
            data = self.http.get_json(url, params=params, scope=scope)
        except Exception as exc:  # 429 由 HTTP 层抛上来，这里只负责熔断与降级
            code = getattr(getattr(exc, "response", None), "status_code", None)
            if code == 429:
                self.consecutive_429 += 1
                if self.consecutive_429 >= 6:
                    self.exhausted = True
                raise LookupError(
                    f"OpenAlex 429（连续 {self.consecutive_429} 次），本轮按未核验降级"
                ) from exc
            raise
        self.consecutive_429 = 0
        return data

    def _auth(self, params: dict[str, Any]) -> dict[str, Any]:
        out = oa_params(params)
        if self.mailto:
            out["mailto"] = self.mailto
        if self.api_key:
            out["api_key"] = self.api_key
        return out

    def search_papers(self, query: str, limit: int = 20) -> list[PaperRecord]:
        spend_call(self.budget, self.http, "max_searches")
        params: dict[str, Any] = {"search": query, "per-page": limit}
        data = self.http.get_json(f"{OPENALEX_BASE}/works", params=self._auth(params))
        return [self._to_paper(item) for item in data.get("results", [])]

    @staticmethod
    def _author_record(author: dict[str, Any], fallback_name: str = "") -> dict[str, Any]:
        institutions: list[str] = []
        for inst in author.get("last_known_institutions") or []:
            inst_name = inst.get("display_name", "")
            if inst_name:
                institutions.append(inst_name)
        # 档案里还记着这位作者历年任职过的机构（affiliations[].institution）。
        # 只比"现职"会把正常跳槽的人全判成异常，所以把历史机构一起收进来。
        history: list[str] = []
        for entry in author.get("affiliations") or []:
            inst_name = ((entry or {}).get("institution") or {}).get("display_name", "")
            if inst_name:
                history.append(inst_name)
        for inst_name in history:
            if inst_name not in institutions:
                institutions.append(inst_name)
        return {
            "display_name": author.get("display_name", fallback_name),
            "author_id": (author.get("id") or "").rsplit("/", 1)[-1],
            "orcid": author.get("orcid") or "",
            "affiliation": institutions[0] if institutions else "",
            "affiliations": institutions,
            "affiliation_history": history,
            "paper_count": int(author.get("works_count") or 0),
            "h_index": int((author.get("summary_stats") or {}).get("h_index") or 0),
            "citation_count": int(author.get("cited_by_count") or 0),
        }

    def lookup_author(self, name: str) -> dict[str, Any]:
        """查作者：返回 OpenAlex 作者档案（display_name / orcid / affiliation）。

        用于身份核验锚点；查不到时抛异常，由调用方降级为"未核验"。
        单独计 max_identity_calls 额度，避免把引文采集预算吃光。
        """
        spend_call(self.budget, self.http, "max_identity_calls")
        params: dict[str, Any] = {"filter": f"display_name.search:{name}", "per-page": 1}
        # 作者档案属「个人信息获取」，单独的分路口径
        data = self._get(f"{OPENALEX_BASE}/authors", self._auth(params), scope="profile")
        results = data.get("results") or []
        if not results:
            raise LookupError(f"OpenAlex 未找到作者: {name}")
        return self._author_record(results[0], fallback_name=name)

    def lookup_author_by_id(self, author_id: str) -> dict[str, Any]:
        """按 OpenAlex author id 取计量，避免常见姓名的同名错配。

        额度只在"真的发出请求"时扣：缓存命中不占配额，否则 cache-only 轮里
        额度会被缓存复用耗光，把调查截断在半路。
        """
        bare = str(author_id or "").rsplit("/", 1)[-1]
        if not bare:
            raise LookupError("OpenAlex author id 为空")
        # 只记一笔：缓存命中记 free（不占配额），真发出去才扣额度并计数。
        # 原实现在请求前先 spend_call 一次、真发时再扣一次，同一请求记两笔账，
        # 导致 454 次真实身份请求被记成"已用 1200"（2026-12-20 实跑核对）。
        data = self._get(f"{OPENALEX_BASE}/authors/{bare}", self._auth({}), scope="profile")
        if getattr(self.http, "last_was_cached", False):
            self.budget.spend("max_identity_calls", 1, free=True)
        else:
            self.http.identity_live_requests = (
                int(getattr(self.http, "identity_live_requests", 0)) + 1
            )
            try:
                self.budget.spend("max_identity_calls", 1)
            except BudgetExceeded as exc:
                # 额度用尽不再往下查，但已判出的证据照常保留，不整轮中断。
                raise LookupError(f"身份核验额度已用尽: {exc}") from exc
        if not isinstance(data, dict) or not data.get("display_name"):
            raise LookupError(f"OpenAlex 未找到作者: {author_id}")
        return self._author_record(data)

    def citations(self, work_id: str, offset: int = 0, limit: int = 100) -> list[CitationSource]:
        spend_call(self.budget, self.http, "max_searches")
        bare_id = work_id.rsplit("/", 1)[-1]
        params: dict[str, Any] = {
            "filter": f"cites:{bare_id}",
            "per-page": limit,
            "page": offset // limit + 1,
        }
        data = self.http.get_json(f"{OPENALEX_BASE}/works", params=self._auth(params))
        return [self._to_source(item) for item in data.get("results", [])]

    @staticmethod
    def _to_paper(item: dict[str, Any]) -> PaperRecord:
        details = [
            {
                "name": a.get("raw_author_name") or (a.get("author") or {}).get("display_name") or "",
                "display_name": (a.get("author") or {}).get("display_name"),
                "id": (a.get("author") or {}).get("id"),
                "source": "OA",
                "orcid": (a.get("author") or {}).get("orcid"),
                "institutions": [
                    i["display_name"] for i in a.get("institutions") or [] if i.get("display_name")
                ],
                "corresponding": bool(a.get("is_corresponding")),
            }
            for a in item.get("authorships") or []
        ]
        authors = [
            " ".join(reversed(a["name"].split(", "))) if a["name"].count(", ") == 1 else a["name"]
            for a in details
        ]
        institutions = [org for a in details for org in a["institutions"]]
        locations = [
            {
                "source": "OA",
                "work_type": item.get("type"),
                "doi": normalize_doi(item.get("doi")),
                **{key: loc.get(key) for key in ("landing_page_url", "pdf_url", "version")},
            }
            for loc in item.get("locations") or [item.get("primary_location")]
            if loc
        ]
        best_oa = (item.get("best_oa_location") or {}).get("pdf_url") or next(
            (loc["pdf_url"] for loc in locations if loc["pdf_url"]), ""
        )
        primary = item.get("primary_location") or {}
        source = (primary.get("source") or {}).get("display_name") or ""
        pid = (item.get("id") or "").rsplit("/", 1)[-1]
        return PaperRecord(
            paper_id=pid,
            source_ids={"OA": [pid]},
            citation_counts={"OA": int(item["cited_by_count"])}
            if item.get("cited_by_count") is not None
            else {},
            author_details=details,
            locations=locations,
            title=item.get("title") or item.get("display_name") or "",
            year=int(item.get("publication_year") or 0),
            venue=source,
            doi=normalize_doi(item.get("doi")),
            source="openalex",
            authors=authors,
            institutions=[i for i in institutions if i],
            citation_count=int(item.get("cited_by_count") or 0),
            arxiv_url=(item.get("ids") or {}).get("arxiv") or "",
            best_oa_location=best_oa,
            is_review=(item.get("type") or "") == "review",
        )

    @classmethod
    def _to_source(cls, item: dict[str, Any]) -> CitationSource:
        paper = cls._to_paper(item)
        return CitationSource(
            source_id=paper.paper_id,
            title=paper.title,
            year=paper.year,
            doi=paper.doi,
            locations=paper.locations,
            author_details=paper.author_details,
            source_ids=paper.source_ids,
            url=item.get("id") or "",
            open_access_pdf=paper.open_access_pdf,
            best_oa_location=paper.best_oa_location,
            openalex_id=paper.paper_id,
            authors=paper.authors,
            venue=paper.venue,
        )
