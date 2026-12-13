"""人工下载语料（manual corpus）装载。

用途：不依赖任何在线接口，把 `examples/manual/citlist/downloads.csv` 与本地 PDF
直接装配成"代表作 × 来源"结构，让定位/判定/聚合/报告在真实文献上跑通。

口径：
- 只收 `status ∈ {ok, manual_ok}` 且本地文件存在的行；
- 用 `pdf_health.json` 剔除结构损坏（截断、无 EOF、打不开）的文件，
  这些行单独计 `pdf_corrupt`，不得混入"成功获取全文"；
- 版本归一交给 `dedup_sources`（同标题重复文件合并）；
- 引用者作者名只在提供了 `authors.csv` 侧表时填入，否则留空并如实标未核验，
  不从 PDF 元数据臆测作者。
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..judgment.dedup import dedup_sources
from ..schemas import CitationSource, PaperRecord, RepresentativePaper, ScholarProfile

USABLE_STATUS = {"ok", "manual_ok"}


@dataclass
class ManualCorpus:
    representatives: list[RepresentativePaper]
    pairs: list[tuple[PaperRecord, list[CitationSource]]]
    fixture_map: dict[str, str]
    stats: dict[str, int] = field(default_factory=dict)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return [dict(row) for row in csv.DictReader(handle)]


def _corrupt_files(health_path: Path | None) -> set[str]:
    if not health_path or not health_path.exists():
        return set()
    rows = json.loads(health_path.read_text(encoding="utf-8"))
    corrupt: set[str] = set()
    for row in rows if isinstance(rows, list) else []:
        name = str(row.get("file", ""))
        if not name:
            continue
        if row.get("has_eof") is False or row.get("err"):
            corrupt.add(name)
    return corrupt


def _author_sidecar(path: Path | None) -> dict[tuple[str, str], tuple[list[str], str]]:
    """可选侧表 authors.csv：rep,idx,authors（分号分隔）,authors_from（可选）。

    authors_from 缺省视为书目元数据；若作者是从 PDF 首页抄的，写 pdf_first_page，
    报告里据此区分"元数据作者表"和"首页署名"两种锚点。
    """
    if not path or not path.exists():
        return {}
    table: dict[tuple[str, str], tuple[list[str], str]] = {}
    for row in _read_csv(path):
        names = [n.strip() for n in str(row.get("authors", "")).replace(";", "|").split("|")]
        names = [n for n in names if n]
        label = str(row.get("authors_from", "") or "").strip()
        table[(str(row.get("rep", "")), str(row.get("idx", "")))] = (
            names,
            label or ("bibliographic_metadata" if names else ""),
        )
    return table


def load_manual_corpus(manual: dict[str, Any], profile: ScholarProfile) -> ManualCorpus:
    """按配置装配人工下载语料。配置缺项直接报错，不做默认猜测。"""
    citlist = Path(str(manual.get("citlist", "")))
    fulltext_dir = Path(str(manual.get("fulltext_dir", "")))
    if not citlist.exists():
        raise RuntimeError(f"manual.citlist 不存在: {citlist}")
    if not fulltext_dir.exists():
        raise RuntimeError(f"manual.fulltext_dir 不存在: {fulltext_dir}")
    reps_cfg: dict[str, dict[str, Any]] = manual.get("representatives") or {}
    if not reps_cfg:
        raise RuntimeError("manual.representatives 为空：无法把语料映射到代表作")

    health_path = manual.get("health")
    corrupt = _corrupt_files(Path(str(health_path)) if health_path else None)
    authors_table = _author_sidecar(
        Path(str(manual["authors_csv"])) if manual.get("authors_csv") else None
    )

    rows = _read_csv(citlist)
    stats = {
        "rows_total": len(rows),
        "rows_usable": 0,
        "pdf_corrupt": 0,
        "file_missing": 0,
        "status_rejected": 0,
    }

    representatives: list[RepresentativePaper] = []
    papers: dict[str, PaperRecord] = {}
    for key, info in reps_cfg.items():
        paper = PaperRecord(
            paper_id=f"rep-{key}",
            title=str(info.get("title", "")),
            year=int(info.get("year", 0)),
            venue=str(info.get("venue", "")),
            doi=str(info.get("doi", "")),
            authors=[str(a) for a in (info.get("authors") or [])],
            is_whitelist=True,
            source="manual",
        )
        papers[key] = paper
        representatives.append(
            RepresentativePaper(
                paper=paper,
                score=0.0,
                components={},
                stability=1.0,
                selected=True,
            )
        )

    by_rep: dict[str, list[CitationSource]] = {key: [] for key in reps_cfg}
    fixture_map: dict[str, str] = {}
    for row in rows:
        rep = str(row.get("rep", ""))
        if rep not in by_rep:
            continue
        if str(row.get("status", "")) not in USABLE_STATUS:
            stats["status_rejected"] += 1
            continue
        filename = str(row.get("file", ""))
        path = fulltext_dir / filename
        if not filename or not path.exists():
            stats["file_missing"] += 1
            continue
        if filename in corrupt:
            stats["pdf_corrupt"] += 1
            continue
        source_id = f"{rep}-{int(row.get('idx') or 0):02d}"
        authors, authors_from = authors_table.get(
            (rep, str(row.get("idx", ""))), ([], "")
        )
        by_rep[rep].append(
            CitationSource(
                source_id=source_id,
                title=str(row.get("title", "")),
                year=int(row.get("year") or 0),
                doi=str(row.get("doi", "")),
                read_version="published",
                url=str(row.get("pdfUrl", "")),
                open_access_pdf=str(row.get("pdfUrl", "")),
                authors=authors,
                authors_from=authors_from,
                venue=str(row.get("venue", "")),
            )
        )
        fixture_map[source_id] = str(path.resolve())

    pairs: list[tuple[PaperRecord, list[CitationSource]]] = []
    for key, paper in papers.items():
        sources = dedup_sources(by_rep[key])
        if sources:
            pairs.append((paper, sources))
            stats["rows_usable"] += len(sources)

    if not pairs:
        raise RuntimeError(
            "人工语料为空：检查 manual.citlist / manual.fulltext_dir / pdf_health 过滤条件"
        )
    if not profile.name:
        raise RuntimeError("scholar.name 为空")

    return ManualCorpus(
        representatives=representatives,
        pairs=pairs,
        fixture_map=fixture_map,
        stats=stats,
    )
