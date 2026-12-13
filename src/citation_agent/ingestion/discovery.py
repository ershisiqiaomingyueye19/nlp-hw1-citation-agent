"""由题名和论文署名发现作者档案；档案只提供候选，每篇仍须消歧。"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from ..schemas import PaperRecord, ScholarProfile
from ..utils.text import normalize_title as norm
from .clients import OPENALEX_BASE as OA
from .clients import S2_BASE as S2
from .clients import OpenAlexClient, SemanticScholarClient, normalize_doi
from .snapshots import SnapshotClient

OA_FIELDS = "id,title,publication_year,authorships,doi,ids,primary_location,locations,cited_by_count,type"
S2_FIELDS = "title,year,authors,externalIds,venue,citationCount,url,openAccessPdf"


def date_filter(start, end):
    return f"from_publication_date:{start}-01-01,to_publication_date:{end}-12-31"


def _xml(content):
    try:
        return ET.fromstring(content or "")
    except ET.ParseError:
        return ET.Element("empty")


def _dblp(client, pid, anchor, profile):
    """校验档案中的 DOI 和逐篇作者 PID，排除重复收录的 CoRR 版本。"""
    root = _xml(client.get(f"https://dblp.org/pid/{pid}.xml", plain=True))
    if not any(normalize_doi(e.text) == anchor for e in root.findall("./r/*/ee")):
        return []
    papers = []
    for entry in root.findall("./r/*"):
        year = entry.findtext("year", "")
        if not year.isdigit() or not profile.year_from <= int(year) <= profile.year_to:
            continue
        people = entry.findall("author")
        if not any(a.get("pid") == pid for a in people) or entry.findtext("journal") == "CoRR":
            continue
        key = entry.get("key")
        title = entry.find("title")
        if not key or title is None:
            continue
        doi = next((normalize_doi(e.text) for e in entry.findall("ee") if "doi.org/" in (e.text or "")), "")
        papers.append(
            PaperRecord(
                paper_id=key,
                source="dblp",
                title="".join(title.itertext()).strip().rstrip("."),
                year=int(year),
                authors=[re.sub(r" \d{4}$", "", a.text or "") for a in people],
                doi=doi,
                source_ids={"DBLP": [key]},
                venue=entry.findtext("booktitle") or entry.findtext("journal") or "",
                locations=[{"source": "DBLP", "landing_page_url": f"https://dblp.org/rec/{key}"}],
            )
        )
    return papers


def discover(client: SnapshotClient, profile: ScholarProfile, options, record):
    names = {norm(n) for n in [profile.name, *profile.name_variants] if n}
    colleagues = {norm(n) for n in profile.collaborators}
    dates = date_filter(profile.year_from, profile.year_to)
    anchor = normalize_doi(options.get("anchor_doi"))
    records = []
    checked = set()
    homepage = (client.get(profile.homepage, plain=True) if profile.homepage else None) or ""
    titles = re.findall(
        r"<li>\s*<p>\s*<b>(.*?)</b>",
        re.sub(r"<!--.*?-->", "", homepage, flags=re.DOTALL),
        re.IGNORECASE | re.DOTALL,
    )
    listed = {norm(html.unescape(re.sub("<[^>]+>", "", t))) for t in titles}

    def keep(p):
        if p.paper_id and p.title and profile.year_from <= p.year <= profile.year_to:
            records.append(p)

    def by_author(ids, label, must_match=False):
        ids = sorted({i.rsplit("/", 1)[-1] for i in ids if i} - checked)
        if not ids:
            return
        checked.update(ids)
        params = {
            "filter": f"author.id:{'|'.join(ids)},{dates}",
            "select": OA_FIELDS,
            "sort": "publication_date:asc",
        }
        for raw in client.pages("OA", OA + "/works", params, options, label):
            p = OpenAlexClient._to_paper(raw)
            if not must_match or any(norm(a) in names for a in p.authors):
                keep(p)

    raw = client.get(OA + "/works/https://doi.org/" + anchor) if anchor else None
    seed = OpenAlexClient._to_paper(raw or {})
    verified = seed.doi == anchor and norm(seed.title) in {norm(t) for t in profile.whitelist_titles}
    people = seed.author_details if verified else []
    matches = [
        a
        for a in people
        if norm(a["name"]) in names and norm(profile.affiliation) in {norm(org) for org in a["institutions"]}
    ]
    if verified:
        keep(seed)
    if len(matches) == 1:
        by_author([matches[0]["id"]], "锚点署名")
    raw = client.get(S2 + "/paper/DOI:" + anchor, {"fields": S2_FIELDS}) if anchor else None
    if raw:
        s2_seed = SemanticScholarClient._to_paper(raw)
        keep(s2_seed)
        authors = [a for a in s2_seed.author_details if norm(a["name"]) in names and a["id"]]
        if len(authors) == 1 and norm(s2_seed.title) in {norm(t) for t in profile.whitelist_titles}:
            for row in client.pages(
                "S2",
                S2 + "/author/" + authors[0]["id"] + "/papers",
                {"fields": S2_FIELDS},
                options,
                "锚点署名",
            ):
                keep(SemanticScholarClient._to_paper(row))

    weak = sum(not colleagues.intersection(map(norm, p.authors)) for p in records)
    conflict = any(a["orcid"] and profile.orcid and not a["orcid"].endswith(profile.orcid) for a in matches)
    missing = {norm(t) for t in profile.whitelist_titles} - {norm(p.title) for p in records}
    if not records or weak or conflict or missing or any(t["stop"] != "end" for t in client.traces):
        before = len(records)
        pid = options.get("dblp_pid")
        if pid and anchor:
            bibliography = _dblp(client, pid, anchor, profile)
            records.extend(bibliography)
            if not bibliography:
                page = client.get(f"https://dblp.org/pid/{pid}.html", plain=True) or ""
                if anchor in page.lower() and profile.orcid and profile.orcid in page:
                    titles = re.findall(r'<span class="title"[^>]*>(.*?)</span>', page, re.DOTALL)
                    listed.update(norm(html.unescape(re.sub("<[^>]+>", "", t))) for t in titles)
        if profile.orcid:
            root = _xml(client.get(f"https://pub.orcid.org/v3.0/{profile.orcid}/works", plain=True))
            listed.update(
                norm(t.text) for t in root.findall(".//{*}work-summary/{*}title/{*}title") if t.text
            )
            owner = client.get(f"{OA}/authors/https://orcid.org/{profile.orcid}") or {}
            if (owner.get("orcid") or "").endswith(profile.orcid) and norm(
                owner.get("display_name")
            ) in names:
                by_author([owner.get("id")], "ORCID 反查")
        by_author([a["id"] for a in people if norm(a["name"]) in colleagues], "合作者共同署名", True)
        record(
            trigger="作者档案可能混入同名或漏收论文",
            observation=f"未命中合作者 {weak} 条，锚点 ORCID 冲突 {conflict}，白名单缺 {len(missing)} 篇",
            action="用 DBLP、ORCID 与已核合作者补查，仅扩充候选",
            before=f"{before} 条",
            after=f"{len(records)} 条，待逐篇消歧",
            phase="resolve",
        )

    # 无 DOI 锚点的学者也可按核实过的标题检索；不把学者姓名当论文标题。
    for title in profile.whitelist_titles:
        if any(norm(title) == norm(p.title) for p in records):
            continue
        result = client.get(OA + "/works", {"search": title, "per_page": 5, "select": OA_FIELDS}) or {}
        for row in result.get("results", []):
            if norm(row.get("title")) == norm(title):
                keep(OpenAlexClient._to_paper(row))
        result = client.get(S2 + "/paper/search/match", {"query": title, "fields": S2_FIELDS}) or {}
        for row in result.get("data", []):
            if norm(row.get("title")) == norm(title):
                keep(SemanticScholarClient._to_paper(row))
    return records, listed


def enrich(client, papers, options):
    """分批补齐 DOI 对应的两库 ID 和计数，避免对每个同名人逐条请求。"""
    # 只补充同名且具有至少一种归属线索的记录。
    extra = []
    by_doi = {p.doi: p for p in papers if p.doi}
    for source in ("OA", "S2"):
        missing = [d for d, p in by_doi.items() if source not in p.citation_counts]
        for i in range(0, len(missing), 40):
            chunk = missing[i : i + 40]
            if client.stopped:
                break
            if source == "OA":
                data = (
                    client.get(
                        OA + "/works",
                        {"filter": "doi:" + "|".join(chunk), "select": OA_FIELDS, "per_page": 100},
                    )
                    or {}
                )
                fetched = [OpenAlexClient._to_paper(r) for r in data.get("results", [])]
            else:
                data = (
                    client.get(
                        S2 + "/paper/batch", {"fields": S2_FIELDS}, body={"ids": ["DOI:" + d for d in chunk]}
                    )
                    or []
                )
                fetched = [SemanticScholarClient._to_paper(r) for r in data if r]
            extra.extend(p for p in fetched if p.doi in chunk and p.paper_id and p.title)

    # 批量端点可能限流。仅对高被引候选有限次单篇补查。
    have_s2 = {p.doi for p in extra if "S2" in p.citation_counts}
    retry = [p for p in by_doi.values() if "S2" not in p.citation_counts and p.doi not in have_s2]
    for p in sorted(retry, key=lambda p: -p.citation_count)[: options.get("single_lookups", 8)]:
        data = client.get(S2 + "/paper/DOI:" + p.doi, {"fields": S2_FIELDS})
        if data:
            result = SemanticScholarClient._to_paper(data)
            if result.doi == p.doi and result.paper_id and result.title:
                extra.append(result)
    return extra


def match_missing_counts(client, papers, profile, limit, record):
    """两库可能采用不同版本的 DOI。补查仅接受能归并回原论文的同题、同作者记录。"""
    from .versions import merge_papers

    missing = [p for p in papers if len(p.citation_counts) == 1]
    added = 0
    for paper in sorted(missing, key=lambda p: -p.citation_count)[:limit]:
        if client.stopped:
            break
        if "S2" not in paper.citation_counts:
            data = client.get(S2 + "/paper/search/match", {"query": paper.title, "fields": S2_FIELDS}) or {}
            choices = [SemanticScholarClient._to_paper(r) for r in data.get("data", [])]
        else:
            data = (
                client.get(OA + "/works", {"search": paper.title, "per_page": 5, "select": OA_FIELDS}) or {}
            )
            choices = [OpenAlexClient._to_paper(r) for r in data.get("results", [])]
        valid = []
        for other in choices:
            if not (
                other.paper_id
                and other.citation_counts
                and profile.year_from <= other.year <= profile.year_to
            ):
                continue
            if norm(paper.title) != norm(other.title) or abs(paper.year - other.year) > 1:
                continue
            shared = set(map(norm, paper.authors)) & set(map(norm, other.authors))
            if len(shared) >= 2 and len(merge_papers([paper, other])) == 1:
                valid.append(other)
        if len(valid) == 1:
            other = valid[0]
            paper.source_ids.update(other.source_ids)
            paper.citation_counts.update(other.citation_counts)
            paper.citation_count = paper.citation_counts["OA"]
            paper.locations.extend(other.locations)
            paper.author_details.extend(other.author_details)
            added += 1
    if missing:
        record(
            trigger="确认论文仅有单库计数",
            observation=f"缺少另一库被引量 {len(missing)} 篇",
            action="按题名补查，核对年份、共同署名及版本，歧义时保留缺失",
            before="单源",
            after=f"新增双源计数 {added} 篇",
            phase="select",
        )
