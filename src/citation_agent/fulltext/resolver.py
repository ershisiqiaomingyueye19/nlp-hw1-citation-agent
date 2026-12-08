"""全文获取：五跳回退 + 原因码 + no_fulltext 桶。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..ingestion.budget import Budget
from ..schemas import CitationSource
from ..utils.http import HttpClient, HttpError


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


class FulltextResolver:
    def __init__(
        self,
        config: dict,
        http: HttpClient | None,
        budget: Budget,
        download_dir: str | Path = "data/fulltext",
    ) -> None:
        self.config = config
        self.http = http
        self.budget = budget
        self.download_dir = Path(download_dir)
        self.download_dir.mkdir(parents=True, exist_ok=True)

    def resolve(self, source: CitationSource, fixture_path: str | None = None) -> FulltextResult:
        """fixture_path 用于离线 smoke test；真实运行走五跳。"""
        if fixture_path and Path(fixture_path).exists():
            return FulltextResult(
                source_id=source.source_id,
                status="fulltext",
                path=str(fixture_path),
                attempts=[FetchAttempt("fixture", fixture_path, "success")],
            )

        attempts: list[FetchAttempt] = []
        for strategy, url in candidate_locations(source):
            if self.http is None:
                attempts.append(FetchAttempt(strategy, url, "skipped", "no_http_client"))
                continue
            try:
                self.budget.spend("max_downloads")
                content, content_type = self.http.get_bytes(url)
            except HttpError as exc:
                reason = "paywall" if exc.status in (401, 402, 403) else "network"
                attempts.append(FetchAttempt(strategy, url, "failed", f"{reason}:{exc.status}"))
                continue
            if not content:
                attempts.append(FetchAttempt(strategy, url, "failed", "empty_body"))
                continue
            suffix = ".pdf" if ("pdf" in content_type or url.lower().endswith(".pdf")) else ".bin"
            target = self.download_dir / f"{source.source_id}{suffix}"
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
