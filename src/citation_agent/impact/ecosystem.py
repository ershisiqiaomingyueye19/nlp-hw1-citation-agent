"""论文之外的影响力：开源生态与产业界使用。

只做三件能真取到数的事，取不到的如实记 unavailable：
1. GitHub：按代表作的方法/数据集名检索仓库，统计仓库数、星标与前列项目（代码复用代理指标）；
2. 模型与数据集托管平台：Hugging Face 等（当前网络不可达时记 unavailable，不编数字）；
3. 产业界引用：从施引文献的作者机构里识别公司，给出产业界来源占比。

所有请求都走 HttpClient（带缓存/限流/退避），运行期抓取，不读本地整理的数据。
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone

from ..ingestion.clients import OPENALEX_BASE

GITHUB_SEARCH = "https://api.github.com/search/repositories"
# 托管平台：直连 huggingface.co 在国内常被 DNS 拦（getaddrinfo 11002）。
# 不做独立探测——探测本身也会被镜像的 502 误伤；直接用真实查询探路：
# 第一个"能返回列表"的基址就被记住，后续代表作都走它。
# HF_ENDPOINT 仍是最高优先级（自建反代、企业网关都走这里）。
HF_ENDPOINT_DEFAULT = "https://huggingface.co"
HF_ENDPOINT_MIRROR = "https://hf-mirror.com"
HF_MODELS_PATH = "/api/models"
HF_DATASETS_PATH = "/api/datasets"


def _hf_base() -> str:
    return (os.environ.get("HF_ENDPOINT") or HF_ENDPOINT_DEFAULT).rstrip("/")


_HF_PICK: dict[str, str] = {}


def reset_hosting_cache() -> None:
    """测试与长跑复用同一进程时清掉选点结果。"""
    global _HOSTING_DOWN
    _HF_PICK.clear()
    _HOSTING_DOWN = ""


def _hf_candidates() -> list[str]:
    env = (os.environ.get("HF_ENDPOINT") or "").strip().rstrip("/")
    order = [HF_ENDPOINT_DEFAULT, HF_ENDPOINT_MIRROR]
    return ([env] + [b for b in order if b != env]) if env else order


def _hf_note(base: str) -> str:
    env = (os.environ.get("HF_ENDPOINT") or "").strip().rstrip("/")
    if env and base == env:
        return f"按 HF_ENDPOINT 使用 {base}"
    if base == HF_ENDPOINT_MIRROR:
        return "huggingface.co 取数失败，自动改用镜像 hf-mirror.com"
    return "直连 huggingface.co"


def _hf_rows(base: str, items: list, limit: int) -> list[dict]:
    rows = []
    for item in items[:limit]:
        ident = item.get("modelId") or item.get("id") or ""
        rows.append(
            {
                "id": ident,
                "downloads": int(item.get("downloads") or 0),
                "likes": int(item.get("likes") or 0),
                "url": f"{base}/{ident}",
            }
        )
    return rows


def _hf_list(client, base: str, path: str, keyword: str, limit: int) -> tuple[list, str]:
    """返回 (行, 错误)。错误为空表示这次真的取到了列表。

    `max_retries=1`：托管平台查询失败就是"换个端点"的信号，不值得走满默认重试。
    """
    try:
        data = client.get_json(
            f"{base}{path}", {"search": keyword, "limit": limit}, max_retries=1
        )
    except Exception as exc:  # noqa: BLE001 - DNS/超时/5xx 都算这次没取到
        return [], f"{type(exc).__name__}"
    if not isinstance(data, list):
        return [], "返回的不是列表"
    return _hf_rows(base, data, limit), ""


def _github_headers() -> dict[str, str]:
    """有 GITHUB_TOKEN 就带上：匿名 60 次/小时，带 token 5000 次/小时。"""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        return {}
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}

# 公司/机构关键词：只用于"这条施引来自产业界"的粗分类，命中即标注来源机构，不做进一步推断。
INDUSTRY_TERMS = (
    "google", "microsoft", "meta", "facebook", "amazon", "apple", "ibm", "intel", "nvidia",
    "alibaba", "ant group", "tencent", "bytedance", "baidu", "huawei", "xiaomi", "jd.com",
    "meituan", "didi", "pinduoduo", "netease", "samsung", "naver", "kakao", "lg ", "bosch",
    "siemens", "philips", "sap ", "salesforce", "adobe", "openai", "deepmind", "anthropic",
    "ping an", "china mobile", "china telecom", "state grid", "industrial bank",
)


_KW_STOP = {
    "a", "an", "the", "toward", "towards", "to", "for", "of", "with", "and", "or",
    "on", "in", "via", "using", "from", "by", "as", "at", "into", "under", "over",
}


def keyword_for(title: str) -> str:
    """取代表作的方法/数据集名，尽量选"别人会拿来当仓库名"的那串词。

    LGESQL: Line Graph ... → LGESQL；WebSRC: A Dataset ... → WebSRC。
    没有缩写、也没有短标题时，取去掉功能词后的前四个实词（保留原词序），
    这样 "A Heterogeneous Graph to Abstract Syntax Tree Framework" 不会退化成
    "Heterogeneous Graph Abstract" 这种半截短语。
    """
    head = title.split(":", 1)[0].strip()
    if 2 <= len(head) <= 20 and re.fullmatch(r"[A-Za-z0-9\-+ ]+", head):
        return head
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", title)]
    content = [w for w in words if w.lower() not in _KW_STOP][:4]
    return " ".join(content) or title[:20]


def _github(client, keyword: str, limit: int) -> dict:
    try:
        data = client.get_json(
            GITHUB_SEARCH,
            {
                # 只搜仓库名与简介：带 readme 会把"顺带提一句"的仓库也算进来，
                # 例如 AgentGraph 这种通用词会命中近千个无关仓库，指标就没意义了。
                "q": f'"{keyword}" in:name,description fork:false',
                "sort": "stars",
                "order": "desc",
                "per_page": limit,
            },
            headers=_github_headers() or None,
        )
    except Exception as exc:  # noqa: BLE001 - 单源失败记不可用
        return {"status": "unavailable", "reason": f"{type(exc).__name__}: {str(exc)[:80]}"}
    if not isinstance(data, dict):
        return {"status": "unavailable", "reason": "GitHub 搜索未返回数据"}
    items = data.get("items") or []
    total = int(data.get("total_count") or 0)
    return {
        "status": "ok",
        "keyword": keyword,
        "total_count": total,
        # 关键词宽泛时命中数只是上界，报告里必须写清楚，不能当成"被 N 个项目复用"。
        "scope_note": (
            "命中数为仓库名/简介含该短语的上界，未逐库核实是否实现该论文"
            if total > 50
            else "命中数已按仓库名/简介精确短语检索"
        ),
        "stars": sum(int(r.get("stargazers_count") or 0) for r in items),
        "forks": sum(int(r.get("forks_count") or 0) for r in items),
        "sampled": len(items),
        "top": [
            {
                "name": r.get("full_name") or "",
                "url": r.get("html_url") or "",
                "stars": int(r.get("stargazers_count") or 0),
                "forks": int(r.get("forks_count") or 0),
                "pushed_at": (r.get("pushed_at") or "")[:10],
                "description": (r.get("description") or "")[:160],
            }
            for r in items
        ],
    }


_HOSTING_DOWN: str = ""


def _hosting(client, keyword: str, limit: int) -> dict:
    """模型/数据集托管平台。用真实查询探路：直连取不到就换镜像，记住能用的那个。

    两个端点都取不到才记 unavailable，并短路后续代表作，避免反复等退避。
    """
    global _HOSTING_DOWN
    if _HOSTING_DOWN:
        return {"status": "unavailable", "reason": _HOSTING_DOWN, "models": [], "datasets": []}
    cached = _HF_PICK.get("base")
    candidates = [cached] if cached else _hf_candidates()
    errors: list[str] = []
    for base in candidates:
        models, err_m = _hf_list(client, base, HF_MODELS_PATH, keyword, limit)
        datasets, err_d = _hf_list(client, base, HF_DATASETS_PATH, keyword, limit)
        if err_m and err_d:
            errors.append(f"{base}（模型 {err_m}／数据集 {err_d}）")
            continue
        note = _hf_note(base)
        _HF_PICK.update(base=base, note=note)
        return {
            "status": "ok",
            "models": models,
            "datasets": datasets,
            "endpoint": base,
            "endpoint_note": note,
        }
    _HOSTING_DOWN = "；".join(errors) + "；可在 .env 设 HF_ENDPOINT 指到自建反代"
    return {"status": "unavailable", "reason": _HOSTING_DOWN, "models": [], "datasets": []}


def _industry(sources, evidence) -> dict:
    """施引来源里的产业界占比。只统计能拿到机构字段的来源（OpenAlex 有，S2 无）。"""
    with_org = {}
    for source in sources:
        orgs = []
        for author in getattr(source, "author_details", []) or []:
            orgs.extend(author.get("institutions") or [])
        if orgs:
            with_org[source.source_id] = orgs
    hits = {}
    for source_id, orgs in with_org.items():
        matched = sorted(
            {
                org
                for org in orgs
                if any(term in org.lower() for term in INDUSTRY_TERMS)
            }
        )
        if matched:
            hits[source_id] = matched
    return {
        "sources_total": len(sources),
        "sources_with_affiliation": len(with_org),
        "industry_sources": len(hits),
        "share": round(len(hits) / len(with_org), 4) if with_org else None,
        "orgs": [{"source_id": k, "orgs": v} for k, v in list(hits.items())[:20]],
        "note": "S2 不返回作者机构，机构口径只覆盖 OpenAlex 来源；比例不代表全部施引文献。",
    }


def collect_ecosystem(client, representatives, sources, config, record=None) -> dict:
    """采集代表作在开源生态与产业界的影响。限额与开关都在 config.ecosystem。"""
    options = config.get("ecosystem", {}) or {}
    limit = int(options.get("github_per_rep", 8))
    global _HOSTING_DOWN
    _HOSTING_DOWN = ""
    reps = [r for r in representatives if r.selected] or representatives
    per_rep = []
    for item in reps:
        paper = item.paper
        keyword = keyword_for(paper.title)
        entry = {"title": paper.title, "year": paper.year, "doi": paper.doi, "keyword": keyword}
        if options.get("github", True):
            entry["github"] = _github(client, keyword, limit)
        if options.get("hosting", True):
            entry["hosting"] = _hosting(client, keyword, 5)
        per_rep.append(entry)
        if record and entry.get("github", {}).get("status") == "ok":
            gh = entry["github"]
            record(
                trigger="论文之外的影响力：开源生态",
                observation=f"{keyword} 命中仓库 {gh['total_count']} 个（前列 {gh['sampled']} 个累计 {gh['stars']} 星）",
                action="按方法名检索 GitHub，作为代码复用的代理指标，未核实仓库是否由作者本人维护",
                before="仅引文维度",
                after="补入开源生态维度",
                phase="ecosystem",
            )
    payload = {
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "endpoint": {
            "github": GITHUB_SEARCH,
            "hosting": (_HF_PICK.get("base") or _hf_base()) + HF_MODELS_PATH,
            "hosting_note": _HF_PICK.get("note") or "未取到托管平台数据",
            "affiliation": OPENALEX_BASE,
        },
        "representatives": per_rep,
        "industry": _industry(sources, None),
    }
    empty = [
        r["keyword"]
        for r in per_rep
        if r.get("hosting", {}).get("status") == "ok"
        and not (r["hosting"].get("models") or r["hosting"].get("datasets"))
    ]
    if empty and record:
        base = _HF_PICK.get("base") or _hf_base()
        note = _HF_PICK.get("note") or ""
        record(
            trigger="模型/数据托管平台可查但关键词无命中",
            observation=f"{', '.join(empty)} 在 {base} 上模型与数据集均为 0 条（{note}）",
            action="该维度记 0 条，不换算成下载量，也不拿同任务族模型充数",
            before="计划采集下载/衍生数据",
            after="报告中如实写 0，并注明所用端点与镜像原因",
            phase="ecosystem",
        )
    unavailable = [r["keyword"] for r in per_rep if r.get("hosting", {}).get("status") == "unavailable"]
    if unavailable and record:
        record(
            trigger="模型/数据托管平台不可达",
            observation=f"{', '.join(unavailable)} 的托管平台查询失败",
            action="该维度记为不可用，不用引用数替代，也不估算下载量",
            before="计划采集下载/衍生数据",
            after="仅保留 GitHub 与产业界引用两个维度",
            phase="ecosystem",
        )
    return payload


def summarize(ecosystem: dict) -> str:
    """给报告用的一句话摘要，数字都来自 ecosystem.json。"""
    if not ecosystem:
        return "本轮未采集论文之外的影响力维度。"
    rows = []
    for rep in ecosystem.get("representatives", []):
        gh = rep.get("github") or {}
        if gh.get("status") == "ok":
            rows.append(f"{rep['keyword']}：仓库 {gh['total_count']} 个、前列累计 {gh['stars']} 星")
    industry = ecosystem.get("industry") or {}
    tail = ""
    if industry.get("share") is not None:
        tail = (
            f"有机构信息的来源 {industry['sources_with_affiliation']} 条，"
            f"其中产业界 {industry['industry_sources']} 条（{industry['share']:.0%}）"
        )
    return "；".join(rows + ([tail] if tail else []))
