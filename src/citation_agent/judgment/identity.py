"""引用者身份核验。

原则：头衔与关系必须有外部来源；查不到就写“未核实”，禁止模型回忆。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class IdentityResult:
    name: str
    affiliation: str = ""
    titles: list[str] = field(default_factory=list)
    relation: str = "unverified"  # individual_positive / team_work / coauthor_only / unverified
    sources: list[str] = field(default_factory=list)
    evidence_quote: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "affiliation": self.affiliation,
            "titles": self.titles,
            "relation": self.relation,
            "sources": self.sources,
            "evidence_quote": self.evidence_quote,
        }


def verify_identity(
    name: str,
    citer_authors: list[str],
    author_sources: dict[str, list[str]] | None = None,
    affiliation: str = "",
    titles: list[str] | None = None,
) -> IdentityResult:
    """依赖已抓取的外部来源（官方名单页 / 机构主页）。

    - 无来源 → unverified；
    - 有来源且为第一/末位作者 → individual_positive；
    - 有来源但仅出现在中间作者 → team_work；
    - 仅同名但不在作者列表 → 不构成关系。
    """
    sources = (author_sources or {}).get(name, [])
    if name not in citer_authors or not sources:
        return IdentityResult(name=name, affiliation=affiliation)

    position = citer_authors.index(name)
    relation = "individual_positive" if position in (0, len(citer_authors) - 1) else "team_work"
    return IdentityResult(
        name=name,
        affiliation=affiliation,
        titles=titles or [],
        relation=relation,
        sources=sources,
        evidence_quote=f"{name} 出现在引用文献作者列表中（第 {position + 1} 作者）",
    )
