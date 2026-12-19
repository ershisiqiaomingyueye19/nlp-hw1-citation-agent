"""引用者身份核验。

原则：头衔与关系必须有可回查的外部来源；查不到就写“未核实”，禁止模型回忆。

锚点强弱（与 OpenAlex 官方实践一致）：
1. ORCID 命中 → high；
2. 与目标论文共同作者重叠 ≥ 3 → high（同组信号最强）；
3. 机构一致 + 至少 1 个共同作者 → medium；
4. 只有姓名 → low，视为未核验（姓名是最弱信号，东亚姓名尤其不可靠）。

关系：
- individual_positive：引用者本人（第一/末位作者）且有 high/medium 锚点；
- team_work：引用者仅在中间作者，或仅由共同作者/机构锚定；
- coauthor_only：目标学者本人与引用者共同署名该文献，只记“参与”，不算个人评价；
- unverified：无锚点或只有姓名，一律未核验，头衔留空。

头衔只从结构化名单（Fellow/院士/诺奖/图灵奖静态表）或带 URL 的外部档案取。
"""

from __future__ import annotations

import csv
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# 不内置任何名单文件：正式运行的头衔名单由配置给出，程序运行时下载；
DEFAULT_REGISTRY = None

# 机构别名表：代码里不登记任何具体机构名，全部由配置 identity.affiliation_aliases 注入
# （形如 中文机构名: [英文名, 缩写]）。换学者只改配置，不改代码。
_AFFILIATION_ALIASES: dict[str, tuple[str, ...]] = {}


def configure_affiliation_aliases(mapping: dict | None) -> dict[str, tuple[str, ...]]:
    """用配置里的机构别名表初始化匹配器；返回实际生效的表，便于写进决策日志。"""
    global _AFFILIATION_ALIASES
    table: dict[str, tuple[str, ...]] = {}
    for canonical, aliases in (mapping or {}).items():
        key = str(canonical or "").strip()
        if not key:
            continue
        if isinstance(aliases, str):
            aliases = [aliases]
        values = tuple(str(a).strip() for a in (aliases or []) if str(a).strip())
        table[key] = values
    _AFFILIATION_ALIASES = table
    return table


def _norm_affiliation(value: str) -> str:
    return re.sub(r"[\s\-_,，。()（）]+", "", value.lower())


def affiliation_match(target: str, candidate: str) -> bool:
    """机构匹配：归一化后全等或命中配置注入的别名组。

    不做子串包含（母机构名会误匹配其下属机构）；
    中文名与英文名/缩写靠配置里的别名组对齐，避免字符串全等导致永不匹配。
    """
    if not target or not candidate:
        return False
    left, right = _norm_affiliation(target), _norm_affiliation(candidate)
    if not left or not right:
        return False
    # 归一化后全等（去空格/标点/大小写后比较）
    if left == right:
        return True
    # 别名表：同一机构的别名归为同一组（表由配置注入，代码里不含机构名）
    for canonical, aliases in _AFFILIATION_ALIASES.items():
        group = {_norm_affiliation(canonical), *(_norm_affiliation(a) for a in aliases)}
        if left in group and right in group:
            return True
        if left in group and any(right == a for a in group):
            return True
    return False


@dataclass
class ExternalAuthor:
    """一条外部作者档案（OpenAlex / 机构主页 / 官方名单页）。"""

    source: str
    display_name: str = ""
    affiliation: str = ""
    orcid: str = ""
    titles: list[str] = field(default_factory=list)
    url: str = ""
    paper_count: int = 0
    # 计量指标（S2 或 OpenAlex 返回）：用于识别高被引学者，
    # 与“院士/Fellow”这类正式头衔不是一回事，报告里必须分栏写。
    h_index: int = 0
    citation_count: int = 0
    # 档案记录的全部机构（OpenAlex last_known_institutions 可有多条）
    affiliations: list[str] = field(default_factory=list)
    # 档案机构与"引用文献自己记录的署名机构"不一致时的说明：
    # 人的身份由署名 id 锚定，但档案可能被平台归并过，计量采纳、机构待核。
    affiliation_note: str = ""

    def label(self) -> str:
        base = self.url or self.orcid or self.display_name or self.source
        return f"{self.source}:{base}"


@dataclass
class IdentityResult:
    name: str
    affiliation: str = ""
    titles: list[str] = field(default_factory=list)
    relation: str = "unverified"
    sources: list[str] = field(default_factory=list)
    evidence_quote: str = ""
    titles_verified: bool = False
    confidence: str = "none"  # high / medium / low / none
    anchor: str = "none"  # orcid / coauthor_overlap / affiliation+coauthor / name / coauthor / none
    name_rarity: str = ""
    position: int = 0  # 在引用文献作者表中的位次（1-based；0 表示未知）
    # 头衔是怎么落到这个人头上的：name_only=仅姓名与名单全等（未核机构/ORCID），
    # orcid_confirmed=有 ORCID 锚点。报告必须区分，否则等于把同名当成同一人。
    titles_match: str = ""
    # 高被引计量：仅当锚点达到 medium 及以上时才回填，避免同名者指标错挂
    h_index: int = 0
    citation_count: int = 0
    metric_source: str = ""
    # 头衔核验的可回查依据：奖项/名册名、来源、URL、年份、当选时机构
    title_evidence: list[dict[str, Any]] = field(default_factory=list)
    # h-index 归属置信度与计量来源档案，供高影响力门槛区分“同名指标”
    metric_confidence: str = "none"  # high / medium / none
    metric_anchor: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "affiliation": self.affiliation,
            "titles": self.titles,
            "relation": self.relation,
            "sources": self.sources,
            "evidence_quote": self.evidence_quote,
            "titles_verified": self.titles_verified,
            "confidence": self.confidence,
            "anchor": self.anchor,
            "name_rarity": self.name_rarity,
            "position": self.position,
            "titles_match": self.titles_match,
            "h_index": self.h_index,
            "citation_count": self.citation_count,
            "metric_source": self.metric_source,
            "title_evidence": self.title_evidence,
            "metric_confidence": self.metric_confidence,
            "metric_anchor": self.metric_anchor,
        }


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


def norm_orcid(value: str) -> str:
    """ORCID 归一：去掉 https://orcid.org/ 前缀与大小写差异，只留 0000-… 本体。"""
    text = str(value or "").strip()
    text = re.sub(r"^https?://(www\.)?orcid\.org/", "", text, flags=re.I)
    return text.strip().lower()


def _name_tokens(name: str) -> list[str]:
    return [t for t in _norm(name).replace("-", " ").replace(".", " ").split() if t]


def _token_match(a: str, b: str) -> bool:
    """单个 token 匹配：全等或首字母缩写互认。"""
    if a == b:
        return True
    if len(a) == 1 and len(b) >= 1 and a == b[0]:
        return True
    if len(b) == 1 and len(a) >= 1 and b == a[0]:
        return True
    return False


def _display_name_match(queried: str, returned: str) -> bool:
    """校验返回的 display_name 与查询名一致。

    S2/OpenAlex 按姓名取首条，可能返回同名的另一个人。
    要求：token 数量相同且逐位匹配（全等或首字母缩写互认），
    避免中英文姓名词序不同（名在前 / 姓在前）被误判为同一人。
    """
    if not queried or not returned:
        return False
    q_tokens = _name_tokens(queried)
    r_tokens = _name_tokens(returned)
    if len(q_tokens) != len(r_tokens):
        return False
    for qt, rt in zip(q_tokens, r_tokens):
        if not _token_match(qt, rt):
            return False
    return True


def name_rarity(
    name: str, registry: dict[str, list[dict[str, str]]] | None = None
) -> str:
    """姓名歧义度，决定“机构撞上”能不能直接算确认。

    不内置姓氏表，只用两条来自运行时数据的规则：
    - ``common``：只有一个词的名字（没有姓/名之分，检索必撞），机构命中也不足以认人；
    - ``ambiguous``：名册里同名者挂靠 ≥2 个机构（重名确实存在），但首页机构命中是按
      姓名窗口逐词比对的，命中本身已带定位信息，只作复核提示，不直接降级；
    - ``rare``：以上都不成立。

    2026-12-16 修：上一版把 ``ambiguous`` 也记成 ``common``，导致“名册里同名有两人”
    就把首页机构明确对上的真命中一起降级（实测把一位首页写清华、名册也记清华的
    AAAI Fellow 从已确认降成仅姓名）。歧义只影响复核提示，不影响确认。
    """
    tokens = [token for token in _norm(name).replace("-", " ").split() if token]
    if not tokens:
        return "unknown"
    if len(tokens) == 1:
        return "common"
    if registry and len(declared_affiliations(name, [], registry)) >= 2:
        return "ambiguous"
    return "rare"


def title_registry_from_payload(raw: Any) -> dict[str, list[dict[str, str]]]:
    """把名单 JSON（{"people": [...]} 或数组）转成 {归一化姓名: [条目]}。

    与本地加载器同口径：保留机构与当选年份，否则同名核验会退化成按姓名猜。
    """
    people = raw.get("people", []) if isinstance(raw, dict) else raw
    registry: dict[str, list[dict[str, str]]] = {}
    for record in people or []:
        names = record.get("names") or ([record["name"]] if record.get("name") else [])
        entry = {
            "title": str(record.get("title", "")),
            "source": str(record.get("source", "registry")),
            "url": str(record.get("url", "")),
            "person_qid": str(record.get("person_qid", "")),
            "affiliation_at_election": str(record.get("affiliation_at_election", "")),
            "year": str(record.get("year", record.get("elected_year", ""))),
            "orcid": norm_orcid(record.get("orcid", "")),
        }
        for alias in names:
            key = _norm(str(alias))
            if key:
                bucket = registry.setdefault(key, [])
                if entry not in bucket:
                    bucket.append(entry)
    return registry


def merge_title_registries(
    base: dict[str, list[dict[str, str]]], extra: dict[str, list[dict[str, str]]]
) -> dict[str, list[dict[str, str]]]:
    """合并两份名单，同名多条目保留，完全相同的条目去重。"""
    merged = {key: list(value) for key, value in base.items()}
    for key, entries in extra.items():
        bucket = merged.setdefault(key, [])
        for entry in entries:
            if entry not in bucket:
                bucket.append(entry)
    return merged


def load_title_registry(path: str | Path | None = None) -> dict[str, list[dict[str, str]]]:
    """加载本地名单文件（仅用于测试/调试）。正式运行请走运行时下载。"""
    target = Path(path) if path else DEFAULT_REGISTRY
    if target is None or not target.exists():
        return {}
    raw = json.loads(target.read_text(encoding="utf-8"))
    people = raw.get("people", []) if isinstance(raw, dict) else raw
    registry: dict[str, list[dict[str, str]]] = {}
    for record in people:
        for alias in record.get("names", []):
            registry.setdefault(_norm(str(alias)), []).append(
                {
                    "title": str(record.get("title", "")),
                    "source": str(record.get("source", "registry")),
                    "url": str(record.get("url", "")),
                    "person_qid": str(record.get("person_qid", "")),
                    # 机构用于判断"名单上的同名者"是否就是引用文献里的作者，
                    # 缺了它就只能按姓名猜，等于没有核验。
                    "affiliation_at_election": str(record.get("affiliation_at_election", "")),
                    "year": str(record.get("year", record.get("elected_year", ""))),
                    "orcid": norm_orcid(record.get("orcid", "")),
                }
            )
    return registry


def _registry_titles(
    name: str,
    aliases: list[str],
    registry: dict[str, list[dict[str, str]]],
) -> list[tuple[str, str]]:
    seen: set[str] = set()
    results: list[tuple[str, str]] = []
    ranked = sorted(
        [
            record
            for key in [_norm(name), *(_norm(alias) for alias in aliases)]
            for record in registry.get(key, [])
        ],
        key=lambda r: 1 if str(r.get("affiliation_at_election") or "").strip() else 0,
        reverse=True,
    )
    for record in ranked:
        title = record.get("title", "")
        if not title or title in seen:
            continue
        seen.add(title)
        label = record.get("url") or record.get("source") or "registry"
        results.append((title, f"{record.get('source', 'registry')}:{label}"))
    return results


def registry_title_evidence(
    name: str,
    aliases: list[str],
    registry: dict[str, list[dict[str, Any]]] | None,
) -> list[dict[str, Any]]:
    """头衔命中的逐条依据：奖项名、名册来源、URL、年份、当选时机构、Wikidata 人物 QID。"""
    if not registry:
        return []
    # 同一个奖项常来自两份名册：ACL Wiki 只有姓名、Wikidata 带当选时机构。
    # 去重时保留“信息更全”的那条，否则机构字段会被先到的那份空值吃掉，
    # 后面按机构核对身份时就永远只能得到 no_affiliation。
    best: dict[str, tuple[int, dict[str, Any]]] = {}
    order: list[str] = []
    for key in [_norm(name), *(_norm(alias) for alias in aliases)]:
        for record in registry.get(key, []) or []:
            title = str(record.get("title") or "").strip()
            if not title:
                continue
            score = sum(
                1
                for field_name in ("affiliation_at_election", "person_qid", "orcid", "url", "year")
                if str(record.get(field_name) or "").strip()
            )
            if title not in best:
                order.append(title)
                best[title] = (score, record)
            elif score > best[title][0]:
                best[title] = (score, record)
    out: list[dict[str, Any]] = []
    for title in order:
        record = best[title][1]
        out.append(
            {
                "title": title,
                "source": str(record.get("source") or "registry"),
                "url": str(record.get("url") or ""),
                "year": str(record.get("year") or record.get("elected_year") or ""),
                "affiliation_at_election": str(record.get("affiliation_at_election") or ""),
                "person_qid": str(record.get("person_qid") or ""),
                "orcid": norm_orcid(record.get("orcid") or ""),
            }
        )
    return out


def registry_orcid_index(
    registry: dict[str, list[dict[str, str]]] | None,
) -> dict[str, list[dict[str, str]]]:
    """把名册按 ORCID 再建一份索引。

    名册里带 P496 的条目虽然不多（ACL Wiki 那一页只有姓名），但只要作者档案里的
    ORCID 与名册相同，身份就不必再靠机构猜——这是本轮把“头衔核实 0”变成可核实
    的主要通道。
    """
    index: dict[str, list[dict[str, str]]] = {}
    for entries in (registry or {}).values():
        for record in entries:
            key = norm_orcid(record.get("orcid", ""))
            if not key:
                continue
            bucket = index.setdefault(key, [])
            if record not in bucket:
                bucket.append(record)
    return index


# 机构名里的通用词不参与比对，避免"university"这种词让任意两份 PDF 都对上
_AFFIL_STOPWORDS = {
    "university", "universite", "universitat", "college", "institute", "institution",
    "school", "department", "research", "laboratory", "lab", "labs", "center", "centre",
    "the", "of", "at", "and", "for", "inc", "ltd", "limited", "corp", "corporation",
    "technology", "science", "sciences", "engineering", "national", "chinese", "china",
}


def _affiliation_tokens(affiliation: str) -> list[str]:
    tokens = re.findall(r"[a-z\u4e00-\u9fff]+", affiliation.lower())
    return [t for t in tokens if t not in _AFFIL_STOPWORDS and len(t) >= 4]


def _page_tokens(page_text: str, limit: int = 1500) -> set[str]:
    """首页前 1500 字符的词集合：作者与单位在这块，参考文献里的机构名不算该作者的单位。"""
    return set(re.findall(r"[a-z\u4e00-\u9fff]+", page_text.lower()[:limit]))


def _tokens_near_name(page_text: str, name: str, limit: int = 1500, window: int = 300) -> set[str]:
    """只取姓名出现处 ±window 字符内的词。

    光看"首页出现过机构词"不够：一页里往往同时印着多个单位（作者单位表、资助信息、
    脚注），旧口径因此把「同名但单位写另一所高校」的人认成了名册里那位的头衔。
    """
    head = page_text[:limit].lower()
    parts = [p for p in _norm(name).replace("-", " ").split() if p]
    if not head or not parts:
        return set()
    surname = parts[-1]
    tokens: set[str] = set()
    for match in re.finditer(re.escape(surname), head):
        start = max(0, match.start() - window)
        piece = head[start : match.start() + window]
        tokens |= set(re.findall(r"[a-z\u4e00-\u9fff]+", piece))
    return tokens


# 这些词在任何一份中文论文首页都能命中，不能单独拿来"确认"
_GENERIC_AFFIL_TOKENS = {
    "south", "north", "east", "west", "state", "tech", "technology", "national",
    "chinese", "china", "academy", "international", "applied", "information",
    "computer", "engineering", "science", "sciences", "institute", "college",
    "school", "department", "research", "center", "centre", "university",
    "laboratory", "group", "beijing", "shanghai", "hangzhou", "shenzhen",
}


def declared_affiliations(
    name: str,
    aliases: list[str],
    registry: dict[str, list[dict[str, str]]],
) -> list[str]:
    """名册里这个名字（含别名）登记过的当选机构，去重后返回。"""
    out: list[str] = []
    for key in [_norm(name), *(_norm(alias) for alias in aliases)]:
        for record in registry.get(key, []):
            affiliation = str(record.get("affiliation_at_election", "") or "").strip()
            if affiliation and affiliation not in out:
                out.append(affiliation)
    return out


def affiliation_confirmed(
    name: str,
    aliases: list[str],
    registry: dict[str, list[dict[str, str]]],
    page_text: str,
) -> str:
    """判断名单里的机构能否在引用文献首页找到。

    返回 confirmed / unconfirmed / no_affiliation：
    - confirmed：名单机构在首页作者区按词精确命中，且不止一个关键词（或一个足够独特的词）；
    - unconfirmed：名单有机构但首页找不到（可能是同名陌生人，也可能只是换过单位）；
    - no_affiliation：名单本身没有机构字段，无法判断。
    只有 confirmed 才允许把头衔计入高影响力。

    2026-12-16 修：旧版用子串包含，只要首页任何位置出现 "south"/"tech" 这类通用词就判 confirmed，
    实测把两位「同名、但首页单位与名册不同」的作者都判成了 confirmed。
    """
    declared = declared_affiliations(name, aliases, registry)
    if not declared:
        return "no_affiliation"
    near = _tokens_near_name(page_text, name)
    if not near:
        return "unconfirmed"
    for affiliation in declared:
        tokens = _affiliation_tokens(affiliation)
        if not tokens:
            continue
        matched = [token for token in tokens if token in near]
        if len(matched) >= 2:
            return "confirmed"
        if len(matched) == 1:
            token = matched[0]
            if len(token) >= 8 and token not in _GENERIC_AFFIL_TOKENS:
                return "confirmed"
    return "unconfirmed"


def gate_common_name(
    page_match: str,
    name: str,
    aliases: list[str],
    registry: dict[str, list[dict[str, str]]],
    rarity: str,
) -> str:
    """单名（无姓/名之分）时，机构命中只能算疑似：这种名字在任何单位都可能重名。

    注意只对 ``rarity == "common"``（单词姓名）生效；``ambiguous``（名册里同名者
    挂靠多个机构）不降级——首页机构命中是姓名窗口内逐词比对的结果，本身带定位信息，
    名册歧义只写进复核提示，让 人工复核 决定，而不是程序替人否决。
    """
    if page_match == "confirmed" and rarity == "common":
        if len(declared_affiliations(name, aliases, registry)) >= 2:
            return "name_only"
    return page_match


def load_affiliation_overrides(path: str | Path | None) -> dict[str, dict[str, str]]:
    """人工核过的同名判定：citer,verdict,resolved_affiliation,evidence_url,evidence。

    verdict ∈ {same_person, different_person}。键是姓名的归一化形式，
    因为同一篇论文里只出现姓名，不出现机构 ID。
    """
    if not path:
        return {}
    target = Path(path)
    if not target.exists():
        return {}
    table: dict[str, dict[str, str]] = {}
    with open(target, encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            name = str(row.get("citer", "") or "").strip()
            verdict = str(row.get("verdict", "") or "").strip()
            if not name or verdict not in {"same_person", "different_person"}:
                continue
            table[_norm(name)] = {
                "verdict": verdict,
                "resolved_affiliation": str(row.get("resolved_affiliation", "") or "").strip(),
                "evidence": str(row.get("evidence", "") or "").strip(),
                "evidence_url": str(row.get("evidence_url", "") or "").strip(),
            }
    return table


def verify_identity(
    name: str,
    citer_authors: list[str],
    *,
    target_scholar: str = "",
    target_names: list[str] | None = None,
    target_authors: list[str] | None = None,
    target_affiliation: str = "",
    externals: list[ExternalAuthor] | None = None,
    registry: dict[str, list[dict[str, str]]] | None = None,
    authors_from_metadata: bool = False,
    authors_source_label: str = "",
    citer_page_text: str = "",
    affiliation_overrides: dict[str, dict[str, str]] | None = None,
    registry_by_orcid: dict[str, list[dict[str, str]]] | None = None,
    orcid_title_lookup: Callable[[str], tuple[str, list[dict[str, Any]]]] | None = None,
    title_vocabulary: set[str] | None = None,
) -> IdentityResult:
    externals = externals or []
    registry = registry if registry is not None else {}
    rarity = name_rarity(name, registry)
    if not name:
        return IdentityResult(name="", name_rarity=rarity)

    # 不是引用文献作者：不构成身份关系
    if name not in citer_authors:
        return IdentityResult(name=name, name_rarity=rarity)

    # 共同署名：目标学者本人在引用文献作者列表里 → 只记“参与”。
    # 目标学者的中文名不会出现在英文作者表里，必须连英文署名词形一起比，
    # 否则这条规则永远不会触发（中文名 / 英文署名词形）。
    target_keys = {_norm(n) for n in [target_scholar, *(target_names or [])] if n}
    shared = next(
        (a for a in citer_authors if _norm(a) in target_keys), ""
    )
    if shared and _norm(name) in target_keys:
        return IdentityResult(
            name=shared,
            relation="coauthor_only",
            sources=[f"coauthor:{shared}"],
            evidence_quote=f"{shared} 与引用者共同署名该文献，记为参与而非个人评价",
            confidence="high",
            anchor="coauthor",
            name_rarity=rarity,
        )

    overlap = sorted((set(citer_authors) & set(target_authors or [])) - {target_scholar})

    # 论文署名里的 ORCID 是"这篇论文的作者是谁"的硬记录。它一旦存在，
    # 只有 ORCID 全等的外部档案才能代表同一个人：OpenAlex 常把几个同名的人
    # 合并成一个档案，按 display_name 取 h-index 会把别人的 129 次引用
    # 记到这位作者头上（本轮 E002/E009 就是这样）。
    paper_orcids = {
        norm_orcid(ext.orcid)
        for ext in externals
        if ext.source == "oa_authorship" and norm_orcid(ext.orcid)
    }
    orcid_conflict = bool(paper_orcids) and any(
        norm_orcid(ext.orcid) and norm_orcid(ext.orcid) not in paper_orcids
        for ext in externals
        if ext.source != "oa_authorship"
    )

    def same_person(ext: ExternalAuthor) -> bool:
        if not paper_orcids:
            return True
        return norm_orcid(ext.orcid) in paper_orcids

    # 纸面署名没有 ORCID 时，"同一个人"只剩姓名近似匹配：S2/OpenAlex 按姓名返回的
    # 档案经常是同名的另一个人（本轮把 STAR 论文的 Zefeng Cai 认成汕头大学医学院的
    # 那位，把 Maosong Sun 认成江苏师范大学的、Xin Luna Dong 认成集美大学的）。
    # 这类档案只有在"机构也能在原文首页姓名附近核到"时才算同一个人，
    # 否则只能当同名候选：头衔与 h-index 一律不采信。
    corroborated: set[str] = set()
    has_page = bool(str(citer_page_text or "").strip())
    if not paper_orcids and has_page:
        _near = _tokens_near_name(citer_page_text, name)
        for ext in externals:
            if not (ext.affiliation and _display_name_match(name, ext.display_name)):
                continue
            if len([t for t in _affiliation_tokens(ext.affiliation) if t in _near]) >= 2:
                corroborated.add(ext.affiliation)
    # 有首页却核不到机构：只能当同名候选。作者身份（谁写了这篇）仍由作者表决定，
    # 但"这位作者有多知名"不作数，统一降为 medium 并清空头衔与计量。
    # 例外：档案是按引用文献署名里的 OpenAlex 作者 id 直接取的（source=openalex_id），
    # 那是以 id 锚定同一个人，不依赖姓名猜测，也不受首页机构是否印全的影响。
    id_anchored = any(
        ext.source in {"openalex_id", "prestige_id", "s2_id"} for ext in externals
    )
    name_only_profile = bool(
        has_page and not paper_orcids and externals and not id_anchored and not corroborated
    )

    # ORCID 锚点校验：不能单独构成 high。
    # (a) 返回的 display_name 必须与查询名一致（姓+首字母）；
    # (b) 名下作品数 ≥ 1（S2 paperCount）作为交叉校验。
    # (c) 署名里已有 ORCID 时，档案 ORCID 必须与之一致。
    # 不满足任一条则降回 name/low。
    orcid_ok = False
    orcid_source = ""
    for ext in externals:
        if not ext.orcid:
            continue
        if not _display_name_match(name, ext.display_name):
            continue
        if not same_person(ext):
            continue
        if ext.paper_count and ext.paper_count < 1:
            continue
        if name_only_profile:
            continue  # 同名候选：机构与首页对不上，不构成可核验的 ORCID 锚点
        orcid_ok = True
        orcid_source = ext.source
        break

    affil_match = bool(
        target_affiliation
        and any(
            ext.affiliation and affiliation_match(target_affiliation, ext.affiliation)
            for ext in externals
        )
    )

    if orcid_ok:
        anchor, confidence = f"orcid:{orcid_source}", "high"
    elif len(overlap) >= 3:
        anchor, confidence = "coauthor_overlap", "high"
    elif overlap and affil_match:
        anchor, confidence = "affiliation+coauthor", "medium"
    elif authors_from_metadata:
        # 作者名单来自引用文献自身的书目元数据（DOI/标题在书目库查得），
        # “谁写了这篇论文”不再靠姓名搜索猜测：姓名与作者位次都是可靠的，
        # 只是“这个人是否知名”仍需静态头衔名单命中。两者不能混为一谈。
        anchor, confidence = "paper_author_list", "medium"
    elif externals:
        # 有档案但机构核不到：作者身份仍成立（姓名在作者表里），知名度不成立
        anchor, confidence = ("name", "medium") if name_only_profile else ("name", "low")
    else:
        anchor, confidence = "none", "none"

    source_labels = [ext.label() for ext in externals]
    if authors_from_metadata and authors_source_label:
        source_labels = [*source_labels, authors_source_label]
    # 只有姓名（或完全无来源）不构成可核验身份：一律 unverified，头衔留空
    if confidence in {"none", "low"}:
        return IdentityResult(
            name=name,
            sources=source_labels,
            confidence=confidence,
            anchor=anchor,
            name_rarity=rarity,
            evidence_quote=(
                f"仅姓名/弱信号锚点（{anchor}），姓名稀有度={rarity}，不足以核验身份"
                if anchor != "none"
                else "未取得任何可回查的外部作者档案"
            ),
        )

    titles: list[tuple[str, str]] = []
    # 只有姓名、没有 ORCID 支撑的头衔，在常见姓名上等于在赌"同名就是同一人"：
    # 署名 ORCID 已存在时，名册里同名的那位（例如 Tencent 的 Wei Liu）不能算。
    name_titles_allowed = not (paper_orcids and rarity == "ambiguous") and not name_only_profile
    title_evidence = (
        registry_title_evidence(name, [name, *[ext.display_name for ext in externals]], registry)
        if name_titles_allowed
        else []
    )
    for ext in externals:
        if not (ext.url or ext.orcid):
            continue  # 没有可回查地址的头衔一律不采信
        if not same_person(ext):
            continue  # ORCID 对不上：头衔属于另一个同名的人
        if name_only_profile:
            continue  # 机构核不到：这份档案可能是同名者，头衔不能记到引用者头上
        for title in ext.titles:
            if title:
                titles.append((title, ext.label()))
                title_evidence.append(
                    {
                        "title": title,
                        "source": ext.source,
                        "url": ext.url or ext.orcid,
                        "year": "",
                        "affiliation_at_election": ext.affiliation,
                        "person_qid": "",
                    }
                )
    if name_titles_allowed:
        titles.extend(
            _registry_titles(name, [name, *[ext.display_name for ext in externals]], registry)
        )
    deduped: dict[str, str] = {}
    for title, label in titles:
        deduped.setdefault(title, label)

    # ---- ORCID 通道：姓名命中名册但名册没有机构时的唯一硬锚点 ----
    # 引用文献的作者 ORCID 来自书目署名记录（OpenAlex），名册里的 ORCID 来自
    # Wikidata P496；两者全等即可确认“名册上这位”就是“写这篇引用文献的人”。
    orcid_records: list[dict[str, Any]] = []
    orcid_anchor = ""
    for ext in externals:
        key = norm_orcid(ext.orcid)
        if not key or name_only_profile or not _display_name_match(name, ext.display_name):
            continue
        hits = [rec for rec in (registry_by_orcid or {}).get(key, []) if rec.get("title")]
        if hits:
            orcid_records.extend(hits)
            orcid_anchor = orcid_anchor or f"orcid:{key}"
    if not orcid_records and deduped and orcid_title_lookup is not None:
        # 名册没带 ORCID：按作者 ORCID 去 Wikidata 反查获奖记录（强标识，不是姓名猜）
        for ext in externals:
            key = norm_orcid(ext.orcid)
            if not key or not _display_name_match(name, ext.display_name):
                continue
            try:
                person_qid, awards = orcid_title_lookup(key)
            except Exception:  # noqa: BLE001 - 反查失败退回 name_only，不阻塞判定
                continue
            if awards:
                orcid_records.extend(awards)
                orcid_anchor = orcid_anchor or f"orcid:{key}"
                for rec in orcid_records:
                    if person_qid:
                        rec.setdefault("person_qid", person_qid)
                break
    if orcid_records:
        for rec in orcid_records:
            title = str(rec.get("title") or "").strip()
            if not title or title in deduped:
                continue
            if title_vocabulary is not None and title not in title_vocabulary:
                # 只收本轮名册覆盖的奖项类别。ORCID 反查会带出同名的其他领域奖励
                # （实测有 CS 的 Jian Yang 背上生物学奖），这类条目与本任务无关，
                # 留着会把“同名但另一个人”的荣誉算到引用者头上。
                continue
            deduped[title] = f"orcid:{rec.get('orcid', '')}" if rec.get("orcid") else "orcid"
            title_evidence.append(
                {
                    "title": title,
                    "source": rec.get("source", "Wikidata（按 ORCID 反查）"),
                    "url": rec.get("url", ""),
                    "year": rec.get("year", ""),
                    "affiliation_at_election": rec.get("affiliation_at_election", ""),
                    "person_qid": rec.get("person_qid", ""),
                    "orcid": rec.get("orcid", ""),
                }
            )


    position = citer_authors.index(name)
    override = (affiliation_overrides or {}).get(_norm(name))
    if override and override.get("verdict") == "different_person":
        # 人工核过的同名不同人：姓名命中头衔名单纯属重名，头衔一律不采信，
        # 否则“IEEE Fellow 2026 Bin Li”会被安到微软 Mage 团队的 Bin Li 头上。
        reason = override.get("evidence") or "名录机构与文献首页不符"
        return IdentityResult(
            name=name,
            sources=source_labels,
            confidence=confidence,
            anchor=anchor,
            name_rarity=rarity,
            relation="team_work",
            position=position + 1,
            evidence_quote=f"人工核定为同名不同人（{reason}），不采信该头衔",
            titles_match="different_person",
            title_evidence=title_evidence,
        )
    # 作业明确：知名学者出现在共同作者名单中只说明其参与，不等于其个人评价。
    # 因此第一/末位作者记为个人层面；命中头衔但只排在中间位置的，单独记“仅参与”，
    # 不许计入高影响力证据。
    if position in (0, len(citer_authors) - 1):
        relation = "individual_positive"
    elif deduped:
        relation = "team_member"
    else:
        relation = "team_work"
    if name_only_profile:
        # 机构核不到时只在核到的档案里取单位，避免把同名者的机构写上去
        affiliation = next(
            (ext.affiliation for ext in externals if ext.affiliation in corroborated), ""
        )
    else:
        affiliation = next((ext.affiliation for ext in externals if ext.affiliation), "")
    if orcid_records:
        # ORCID 全等已经证明了“同一个人”，不需要再看机构：名单上的任职单位
        # 往往是当选当年，学者换过单位反而会被误判成同名。
        page_match = "orcid_confirmed"
        if confidence != "high":
            confidence = "high"
            anchor = orcid_anchor or "orcid_title"
    else:
        page_match = (
            affiliation_confirmed(name, [ext.display_name for ext in externals], registry, citer_page_text)
            if deduped and citer_page_text
            else ("name_only" if deduped else "")
        )
    if page_match == "confirmed" and rarity == "common":
        # 常见姓氏在同名册里往往对应好几个人：机构撞上只能算疑似，
        # 否则同名但单位不同的作者会被名册里同名的那位认走。
        page_match = gate_common_name(
            page_match, name, [ext.display_name for ext in externals], registry, rarity
        )
    if deduped and override and override.get("verdict") == "same_person":
        # 人工核过是本人（含换单位/双聘）：机构比对可能因为名单写的是旧单位而失败，
        # 这里以人工结论为准，并在证据里留下依据。
        page_match = "confirmed_manual"
        if override.get("resolved_affiliation"):
            affiliation = override["resolved_affiliation"]
    # 计量指标只在"同一个人"有锚点支撑时回填：confidence 至少 medium。
    # 取 display_name 对得上的那条档案，避免把 S2 首条同名者的 h-index 安上来；
    # 署名里带 ORCID 时还要求档案 ORCID 全等，否则宁可不给这个数。
    metrics = [
        ext
        for ext in externals
        if ext.h_index
        and (ext.source in {"openalex_id", "prestige_id", "s2_id"} or _display_name_match(name, ext.display_name))
        and same_person(ext)
        and (paper_orcids or id_anchored or ext.affiliation in corroborated)
    ]
    top_metric = max(metrics, key=lambda e: e.h_index, default=None)
    # 署名 id 锚定的档案，若它历年记录过的机构与"论文自己记录的署名机构"完全没有交集，
    # 就要怀疑这份档案被 OpenAlex 归并过（同名不同人、机构合并）。人的身份仍由 id 锚定，
    # 计量照采纳，但置信度降一档并写明"机构待核"，不当干净结论用。
    # 比较用的是档案全部机构（现职 + 历年），只比现职会把正常跳槽误判成异常。
    metric_mismatch = bool(
        top_metric
        and top_metric.source in {"openalex_id", "prestige_id", "s2_id"}
        and top_metric.affiliation
        and top_metric.affiliation_note
    )
    return IdentityResult(
        name=name,
        affiliation=affiliation,
        titles=sorted(deduped),
        relation=relation,
        sources=sorted(set(source_labels)),
        evidence_quote=(
            f"锚点={anchor}（confidence={confidence}），{name} 是引用文献第 {position + 1} 作者"
            + ("；作者名单取自书目元数据" if anchor == "paper_author_list" else "")
            + ("；未命中本轮抓取的头衔名册" if not deduped else "")
            + (
                "；论文署名 ORCID 与同名外部档案不一致，未采用后者的头衔与计量"
                if orcid_conflict
                else ""
            )
            + (
                "；同名外部档案的机构未在原文首页核到，未采用其头衔与计量"
                if (
                    not paper_orcids
                    and any(ext.h_index for ext in externals)
                    and not corroborated
                )
                else ""
            )
            + (
                "；同名判定经人工核验：{0}".format(override.get("evidence", ""))
                if deduped and override and override.get("verdict") == "same_person"
                else ""
            )
            + (
                (
                    f"；{top_metric.affiliation_note}，疑为平台档案归并，"
                    "计量按署名 id 采纳、机构待核"
                )
                if metric_mismatch
                else ""
            )
        ),
        titles_verified=bool(deduped),
        confidence=confidence,
        anchor=anchor,
        name_rarity=rarity,
        position=position + 1,
        titles_match=page_match,
        h_index=top_metric.h_index if top_metric else 0,
        citation_count=top_metric.citation_count if top_metric else 0,
        metric_source=top_metric.source if top_metric else "",
        title_evidence=title_evidence,
        metric_confidence=(
            "none"
            if not top_metric
            else "medium"
            if metric_mismatch or confidence != "high"
            else "high"
        ),
        metric_anchor=top_metric.label() if top_metric else "",
    )
