"""Semantic Scholar 与 OpenAlex 的最小客户端。

只负责“取数 + 映射成契约对象”，不做消歧与去重。分页、限流、退避由 HttpClient 负责。
"""

from __future__ import annotations

import os
from typing import Any

from ..schemas import CitationSource, PaperRecord
from ..utils.http import HttpClient
from .budget import Budget

S2_BASE = "https://api.semanticscholar.org/graph/v1"
OPENALEX_BASE = "https://api.openalex.org"

S2_PAPER_FIELDS = (
    "title,year,venue,externalIds,authors,citationCount,openAccessPdf,"
    "abstract,publicationVenue,publicationTypes,contexts,isInfluential"
)


def _first_not_none(*values: Any) -> Any:
    for value in values:
        if value:
            return value
    return None


class SemanticScholarClient:
    def __init__(self, http: HttpClient, budget: Budget, api_key: str | None = None) -> None:
        self.http = http
        self.budget = budget
        self.headers = {"x-api-key": api_key} if api_key else {}
        self.api_key = api_key or os.getenv("S2_API_KEY", "")

    def search_papers(self, query: str, limit: int = 20) -> list[PaperRecord]:
        self.budget.spend("max_searches")
        data = self.http.get_json(
            f"{S2_BASE}/paper/search",
            params={"query": query, "limit": limit, "fields": S2_PAPER_FIELDS},
            headers=self.headers,
        )
        return [self._to_paper(item) for item in data.get("data", [])]

    def author_papers(self, author_id: str, limit: int = 100) -> list[PaperRecord]:
        self.budget.spend("max_searches")
        data = self.http.get_json(
            f"{S2_BASE}/author/{author_id}/papers",
            params={"limit": limit, "fields": S2_PAPER_FIELDS},
            headers=self.headers,
        )
        return [self._to_paper(item) for item in data.get("data", [])]

    def lookup_author(self, name: str) -> dict[str, Any]:
        """S2 作者检索：返回 display_name / affiliation / orcid / paper_count。

        S2 的 externalIds 里 ORCID 覆盖高于 OpenAlex，作为第一优先锚点。
        单独计 max_identity_calls 额度，不与引文采集抢 max_searches。
        paper_count 用于 ORCID 交叉校验（名下作品数过少则锚点不可信）。
        """
        self.budget.spend("max_identity_calls")
        data = self.http.get_json(
            f"{S2_BASE}/author/search",
            params={
                "query": name,
                "limit": 1,
                "fields": "name,affiliations,externalIds,paperCount",
            },
            headers=self.headers,
        )
        results = data.get("data") or []
        if not results:
            raise LookupError(f"S2 未找到作者: {name}")
        author = results[0]
        external = author.get("externalIds") or {}
        affiliations = author.get("affiliations") or []
        return {
            "display_name": author.get("name", name),
            "orcid": external.get("ORCID") or "",
            "affiliation": affiliations[0] if affiliations else "",
            "paper_count": int(author.get("paperCount") or 0),
        }

    def citations(
        self, paper_id: str, offset: int = 0, limit: int = 100
    ) -> list[CitationSource]:
        self.budget.spend("max_searches")
        data = self.http.get_json(
            f"{S2_BASE}/paper/{paper_id}/citations",
            params={"offset": offset, "limit": limit, "fields": S2_PAPER_FIELDS},
            headers=self.headers,
        )
        sources: list[CitationSource] = []
        for row in data.get("data", []):
            paper = row.get("citingPaper") or {}
            # 携带引用上下文：全文拿不到时，可用 context 作引用语境兜底
            # S2 citations 接口在每条记录上返回 contexts（复数，str 或 list）
            contexts = row.get("contexts") or row.get("context") or paper.get("contexts") or []
            if isinstance(contexts, str):
                contexts = [contexts] if contexts else []
            source = self._to_source(paper, context=contexts[0] if contexts else "")
            if source is not None:
                sources.append(source)
        return sources

    @staticmethod
    def _to_paper(item: dict[str, Any], context: str = "") -> PaperRecord:
        external = item.get("externalIds") or {}
        oa = (item.get("openAccessPdf") or {}).get("url", "")
        arxiv_id = external.get("ArXiv") or ""
        return PaperRecord(
            paper_id=str(item.get("paperId") or external.get("CorpusId") or ""),
            title=item.get("title") or "",
            year=int(item.get("year") or 0),
            venue=item.get("venue") or "",
            doi=external.get("DOI") or "",
            source="semantic_scholar",
            authors=[a.get("name", "") for a in item.get("authors") or []],
            citation_count=int(item.get("citationCount") or 0),
            abstract=item.get("abstract") or "",
            open_access_pdf=oa,
            arxiv_url=f"https://arxiv.org/abs/{arxiv_id}" if arxiv_id else "",
            citation_context=context,
            is_review="Review" in (item.get("publicationTypes") or []),
        )

    @classmethod
    def _to_source(cls, item: dict[str, Any], context: str = "") -> CitationSource | None:
        if not item.get("paperId"):
            return None
        paper = cls._to_paper(item, context=context)
        return CitationSource(
            source_id=paper.paper_id,
            title=paper.title,
            year=paper.year,
            doi=paper.doi,
            read_version="published" if paper.doi else "preprint",
            url=f"https://www.semanticscholar.org/paper/{paper.paper_id}",
            open_access_pdf=paper.open_access_pdf,
            arxiv_url=paper.arxiv_url,
            s2_id=paper.paper_id,
            authors=paper.authors,
            venue=paper.venue,
        )


class OpenAlexClient:
    def __init__(self, http: HttpClient, budget: Budget, mailto: str | None = None) -> None:
        self.http = http
        self.budget = budget
        self.mailto = mailto or os.getenv("OPENALEX_MAILTO", "")

    def search_papers(self, query: str, limit: int = 20) -> list[PaperRecord]:
        self.budget.spend("max_searches")
        params: dict[str, Any] = {"search": query, "per-page": limit}
        if self.mailto:
            params["mailto"] = self.mailto
        data = self.http.get_json(f"{OPENALEX_BASE}/works", params=params)
        return [self._to_paper(item) for item in data.get("results", [])]

    def lookup_author(self, name: str) -> dict[str, str]:
        """查作者：返回 OpenAlex 作者档案（display_name / orcid / affiliation）。

        用于身份核验锚点；查不到时抛异常，由调用方降级为"未核验"。
        单独计 max_identity_calls 额度，避免把引文采集预算吃光。
        """
        self.budget.spend("max_identity_calls")
        params: dict[str, Any] = {"filter": f"display_name.search:{name}", "per-page": 1}
        if self.mailto:
            params["mailto"] = self.mailto
        data = self.http.get_json(f"{OPENALEX_BASE}/authors", params=params)
        results = data.get("results") or []
        if not results:
            raise LookupError(f"OpenAlex 未找到作者: {name}")
        author = results[0]
        institutions: list[str] = []
        for inst in author.get("last_known_institutions") or []:
            inst_name = inst.get("display_name", "")
            if inst_name:
                institutions.append(inst_name)
        return {
            "display_name": author.get("display_name", name),
            "orcid": author.get("orcid") or "",
            "affiliation": institutions[0] if institutions else "",
        }

    def citations(self, work_id: str, offset: int = 0, limit: int = 100) -> list[CitationSource]:
        self.budget.spend("max_searches")
        bare_id = work_id.rsplit("/", 1)[-1]
        params: dict[str, Any] = {"filter": f"cites:{bare_id}", "per-page": limit, "page": offset // limit + 1}
        if self.mailto:
            params["mailto"] = self.mailto
        data = self.http.get_json(f"{OPENALEX_BASE}/works", params=params)
        return [self._to_source(item) for item in data.get("results", [])]

    @staticmethod
    def _to_paper(item: dict[str, Any]) -> PaperRecord:
        authorships = item.get("authorships") or []
        authors = [a.get("author", {}).get("display_name", "") for a in authorships]
        institutions: list[str] = []
        for authorship in authorships:
            institutions.extend(i.get("display_name", "") for i in authorship.get("institutions") or [])
        best_oa = (item.get("best_oa_location") or {}).get("pdf_url") or ""
        primary = item.get("primary_location") or {}
        source = (primary.get("source") or {}).get("display_name") or ""
        return PaperRecord(
            paper_id=(item.get("id") or "").rsplit("/", 1)[-1],
            title=item.get("title") or item.get("display_name") or "",
            year=int(item.get("publication_year") or 0),
            venue=source,
            doi=(item.get("doi") or "").replace("https://doi.org/", ""),
            source="openalex",
            authors=authors,
            institutions=[i for i in institutions if i],
            citation_count=int(item.get("cited_by_count") or 0),
            abstract=item.get("abstract_inverted_index") and "" or "",
            open_access_pdf=best_oa,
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
            read_version="published" if paper.doi else "preprint",
            url=item.get("id") or "",
            open_access_pdf=paper.open_access_pdf,
            best_oa_location=paper.best_oa_location,
            openalex_id=paper.paper_id,
            authors=paper.authors,
            venue=paper.venue,
        )
