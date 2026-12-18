"""由题名和论文署名发现作者档案；档案只提供候选，每篇仍须消歧。"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from ..schemas import PaperRecord, ScholarProfile
from ..utils.text import normalize_title as norm
from .clients import OPENALEX_BASE as OA
from .clients import S2_BASE as S2
from .clients import OpenAlexClient, SemanticScholarClient, normalize_doi, oa_params
from .snapshots import SnapshotClient
from .sources import SOURCE_LABELS, is_enabled, policy_from_options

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


def _orcid_pool(client, profile) -> list[PaperRecord]:
    """ORCID 公共接口的作品列表：学者自己维护的发表记录，作为运行时兜底来源。

    只给题名/年份/类型/DOI，没有被引数；被引数由 enrich 另行按 DOI 补。
    列表接口（OpenAlex /works、S2 /author/papers）被限流时，这条仍能给出候选池。
    """
    if not profile.orcid:
        return []
    root = _xml(client.get(f"https://pub.orcid.org/v3.0/{profile.orcid}/works", plain=True))
    papers: list[PaperRecord] = []
    for summary in root.findall(".//{*}work-summary"):
        title = (summary.findtext(".//{*}title/{*}title") or "").strip()
        year_text = summary.findtext(".//{*}publication-date/{*}year") or ""
        if not title or not year_text.isdigit():
            continue
        year = int(year_text)
        if not profile.year_from <= year <= profile.year_to:
            continue
        doi = ""
        for ext in summary.findall(".//{*}external-id"):
            if (ext.findtext("{*}external-id-type") or "").lower() == "doi":
                doi = normalize_doi(ext.findtext("{*}external-id-value"))
                break
        kind = summary.findtext("{*}type") or ""
        # ORCID v3 的 put-code 和 path 是 work-summary 的属性。
        put = summary.get("put-code") or (summary.get("path") or "").rsplit("/", 1)[-1]
        papers.append(
            PaperRecord(
                paper_id=f"orcid:{put or doi or title}",
                source="orcid",
                title=title,
                year=year,
                doi=doi,
                # 作品清单没有给出作者顺序。等待其他来源补署名，不能推断为一作。
                authors=[],
                source_ids={"ORCID": [put]} if put else {},
                locations=[{"source": "ORCID", "landing_page_url": f"https://orcid.org/{profile.orcid}"}],
                venue="",
                is_review=kind == "review",
            )
        )
    return papers


def _crossref_pool(client, profile) -> list[PaperRecord]:
    """Crossref 的 ORCID 反查：覆盖不全，但提供独立于 OpenAlex/S2 的题名与 DOI。"""
    if not profile.orcid:
        return []
    data = client.get(
        "https://api.crossref.org/works",
        {"filter": f"orcid:{profile.orcid}", "rows": 100},
    ) or {}
    items = (data.get("message") or {}).get("items") or []
    names = {norm(n) for n in [profile.name, *profile.name_variants] if n}
    papers: list[PaperRecord] = []
    for item in items:
        title = (item.get("title") or [""])[0].strip()
        parts = (item.get("issued") or {}).get("date-parts") or [[None]]
        year = parts[0][0] if parts and parts[0] else None
        if not title or not isinstance(year, int) or not profile.year_from <= year <= profile.year_to:
            continue
        authors = [
            " ".join(filter(None, [a.get("given"), a.get("family")])).strip() for a in item.get("author") or []
        ]
        position = ""
        for index, author in enumerate(item.get("author") or []):
            if norm(" ".join(filter(None, [author.get("given"), author.get("family")]))) in names:
                position = "first" if index == 0 else ("last" if index == len(authors) - 1 else "middle")
                break
        doi = normalize_doi(item.get("DOI"))
        papers.append(
            PaperRecord(
                paper_id=f"crossref:{doi or title}",
                source="crossref",
                title=title,
                year=year,
                doi=doi,
                authors=authors,
                author_position=position,
                venue=(item.get("container-title") or [""])[0],
                source_ids={"Crossref": [doi]} if doi else {},
                locations=[{"source": "Crossref", "landing_page_url": f"https://doi.org/{doi}"}] if doi else [],
            )
        )
    return papers


def _resolve_institutions(client, affiliation: str) -> tuple[set[str], set[str]]:
    """把机构名解析成 OpenAlex 机构 ID + 英文名，解决中文机构名与其英文写法不互认的问题。

    只在运行时查接口，不在仓库里放中英对照表。
    """
    ids: set[str] = set()
    names: set[str] = set()
    if not affiliation:
        return ids, names
    data = client.get(
        OA + "/institutions",
        oa_params({"search": affiliation, "per_page": 5, "select": "id,display_name"}),
    ) or {}
    for row in data.get("results") or []:
        if row.get("id"):
            ids.add(str(row["id"]))
        if row.get("display_name"):
            names.add(norm(row["display_name"]))
    return ids, names


def resolve_author_ids(client, profile: ScholarProfile, record) -> list[str]:
    """运行时解析目标学者的 OpenAlex 作者 ID：ORCID 反查优先，其次姓名 + 机构检索。

    不再依赖配置里的锚点论文或 dblp pid：锚点是"事先指定的某一篇"，用它反推作者
    等于把代表作选择提前写死。这里改为只用学者标识（ORCID / 姓名 / 机构）去作者
    档案里找人，作品列表由接口返回。
    """
    names = {norm(n) for n in [profile.name, *profile.name_variants] if n}
    ids: list[str] = []
    if profile.orcid:
        owner = client.get(f"{OA}/authors/https://orcid.org/{profile.orcid}", oa_params()) or {}
        if (owner.get("orcid") or "").endswith(profile.orcid) and norm(owner.get("display_name")) in names:
            ids.append(str(owner.get("id")))
            record(
                trigger="作者档案定位",
                observation=f"ORCID {profile.orcid} 反查到 OpenAlex 作者 {owner.get('id')}",
                action="用该档案的作品列表扩充候选",
                before="仅题名检索",
                after="作者档案作品列表",
                phase="resolve",
            )
            return ids
    data = client.get(
        OA + "/authors",
        oa_params(
            {
                "search": profile.name,
                "per_page": 25,
                "select": "id,display_name,orcid,works_count,last_known_institutions",
            }
        ),
    ) or {}
    inst_ids, inst_names = _resolve_institutions(client, profile.affiliation)
    if inst_ids or inst_names:
        record(
            trigger="机构名规范化",
            observation=f"把机构“{profile.affiliation}”解析为 OpenAlex 机构 {sorted(inst_ids) or sorted(inst_names)}",
            action="用它判断作者档案的所属机构是否一致（避免同名误配）",
            before="机构名字符串直接比较",
            after="机构 ID / 机构英文名比对",
            phase="resolve",
        )
    best: tuple[int, dict] | None = None
    for row in data.get("results", []):
        if norm(row.get("display_name")) not in names:
            continue
        raw_insts = row.get("last_known_institutions") or []
        insts = [str(i.get("display_name") or "") for i in raw_insts]
        inst_ids_cand = {str(i.get("id") or "") for i in raw_insts if i.get("id")}
        score = 0
        inst_match = False
        if profile.affiliation:
            target = norm(profile.affiliation)
            if inst_ids_cand & inst_ids:
                inst_match = True
            elif any(
                target and (target in norm(i) or norm(i) in target or norm(i) in inst_names)
                for i in insts
                if i
            ):
                inst_match = True
            if inst_match:
                score += 2
        if row.get("orcid"):
            score += 1
        if not score:
            continue
        # 给了机构时，机构对不上就不采信：常见姓名（张伟/李娜/Wei Zhang）同名的
        # 作者档案很多，只凭"有 ORCID"选人会把别人几百篇论文算到目标学者头上。
        if profile.affiliation and not inst_match:
            continue
        if best is None or score > best[0]:
            best = (score, row)
    if best is not None:
        ids.append(str(best[1].get("id")))
        record(
            trigger="作者档案定位",
            observation=f"姓名 + 机构检索命中 {best[1].get('display_name')}（{best[1].get('id')}，匹配分 {best[0]}）",
            action="用该档案的作品列表扩充候选；后续逐篇消歧",
            before="仅题名检索",
            after="作者档案作品列表",
            phase="resolve",
        )
    else:
        record(
            trigger="作者档案未能定位",
            observation=(
                "姓名 + 机构在 OpenAlex 没有找到机构对得上的同名作者"
                if profile.affiliation
                else "没有 ORCID 且姓名检索无唯一命中"
            ),
            action="不启用作者档案作品列表，改用 ORCID / Crossref 与题名检索兜底；结论置信度偏低",
            before="作者档案作品列表",
            after="作品列表兜底",
            phase="resolve",
        )
    return ids




def bootstrap_s2_author(client, profile: ScholarProfile, records, names: set[str], record) -> str:
    """从已收集论文的 DOI 反查 S2 作者 ID：论文级证据 → 作者档案，不写死 ID。

    S2 的 /author/search 对常见姓名几乎不可用（同名者几十个，真正的作者排在后面），
    但"这篇论文的作者列表里谁是目标学者"是确定的。因此先用已知 DOI 取论文作者，
    再用该 ID 的作品列表核对标题重叠，重叠 >= 2 才采信。
    """
    known = {norm(p.title) for p in records if p.title}
    ids: list[str] = []
    for paper in [p for p in records if p.doi][:6]:
        if client.stopped:
            break
        data = client.get(
            S2 + "/paper/DOI:" + paper.doi,
            {"fields": "authors"},
        ) or {}
        for author in data.get("authors") or []:
            if norm(author.get("name")) in names and author.get("authorId"):
                author_id = str(author["authorId"])
                if author_id not in ids:
                    ids.append(author_id)
        if len(ids) >= 2:
            break
    for author_id in ids:
        papers = client.get(
            S2 + f"/author/{author_id}/papers",
            {"fields": "title,year", "limit": 100},
        ) or {}
        titles = {norm(item.get("title")) for item in papers.get("data", []) if item.get("title")}
        overlap = len(titles & known)
        if overlap >= 2:
            record(
                trigger="S2 作者档案反查",
                observation=f"由论文作者列表得到 S2 作者 {author_id}，标题重叠 {overlap} 篇",
                action="用该档案补作品列表（ID 由论文级证据 + 标题重叠验证，不来自配置）",
                before="仅 OpenAlex / ORCID / Crossref",
                after="S2 作者作品列表并入候选池",
                phase="resolve",
            )
            return author_id
    return ""

def _unused_resolve_s2_author(client, profile: ScholarProfile, known_titles: set[str], record) -> str:
    """用"已收集论文的标题重叠"反查 S2 作者 ID，避免写死 authorId。

    S2 的 /author/search 只按姓名检索，同名者很多；这里对前若干候选逐个拉作品列表，
    取与已知标题重叠最多且 >= 2 的那个。这样作者 ID 是运行时验证出来的，
    不依赖配置文件里的任何 ID。
    """
    if not known_titles:
        return ""
    queries = [q for q in [profile.name, *profile.name_variants] if q]
    candidates: list[dict] = []
    seen_ids: set[str] = set()
    for query in queries:
        data = client.get(
            S2 + "/author/search",
            {"query": query, "fields": "name,paperCount", "limit": 20},
        ) or {}
        for row in data.get("data", []):
            if row.get("authorId") and str(row["authorId"]) not in seen_ids:
                seen_ids.add(str(row["authorId"]))
                candidates.append(row)
    candidates.sort(key=lambda r: -(r.get("paperCount") or 0))
    best: tuple[int, str, str] = (0, "", "")
    for row in candidates[:6]:
        if client.stopped:
            break
        papers = client.get(
            S2 + f"/author/{row['authorId']}/papers",
            {"fields": "title,year", "limit": 100},
        ) or {}
        titles = {norm(item.get("title")) for item in papers.get("data", []) if item.get("title")}
        overlap = len(titles & known_titles)
        if overlap > best[0]:
            best = (overlap, str(row["authorId"]), str(row.get("name") or ""))
    if best[0] >= 2:
        record(
            trigger="S2 作者档案反查",
            observation=f"{best[2]}（{best[1]}）与已收集标题重叠 {best[0]} 篇",
            action="用该 S2 作者档案补作品列表（作者 ID 由标题重叠验证，不来自配置）",
            before="仅 OpenAlex / ORCID / Crossref",
            after="S2 作者作品列表并入候选池",
            phase="resolve",
        )
        return best[1]
    return ""

def discover(client: SnapshotClient, profile: ScholarProfile, options, record, policy=None, clarivate=None):
    names = {norm(n) for n in [profile.name, *profile.name_variants] if n}
    dates = date_filter(profile.year_from, profile.year_to)
    records = []
    checked: set[str] = set()
    # 数据源开关：关掉的源在这一步就绕开，一次请求都不发（不是"发了再丢结果"）
    policy = policy or policy_from_options(options)
    use_oa = is_enabled(policy, "openalex")
    use_s2 = is_enabled(policy, "semantic_scholar")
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
            "sort": "cited_by_count:desc",
        }
        for raw in client.pages("OA", OA + "/works", oa_params(params), options, label):
            p = OpenAlexClient._to_paper(raw)
            if not must_match or any(norm(a) in names for a in p.authors):
                keep(p)

    # 作者档案（ORCID 反查 / 姓名+机构）→ 作品列表；这一步不预设任何具体论文
    author_ids = resolve_author_ids(client, profile, record) if use_oa else []
    if not use_oa:
        record(
            trigger="用户关闭了 OpenAlex",
            observation="跳过作者档案定位与姓名+机构检索",
            action="改用其余启用的源（S2/ORCID/Crossref/DBLP）取作品列表",
            before="OpenAlex 作者档案作品列表",
            after="剩余来源候选池",
            phase="resolve",
        )
    if author_ids:
        by_author(author_ids, "作者档案", True)
    elif profile.affiliation and use_oa:
        # 作者档案对不上机构（常见姓名的同名者太多）时，按"原始署名 + 机构"直接检索论文，
        # 逐篇再看这篇的作者里有没有目标姓名 + 目标机构，避免整份档案误用。
        inst_ids, inst_names = _resolve_institutions(client, profile.affiliation)
        if inst_ids:
            before = len(records)
            params = {
                "filter": (
                    f"raw_author_name.search:{profile.name},"
                    f"institutions.id:{'|'.join(sorted(i.rsplit('/', 1)[-1] for i in inst_ids))},"
                    f"{dates}"
                ),
                "select": OA_FIELDS,
                "sort": "cited_by_count:desc",
            }
            for raw in client.pages("OA", OA + "/works", oa_params(params), options, "姓名+机构检索"):
                paper = OpenAlexClient._to_paper(raw)
                target = norm(profile.affiliation)
                hit = False
                for a in paper.author_details:
                    if norm(a["name"]) not in names:
                        continue
                    insts = [i for i in a.get("institutions") or [] if i]
                    # 论文本身没给机构时先收下（后续逐篇消歧），给了机构就必须对得上
                    if not insts or any(
                        norm(i) in inst_names or target in norm(i) or norm(i) in target for i in insts
                    ):
                        hit = True
                        break
                if hit:
                    keep(paper)
            record(
                trigger="作者档案不采信，改用论文级检索",
                observation=f"姓名+机构直查论文后候选 {before} → {len(records)} 条",
                action="只收作者列表里同时命中姓名与机构的论文，避开整份同名档案",
                before="作者档案作品列表",
                after="论文级姓名+机构检索",
                phase="resolve",
            )

    # S2 侧：从已收集论文的作者列表反查作者 ID 再扩展（OpenAlex 作者档案常缺代表作）
    s2_id = bootstrap_s2_author(client, profile, records, names, record) if use_s2 else ""
    if s2_id:
        for row in client.pages(
            "S2",
            S2 + f"/author/{s2_id}/papers",
            {"fields": S2_FIELDS},
            options,
            "S2 作者档案",
        ):
            paper = SemanticScholarClient._to_paper(row)
            if any(norm(a) in names for a in paper.authors):
                keep(paper)

    # 可选：用户主动给的锚点 DOI 只当"消歧线索"（会被写进决策日志），不给也能跑
    anchor = normalize_doi(options.get("anchor_doi"))
    if anchor and not use_oa:
        record(
            trigger="锚点论文线索未被使用",
            observation=f"配置给了锚点 DOI {anchor}，但 OpenAlex 已被关闭",
            action="跳过锚点线索，候选仍由启用中的来源提供",
            before="锚点 + 作者档案",
            after="剩余来源候选池",
            phase="resolve",
        )
        anchor = ""
    if anchor:
        seed_raw = client.get(OA + "/works/https://doi.org/" + anchor, oa_params())
        seed = OpenAlexClient._to_paper(seed_raw or {})
        hint_people = [
            a
            for a in seed.author_details
            if norm(a["name"]) in names
            and norm(profile.affiliation) in {norm(org) for org in a["institutions"]}
        ]
        if seed.doi == anchor and hint_people:
            keep(seed)
            record(
                trigger="使用了配置提供的锚点论文",
                observation=f"{anchor} 命中 {seed.title[:40]}",
                action="仅用于补作者 ID 与作品列表；代表作仍由打分排序决定",
                before="纯作者档案检索",
                after="锚点线索 + 作者档案",
                phase="resolve",
            )
            by_author([hint_people[0]["id"]], "锚点线索")

    # 兜底：作者档案受限（DBLP 202 / OpenAlex 429）时，用 ORCID 与 Crossref 的作品列表继续
    use_dblp = is_enabled(policy, "dblp")
    use_orcid = is_enabled(policy, "orcid")
    use_crossref = is_enabled(policy, "crossref")
    need_fallback = (
        not records
        or len(records) < 3
        or any(t["stop"] != "end" for t in client.traces)
    )
    if need_fallback:
        before = len(records)
        pid = options.get("dblp_pid")
        if pid and profile.orcid and use_dblp:
            page = client.get(f"https://dblp.org/pid/{pid}.html", plain=True) or ""
            if profile.orcid in page:
                titles = re.findall(r'<span class="title"[^>]*>(.*?)</span>', page, re.DOTALL)
                listed.update(norm(html.unescape(re.sub("<[^>]+>", "", t))) for t in titles)
        if profile.orcid and use_orcid:
            root = _xml(client.get(f"https://pub.orcid.org/v3.0/{profile.orcid}/works", plain=True))
            listed.update(
                norm(t.text) for t in root.findall(".//{*}work-summary/{*}title/{*}title") if t.text
            )
        record(
            trigger="作者档案覆盖不足",
            observation=f"当前 {before} 条，查询未翻尽或数量偏少",
            action="用 ORCID 与 Crossref 作品列表补查，仅扩充候选池",
            before=f"{before} 条",
            after="候选池扩充后逐篇消歧",
            phase="resolve",
        )

    if profile.orcid and (use_orcid or use_crossref):
        before = len(records)
        pool = (_orcid_pool(client, profile) if use_orcid else []) + (
            _crossref_pool(client, profile) if use_crossref else []
        )
        records.extend(pool)
        if pool:
            record(
                trigger="发表记录来源补充",
                observation=f"候选 {before} → {len(records)} 条（ORCID/Crossref 补入 {len(pool)} 条）",
                action="列表接口受限时改用学者 ORCID 与 Crossref 的作品列表，被引数按 DOI 逐篇补齐",
                before="仅作者档案作品列表",
                after="多源候选池，待逐篇消歧",
                phase="resolve",
            )

    # Clarivate（WoS）候选池：只有在启用且确有订阅密钥时才会走到这里。
    # 按作者姓名检索（AU=），结果仍要过后续的姓名/机构/题名消歧，不因"来自 WoS"就直接采信。
    if clarivate is not None and is_enabled(policy, "clarivate") and getattr(clarivate, "available", False):
        before = len(records)
        try:
            hits = clarivate.author_documents(profile.name)
        except Exception as exc:  # 网络/授权失败不应拖垮整轮，其余源照常
            hits = []
            record(
                trigger="WoS 检索失败",
                observation=f"{type(exc).__name__}: {str(exc)[:120]}",
                action="跳过 WoS 候选，其余来源继续；不把它记成“查过且为空”",
                before="全部启用来源",
                after="除 WoS 外的来源",
                phase="resolve",
            )
        for paper in hits:
            if profile.year_from <= paper.year <= profile.year_to and paper.title:
                keep(paper)
        if hits:
            record(
                trigger="WoS 候选补充",
                observation=f"AU=({profile.name}) 命中 {len(hits)} 条，候选 {before} → {len(records)} 条",
                action="仅并入候选池，逐篇按姓名+机构+题名消歧，代表作仍由打分排序决定",
                before=f"{before} 条",
                after=f"{len(records)} 条",
                phase="resolve",
            )

    for title in profile.whitelist_titles:
        if any(norm(title) == norm(p.title) for p in records):
            continue
        if use_oa:
            result = client.get(OA + "/works", oa_params({"search": title, "per_page": 5, "select": OA_FIELDS})) or {}
            for row in result.get("results", []):
                if norm(row.get("title")) == norm(title):
                    keep(OpenAlexClient._to_paper(row))
        if use_s2:
            result = client.get(S2 + "/paper/search/match", {"query": title, "fields": S2_FIELDS}) or {}
            for row in result.get("data", []):
                if norm(row.get("title")) == norm(title):
                    keep(SemanticScholarClient._to_paper(row))
    skipped = [SOURCE_LABELS[k] for k, on in policy.items() if not on]
    if skipped:
        record(
            trigger="按设置跳过部分数据源",
            observation="本轮未启用：" + "、".join(skipped),
            action="这些源不参与候选、施引与计数补查；证据只来自启用中的源",
            before="默认全部源",
            after="本轮实际启用：" + "、".join(SOURCE_LABELS[k] for k, on in policy.items() if on),
            phase="resolve",
        )
    return records, listed


def enrich(client, papers, options, policy=None):
    """分批补齐 DOI 对应的两库 ID 和计数，避免对每个同名人逐条请求。"""
    # 只补充同名且具有至少一种归属线索的记录。
    policy = policy or policy_from_options(options)
    extra = []
    by_doi = {p.doi: p for p in papers if p.doi}
    enabled = [
        source for source, name in (("OA", "openalex"), ("S2", "semantic_scholar"))
        if is_enabled(policy, name)
    ]
    for source in enabled:
        missing = [d for d, p in by_doi.items() if source not in p.citation_counts]
        for i in range(0, len(missing), 40):
            chunk = missing[i : i + 40]
            if client.stopped:
                break
            if source == "OA":
                data = (
                    client.get(
                        OA + "/works",
                        oa_params({"filter": "doi:" + "|".join(chunk), "select": OA_FIELDS, "per_page": 100}),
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

    # 批量端点可能限流（OpenAlex /works 与 S2 /paper/batch 都返 429）。
    # 单篇查询走的是不需要列表过滤的端点，实测可用，因此逐篇补：
    # 合并原有计数和批查结果，仅请求仍然缺失的库，给施引分页留出预算。
    have = {doi: set(p.citation_counts) for doi, p in by_doi.items()}
    for result in extra:
        have[result.doi].update(result.citation_counts)
    need = [p for p in by_doi.values() if any(src not in have[p.doi] for src in enabled)]
    limit = int(options.get("single_lookups", 40))
    for p in sorted(need, key=lambda x: (x.year, x.title))[:limit]:
        if client.stopped:
            break
        if "OA" in enabled and "OA" not in have[p.doi]:
            data = client.get(f"{OA}/works/https://doi.org/{p.doi}", oa_params({"select": OA_FIELDS}))
            if data:
                result = OpenAlexClient._to_paper(data)
                if result.doi == p.doi and result.paper_id and result.title:
                    extra.append(result)
        if "S2" in enabled and "S2" not in have[p.doi] and not client.stopped:
            data = client.get(S2 + "/paper/DOI:" + p.doi, {"fields": S2_FIELDS})
            if data:
                result = SemanticScholarClient._to_paper(data)
                if result.doi == p.doi and result.paper_id and result.title:
                    extra.append(result)
    return extra


def match_missing_counts(client, papers, profile, limit, record, policy=None):
    """两库可能采用不同版本的 DOI。补查仅接受能归并回原论文的同题、同作者记录。"""
    from .versions import merge_papers

    policy = policy or policy_from_options({})
    use_oa = is_enabled(policy, "openalex")
    use_s2 = is_enabled(policy, "semantic_scholar")
    missing = [p for p in papers if len(p.citation_counts) == 1]
    added = 0
    for paper in sorted(missing, key=lambda p: -p.citation_count)[:limit]:
        if client.stopped:
            break
        if "S2" not in paper.citation_counts:
            if not use_s2:
                continue
            data = client.get(S2 + "/paper/search/match", {"query": paper.title, "fields": S2_FIELDS}) or {}
            choices = [SemanticScholarClient._to_paper(r) for r in data.get("data", [])]
        else:
            if not use_oa:
                continue
            data = (
                client.get(OA + "/works", oa_params({"search": paper.title, "per_page": 5, "select": OA_FIELDS})) or {}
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

