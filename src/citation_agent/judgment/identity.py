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

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_REGISTRY = Path(__file__).resolve().parents[3] / "examples" / "identity" / "titles_registry.json"

# 常见姓氏：仅用于给“只有姓名”的锚点降权，不参与任何推断
COMMON_NAMES = {
    "wang", "li", "zhang", "liu", "chen", "yang", "zhao", "huang", "zhou", "wu",
    "xu", "sun", "ma", "zhu", "hu", "guo", "he", "gao", "lin", "luo",
    "smith", "johnson", "lee", "kim", "chen", "wang", "li", "zhang", "liu",
    "王", "李", "张", "刘", "陈", "杨", "赵", "黄", "周", "吴",
}

# 机构别名：中文名与英文名/缩写视为同一机构，避免字符串全等导致永不匹配
AFFILIATION_ALIASES: dict[str, tuple[str, ...]] = {
    "北京邮电大学": ("beijing university of posts and telecommunications", "bupt"),
    "清华大学": ("tsinghua university",),
    "北京大学": ("peking university",),
    "中国科学院": ("chinese academy of sciences", "cas"),
    "微软研究院": ("microsoft research",),
}


def _norm_affiliation(value: str) -> str:
    return re.sub(r"[\s\-_,，。()（）]+", "", value.lower())


def affiliation_match(target: str, candidate: str) -> bool:
    """机构匹配：归一化后全等或别名表匹配。

    不做子串包含（"中国科学院" 会误匹配 "中国科学院大学"）；
    别名表显式登记中英文名/缩写，避免字符串全等导致永不匹配。
    """
    if not target or not candidate:
        return False
    left, right = _norm_affiliation(target), _norm_affiliation(candidate)
    if not left or not right:
        return False
    # 归一化后全等（去空格/标点/大小写后比较）
    if left == right:
        return True
    # 别名表：同一机构的别名归为同一组
    for canonical, aliases in AFFILIATION_ALIASES.items():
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
        }


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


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
    避免 "Wei Wang" 与 "Wang Wei"（词序不同）误判为同一人。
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


def name_rarity(name: str) -> str:
    tokens = [token for token in _norm(name).replace("-", " ").split() if token]
    if not tokens:
        return "unknown"
    if len(tokens) == 1 or any(token in COMMON_NAMES for token in tokens):
        return "common"
    return "rare"


def load_title_registry(path: str | Path | None = None) -> dict[str, list[dict[str, str]]]:
    """加载静态头衔名单：{归一化姓名: [{title, source, url}]}。"""
    target = Path(path) if path else DEFAULT_REGISTRY
    if not target.exists():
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
    for key in [_norm(name), *(_norm(alias) for alias in aliases)]:
        for record in registry.get(key, []):
            title = record.get("title", "")
            if not title or title in seen:
                continue
            seen.add(title)
            label = record.get("url") or record.get("source") or "registry"
            results.append((title, f"{record.get('source', 'registry')}:{label}"))
    return results


def verify_identity(
    name: str,
    citer_authors: list[str],
    *,
    target_scholar: str = "",
    target_authors: list[str] | None = None,
    target_affiliation: str = "",
    externals: list[ExternalAuthor] | None = None,
    registry: dict[str, list[dict[str, str]]] | None = None,
) -> IdentityResult:
    externals = externals or []
    registry = registry if registry is not None else {}
    rarity = name_rarity(name)
    if not name:
        return IdentityResult(name="", name_rarity=rarity)

    # 不是引用文献作者：不构成身份关系
    if name not in citer_authors:
        return IdentityResult(name=name, name_rarity=rarity)

    # 共同署名：目标学者本人在引用文献作者列表里 → 只记“参与”
    if target_scholar and target_scholar in citer_authors:
        return IdentityResult(
            name=name,
            relation="coauthor_only",
            sources=[f"coauthor:{target_scholar}"],
            evidence_quote=f"{target_scholar} 与引用者共同署名该文献，记为参与而非个人评价",
            confidence="high",
            anchor="coauthor",
            name_rarity=rarity,
        )

    overlap = sorted((set(citer_authors) & set(target_authors or [])) - {target_scholar})

    # ORCID 锚点校验：不能单独构成 high。
    # (a) 返回的 display_name 必须与查询名一致（姓+首字母）；
    # (b) 名下作品数 ≥ 1（S2 paperCount）作为交叉校验。
    # 不满足任一条则降回 name/low。
    orcid_ok = False
    orcid_source = ""
    for ext in externals:
        if not ext.orcid:
            continue
        if not _display_name_match(name, ext.display_name):
            continue
        if ext.paper_count and ext.paper_count < 1:
            continue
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
    elif externals:
        anchor, confidence = "name", "low"
    else:
        anchor, confidence = "none", "none"

    source_labels = [ext.label() for ext in externals]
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
    for ext in externals:
        if not (ext.url or ext.orcid):
            continue  # 没有可回查地址的头衔一律不采信
        for title in ext.titles:
            if title:
                titles.append((title, ext.label()))
    titles.extend(_registry_titles(name, [ext.display_name for ext in externals], registry))

    deduped: dict[str, str] = {}
    for title, label in titles:
        deduped.setdefault(title, label)

    position = citer_authors.index(name)
    relation = "individual_positive" if position in (0, len(citer_authors) - 1) else "team_work"
    affiliation = next((ext.affiliation for ext in externals if ext.affiliation), "")
    return IdentityResult(
        name=name,
        affiliation=affiliation,
        titles=sorted(deduped),
        relation=relation,
        sources=sorted(set(source_labels)),
        evidence_quote=(
            f"锚点={anchor}（confidence={confidence}），{name} 是引用文献第 {position + 1} 作者"
        ),
        titles_verified=bool(deduped),
        confidence=confidence,
        anchor=anchor,
        name_rarity=rarity,
    )
