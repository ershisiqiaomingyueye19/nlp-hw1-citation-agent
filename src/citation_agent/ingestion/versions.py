"""在所有代表作间统一论文键。先合并强标识，再尝试作者与题名匹配。"""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from dataclasses import replace
from urllib.parse import urlsplit

from ..schemas import CitationSource, PaperRecord
from ..utils.text import normalize_title as norm
from .citations import dedup_key
from .clients import normalize_doi


def arxiv_id(p: PaperRecord) -> str:
    value = p.arxiv_url or (" ".join([p.doi] + [loc.get("landing_page_url") or "" for loc in p.locations]))
    match = re.search(
        r"(?:arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.|^)(\d{4}\.\d{4,5})", value, re.IGNORECASE
    )
    return match[1] if match else ""


def _published_doi(paper):
    if any(v.get("work_type") in {"preprint", "other"} for v in paper.locations):
        return ""
    return paper.doi if not paper.doi.startswith("10.48550/arxiv.") else ""


def _combine(rows):
    primary = min(
        rows,
        key=lambda p: (not _published_doi(p), not p.doi, not p.venue, p.source != "openalex", p.paper_id),
    )
    ids = defaultdict(list)
    counts = {}
    locations, details = [], []
    for p in rows:
        for source, identifiers in p.source_ids.items():
            ids[source].extend(i for i in identifiers if i and i not in ids[source])
        for source, count in p.citation_counts.items():
            counts[source] = max(counts.get(source, 0), count)
        for dest, items in [(locations, p.locations), (details, p.author_details)]:
            dest.extend(x for x in items if x not in dest)
    arxiv = next((arxiv_id(p) for p in rows if arxiv_id(p)), "")
    key = dedup_key(primary.doi, primary.title, primary.year)
    if not primary.doi and arxiv:
        key = f"arxiv:{arxiv}"
    if not primary.doi and not arxiv and primary.authors:
        key += ":" + norm(primary.authors[0])

    def first(attr):
        return next((getattr(p, attr) for p in [primary, *rows] if getattr(p, attr)), "")

    return replace(
        primary,
        dedup_key=key,
        source_ids=dict(ids),
        citation_counts=counts,
        citation_count=counts.get("OA", counts.get("S2", primary.citation_count)),
        locations=locations,
        author_details=details,
        authors=first("authors") or [],
        venue=first("venue"),
        institutions=list(dict.fromkeys(org for p in rows for org in p.institutions)),
        open_access_pdf=first("open_access_pdf"),
        best_oa_location=first("best_oa_location"),
        arxiv_url=f"https://arxiv.org/abs/{arxiv}" if arxiv else first("arxiv_url"),
        is_review=any(p.is_review for p in rows),
        # 同一篇论文的多个版本可能各自带 S2 片段：合并去重，任一处标记影响力即算
        s2_contexts=list(
            dict.fromkeys(c for p in rows for c in p.s2_contexts if c)
        ),
        s2_intents=list(dict.fromkeys(i for p in rows for i in p.s2_intents if i)),
        s2_influential=any(p.s2_influential for p in rows),
    )


def _preprint_team_match(a: PaperRecord, b: PaperRecord) -> bool:
    """仅补充同题、相邻年份的预印本与正式版。容许首位姓名倒序或名字缩写。"""
    if not (arxiv_id(a) or arxiv_id(b)) or bool(_published_doi(a)) == bool(_published_doi(b)):
        return False
    if len(a.authors) != len(b.authors) or len(a.authors) < 5:
        return False
    left, right = a.authors[0].split(), b.authors[0].split()
    if len(left) < 2 or len(right) < 2:
        return False
    first_matches = norm(a.authors[0]) in {norm(b.authors[0]), norm(" ".join(reversed(right)))}
    abbreviated = (
        norm(left[-1]) == norm(right[-1])
        and norm(left[0])[:1] == norm(right[0])[:1]
        and min(len(norm(left[0])), len(norm(right[0]))) == 1
    )
    shared = (set(map(norm, a.authors)) & set(map(norm, b.authors))) - {""}
    return (first_matches or abbreviated) and len(shared) * 3 >= 2 * len(a.authors)


def merge_papers(records: list[PaperRecord]) -> list[PaperRecord]:
    parent = list(range(len(records)))
    published = [{_published_doi(p)} - {""} for p in records]

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(left, right):
        left, right = find(left), find(right)
        if left != right:
            parent[right] = left
            published[left].update(published[right])

    strong = {}
    for i, paper in enumerate(records):
        keys = [(src, pid) for src, ids in paper.source_ids.items() for pid in ids if pid]
        if paper.doi:
            keys.append(("doi", paper.doi))
        for loc in paper.locations:
            # 正式版的元数据若明确指向另一个投稿版本，可直接连回该预印本。
            alt = normalize_doi(loc.get("landing_page_url"))
            if alt.startswith("10.") and loc.get("version") == "submittedVersion":
                keys.append(("doi", alt))
        if arxiv_id(paper):
            keys.append(("arxiv", arxiv_id(paper)))
        for key in keys:
            union(strong.setdefault(key, i), i)

    # 同名且同一首位作者，最多相差一年。无 DOI 记录不能串起两个不同正式 DOI。
    weak = defaultdict(list)
    for i, p in enumerate(records):
        if p.title and p.year and p.authors and norm(p.authors[0]):
            key = norm(p.title)
            for j in weak[key]:
                previous = records[j]
                if abs(p.year - previous.year) > 1 or len(published[find(i)] | published[find(j)]) > 1:
                    continue
                first_matches = norm(p.authors[0]) == norm(previous.authors[0])
                # 两个 DOI 同题时再核全体作者。会议附属材料有时多列一个机构作者。
                if p.doi and previous.doi and p.doi != previous.doi:
                    a, b = set(map(norm, p.authors)), set(map(norm, previous.authors))
                    same_team = a == b or (len(a & b) >= 3 and (a < b or b < a) and len(a ^ b) == 1)
                    if not same_team and not _preprint_team_match(p, previous):
                        continue
                elif not first_matches:
                    continue
                if find(i) != find(j):
                    union(j, i)
            weak[key].append(i)

    groups = defaultdict(list)
    for i, paper in enumerate(records):
        groups[find(i)].append(paper)
    return [_combine(rows) for rows in groups.values()]


def as_source(p: PaperRecord, observed: set[str]) -> CitationSource:
    # B 用 source_id 拼本地文件名，原 DOI 中的冒号和斜杠不能直接传入。
    identifier = hashlib.sha256(p.dedup_key.encode()).hexdigest()[:24]
    landing = next((v["landing_page_url"] for v in p.locations if v.get("landing_page_url")), "")
    return CitationSource(
        source_id=f"src-{identifier}",
        dedup_key=p.dedup_key,
        title=p.title,
        year=p.year,
        authors=p.authors,
        venue=p.venue,
        doi=p.doi,
        url=f"https://doi.org/{p.doi}" if p.doi else landing,
        open_access_pdf=p.open_access_pdf,
        best_oa_location=p.best_oa_location,
        arxiv_url=p.arxiv_url,
        s2_id=p.source_ids.get("S2", [""])[0],
        openalex_id=p.source_ids.get("OA", [""])[0],
        source_ids=p.source_ids,
        locations=p.locations,
        author_details=p.author_details,
        observed_in=sorted(observed),
        # 作者名单来自书目元数据：身份核验据此走 paper_author_list 锚点，
        # 不必再按姓名去公开库检索（那是同名混淆的主要来源）。
        authors_from="bibliographic_metadata" if p.author_details or p.authors else "",
        s2_contexts=list(p.s2_contexts),
        s2_intents=list(p.s2_intents),
        s2_influential=p.s2_influential,
    )


def mark_read_version(source: CitationSource, url: str) -> None:
    """只按下载成功的 URL 和该链接的版本元数据回填，不能从来源有 DOI 推断所读版本。"""
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"}:
        return
    source.url = url
    host = (parsed.hostname or "").lower()
    versions = {v.get("version") for v in source.locations if v.get("pdf_url") == url}
    if host == "arxiv.org" or host.endswith(".arxiv.org"):
        source.read_version = "preprint"
    elif host in {"aclanthology.org", "proceedings.mlr.press"}:
        source.read_version = "published"
    elif len(versions - {None, ""}) == 1:
        label = next(iter(versions - {None, ""}))
        source.read_version = {
            "publishedVersion": "published",
            "acceptedVersion": "accepted",
            "submittedVersion": "submitted",
        }.get(label, "unknown")
    else:
        source.read_version = "unknown"
