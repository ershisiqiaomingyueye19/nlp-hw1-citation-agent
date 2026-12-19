"""Clarivate Web of Science 客户端（可选源，默认不启用）。

为什么单独一个文件：WoS 的授权、配额、字段名都和 OpenAlex/S2 不一样，混进 clients.py
会让"哪些请求打到哪个站点"变得不清楚。这里只做两件事：把 `q=` 查询翻译成
`PaperRecord`/`CitationSource`，其余（限流、重试、快照、预算）交给 HttpClient 与
SnapshotClient 那套，和别的源完全一致。

**当前状态：未联调，默认关闭。**
- 需要机构订阅密钥 `CLARIVATE_API_KEY`（Starter API 的 `X-ApiKey`），仓库不带任何密钥。
- 打开方式：配置 `sources.clarivate.enabled: true`，或在网页设置页勾选；没有密钥时
  程序不会发请求，只在决策日志里写明"未配置密钥，跳过"，其余源照常跑。
- 施引检索沿用 WoS 高级检索的 `CITING` 字段写法。不同订阅端点若语法不同，改
  `clarivate.citing_query` 模板即可，不必改代码；模板里 `{uid}` / `{doi}` 会被替换。

Starter API 文档口径（2024 版）：`GET {base}/documents?q=...&db=WOS&limit=&page=`，
返回 `{"metadata": {...}, "hits": [...]}`，单条 hit 形如::

    {"uid": "WOS:000123456700001",
     "title": "...",
     "names": {"authors": [{"displayName": "Chen, Lu", "wosStandard": "Chen, L."}]},
     "source": {"sourceTitle": "...", "publishYear": 2021},
     "identifiers": {"doi": "10.xxxx/yyy"},
     "citations": [{"citingArticles": 12}]}

字段名按上面这套解析；解析不到的字段一律留空，不猜。
"""

from __future__ import annotations

import os
from typing import Any

from ..schemas import PaperRecord
from ..utils.http import HttpClient
from .budget import Budget, spend_call
from .clients import normalize_doi

STARTER_BASE = "https://api.clarivate.com/apis/wos-starter/v1"
RECORD_URL = "https://www.webofscience.com/wos/woscc/full-record/{uid}"


def _first_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    return None


def citation_count(hit: dict[str, Any]) -> int | None:
    """从 hit 里取被引数。

    不同端点把它放在 `citations`（列表，元素带 citingArticles 或 count）或顶层
    `citationCount`，这里按"能认出来就用、认不出就 None"处理——宁缺勿猜。
    """
    for key in ("citationCount", "timesCited"):
        value = _first_int(hit.get(key))
        if value is not None:
            return value
    raw = hit.get("citations")
    if isinstance(raw, int):
        return raw
    if isinstance(raw, list):
        for row in raw:
            if isinstance(row, dict):
                for name in ("citingArticles", "count", "citingArticleCount"):
                    value = _first_int(row.get(name))
                    if value is not None:
                        return value
            else:
                value = _first_int(row)
                if value is not None:
                    return value
    return None


class ClarivateClient:
    """WoS Starter API 的最小封装：查文献、按作者查、按施引关系查。"""

    def __init__(
        self,
        http: HttpClient,
        budget: Budget,
        api_key: str | None = None,
        base_url: str | None = None,
        limit: int = 50,
    ) -> None:
        self.http = http
        self.budget = budget
        self.api_key = api_key or os.getenv("CLARIVATE_API_KEY", "")
        self.base_url = (base_url or STARTER_BASE).rstrip("/")
        self.limit = max(1, int(limit))

    @property
    def available(self) -> bool:
        return bool(self.api_key)

    # ---------------------------------------------------------------- 取数
    def _documents(self, query: str, limit: int | None = None, page: int = 1) -> list[dict[str, Any]]:
        if not self.available:
            raise LookupError("Clarivate 未配置 CLARIVATE_API_KEY")
        spend_call(self.budget, self.http, "max_searches")
        data = self.http.get_json(
            f"{self.base_url}/documents",
            params={"q": query, "db": "WOS", "limit": int(limit or self.limit), "page": page},
            headers={"X-ApiKey": self.api_key, "Accept": "application/json"},
        )
        hits = (data or {}).get("hits") or []
        return [row for row in hits if isinstance(row, dict)]

    def search(self, query: str, limit: int | None = None) -> list[PaperRecord]:
        return [p for p in (self._to_paper(hit) for hit in self._documents(query, limit)) if p]

    def author_documents(self, name: str, limit: int | None = None) -> list[PaperRecord]:
        """按作者姓名查（`AU=`）。姓名写法由调用方给，本函数不做同名消歧。"""
        return self.search(f'AU=("{name}")', limit)

    def citing_papers(
        self,
        *,
        uid: str = "",
        doi: str = "",
        template: str = "CITING:({uid})",
        doi_template: str = "CITING:(DOI:{doi})",
        limit: int | None = None,
    ) -> list[PaperRecord]:
        """查施引文献。uid 优先；没有 uid 时按 DOI 模板查（模板可配，见模块说明）。"""
        if uid:
            query = template.format(uid=uid, doi=normalize_doi(doi))
        elif doi:
            query = doi_template.format(uid=uid, doi=normalize_doi(doi))
        else:
            return []
        papers: list[PaperRecord] = []
        for hit in self._documents(query, limit):
            paper = self._to_paper(hit)
            if paper is not None:
                papers.append(paper)
        return papers

    # ---------------------------------------------------------------- 映射
    @staticmethod
    def _to_paper(hit: dict[str, Any]) -> PaperRecord | None:
        uid = str(hit.get("uid") or "").strip()
        title = str(hit.get("title") or "").strip()
        if not uid or not title:
            return None
        source = hit.get("source") or {}
        year_raw = source.get("publishYear") or hit.get("publishYear") or 0
        try:
            year = int(year_raw)
        except (TypeError, ValueError):
            year = 0
        authors = []
        for row in (hit.get("names") or {}).get("authors") or []:
            if not isinstance(row, dict):
                continue
            name = row.get("displayName") or row.get("wosStandard") or ""
            if name:
                authors.append(str(name))
        identifiers = hit.get("identifiers") or {}
        doi = normalize_doi(identifiers.get("doi"))
        cited = citation_count(hit)
        return PaperRecord(
            paper_id=uid,
            source_ids={"WOS": [uid]},
            citation_counts={"WOS": cited} if cited is not None else {},
            title=title,
            year=year,
            venue=str(source.get("sourceTitle") or ""),
            doi=doi,
            source="clarivate",
            authors=authors,
            citation_count=cited or 0,
            locations=[{"source": "WOS", "landing_page_url": RECORD_URL.format(uid=uid)}],
        )
