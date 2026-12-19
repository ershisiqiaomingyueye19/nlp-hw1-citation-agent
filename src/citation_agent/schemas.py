"""跨模块数据契约。

所有在 A（采集）、B（全文与定位）、C（判定与输出）之间传递的对象都在这里定义。
任何字段缺失都应在边界处显式报错，而不是静默使用默认值。
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar

SCHEMA_VERSION = "0.1.0"


class ContractError(ValueError):
    """数据契约不满足时抛出。"""


def require_fields(data: dict[str, Any], fields: tuple[str, ...], name: str) -> None:
    """检查必需字段。空字符串与 None 都视为缺失，0 视为合法值。"""
    missing = [f for f in fields if f not in data or data[f] in (None, "")]
    if missing:
        raise ContractError(f"{name} 缺少必需字段: {', '.join(missing)}")


@dataclass
class ScholarProfile:
    """学者档案（作业一输入契约）。

    homepage / affiliation 允许为空：身份线索至少要有主页、ORCID、机构三者之一，
    由 orchestrator 的 preflight 统一把关，schema 只强制姓名与年份范围。
    """

    name: str
    year_from: int
    year_to: int
    homepage: str = ""
    affiliation: str = ""
    orcid: str | None = None
    budget: dict[str, Any] = field(default_factory=dict)
    focus: str | None = None
    priority_citers: list[str] = field(default_factory=list)
    collaborators: list[str] = field(default_factory=list)
    name_variants: list[str] = field(default_factory=list)
    whitelist_titles: list[str] = field(default_factory=list)

    REQUIRED: ClassVar[tuple[str, ...]] = (
        "name",
        "year_from",
        "year_to",
    )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ScholarProfile:
        require_fields(data, cls.REQUIRED, "ScholarProfile")
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class PaperRecord:
    """论文条目。A 产出，B/C 消费。"""

    paper_id: str
    title: str
    year: int
    venue: str = ""
    doi: str = ""
    source: str = "semantic_scholar"
    is_whitelist: bool = False
    authors: list[str] = field(default_factory=list)
    institutions: list[str] = field(default_factory=list)
    citation_count: int = 0
    abstract: str = ""
    open_access_pdf: str = ""
    best_oa_location: str = ""
    homepage: str = ""
    arxiv_url: str = ""
    author_position: str = ""  # first / last / middle
    is_corresponding: bool = False  # 目标学者是否为通讯作者（沿用数据源的 corresponding 标记）
    citation_context: str = ""  # S2 返回的首条引用片段（全文缺失时只作线索）
    s2_contexts: list[str] = field(default_factory=list)  # S2 给出的全部原文片段
    s2_intents: list[str] = field(default_factory=list)  # S2 意图标签：background/methodology/result
    s2_influential: bool = False  # S2 的 isInfluential：引用对原文有实质影响
    is_review: bool = False
    venue_tier: float = 0.0
    focus_match: float = 0.0
    dedup_key: str = ""
    source_ids: dict[str, list[str]] = field(default_factory=dict)
    citation_counts: dict[str, int] = field(default_factory=dict)
    author_details: list[dict] = field(default_factory=list)
    locations: list[dict] = field(default_factory=list)

    REQUIRED: ClassVar[tuple[str, ...]] = ("paper_id", "title", "year")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PaperRecord:
        require_fields(data, cls.REQUIRED, "PaperRecord")
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class RepresentativePaper:
    """代表作：论文条目 + 分数 + 分项 + 扰动稳定性。"""

    paper: PaperRecord
    score: float
    components: dict[str, float]
    stability: float
    selected: bool

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CitationSource:
    """去重后的施引来源。所读版本在获取全文后确定。"""

    source_id: str
    title: str
    year: int
    doi: str = ""
    dedup_key: str = ""
    read_version: str = ""
    alt_versions: list[str] = field(default_factory=list)
    url: str = ""
    open_access_pdf: str = ""
    best_oa_location: str = ""
    arxiv_url: str = ""
    homepage: str = ""
    s2_id: str = ""
    openalex_id: str = ""
    authors: list[str] = field(default_factory=list)
    # 作者名单的出处：bibliographic_metadata（DOI/标题在书目库查得）或空（未知）。
    # 决定身份核验能否用“论文自身作者表”作为锚点，而不是退化到按姓名猜人。
    authors_from: str = ""
    venue: str = ""
    author_details: list[dict] = field(default_factory=list)
    locations: list[dict] = field(default_factory=list)
    observed_in: list[str] = field(default_factory=list)
    source_ids: dict[str, list[str]] = field(default_factory=dict)
    # S2 的引用级元数据：片段可用于 triage 与"未读正文"的线索表，
    # isInfluential 用于在下载预算有限时决定先读哪几篇。
    s2_contexts: list[str] = field(default_factory=list)
    s2_intents: list[str] = field(default_factory=list)
    s2_influential: bool = False
    # 下载预算有限：引用者声望在取全文前由 ingestion/prestige.py 派生，
    # 供 incoming._priority 与编排层的高价值配额使用（不随旧产物强求）。
    prestige_score: float = 0.0
    prestige_basis: list[str] = field(default_factory=list)
    author_prestige: dict[str, Any] = field(default_factory=dict)

    REQUIRED: ClassVar[tuple[str, ...]] = ("source_id", "title", "year")

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CitationSource:
        require_fields(data, cls.REQUIRED, "CitationSource")
        known = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CitationPoint:
    """引用点：一句话 + 位置信息。B 产出。"""

    source_id: str
    sentence_id: int
    page: int
    paragraph: int
    char_start: int
    char_end: int
    section_title: str
    is_approx: bool
    matched_ref_id: str
    sentence: str
    target_ref_id: str = ""
    # biblio_ref：经参考文献条目核对；keyword：无 GROBID 时按关键词+引用标记降级定位
    match_method: str = "biblio_ref"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ContextBundle:
    """语境包：引用点 + 三档窗口 + 实际所用档位。"""

    point: CitationPoint
    windows: dict[str, str]
    used_level: str
    text: str
    # 目标论文身份（标题/作者/年份/出处）。判定必须知道"这句话在说哪篇"，
    # 否则同一句里并排引用的另一篇系统会被当成本文对目标的评价（E207）。
    target_hint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EvidenceItem:
    """证据条目。C 定字段、A 填、B 校验。"""

    evidence_id: str
    source_id: str
    target_paper_id: str
    read_version: str
    location: dict[str, Any]
    quote: str
    labels: dict[str, str]
    category: str
    identity: dict[str, Any]
    verification_source: str
    link: str
    status: str
    context: str = ""  # 判定时实际读的上下文（±1 句），报告里做语境高亮
    quote_verified: bool = False
    note: str = ""
    judge_method: str = ""  # llm / heuristic，报告与统计据此区分判定来源
    review_status: str = "not_run"  # passed / rejected / skipped / not_run / not_applicable
    support_unit: str = ""  # 聚合支持单元 id：来源 × 代表作
    citation_count: int = 1  # 该支持单元内命中的引用处数
    support_category: str = ""  # 支持单元级最终类别（取最强证据）
    s2_intents: list[str] = field(default_factory=list)  # 施引论文的 S2 意图标签，用于交叉核验
    # 判定质量与溯源：短引是否完整句、是否多票不一致/低置信、判定是否来自 LLM 缓存。
    # 旧产物缺这些字段时按默认值读取，不破坏兼容。
    quote_complete: bool = True
    low_confidence: bool = False
    judge_cached: bool = False
    judge_model: str = ""
    prompt_version: str = ""
    judge_extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DecisionRecord:
    """一次由中间证据触发的决策。"""

    decision_id: str
    trigger: str
    observation: str
    action: str
    before: str
    after: str
    phase: str
    timestamp: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# 决策按“这件事把流程推向哪里”归四类：中间证据不够就去补、人是同名的就核、
# 判错了就改判、材料到了上限就停。归类只由 phase 决定，报告与看板共用这一份，
# 避免同一批 decisions.jsonl 在两个地方被讲成两种故事。
DECISION_CATEGORIES: dict[str, tuple[str, ...]] = {
    "补查与召回": ("resolve", "preflight", "retrieve", "locate", "collect", "select", "ecosystem"),
    "身份核验": ("identity", "disambiguate"),
    "过滤修正": ("review", "judge"),
    "停止决策": ("stop",),
}
DECISION_CATEGORY_ORDER = tuple(DECISION_CATEGORIES)


def decision_category(phase: str) -> str:
    """把一条决策落到四类之一；认不出的 phase 归到补查，绝不丢条目。"""
    for name, phases in DECISION_CATEGORIES.items():
        if phase in phases:
            return name
    return DECISION_CATEGORY_ORDER[0]


def new_evidence_id(index: int) -> str:
    # 三位起：超过 99 条时 E01…E99,E100 的字符串顺序会乱（E100 排在 E10 后面），
    # 校验器按字典序比对就会报"编号不连续"。102 条的实测运行踩过这个坑。
    return f"E{index:03d}"


def new_decision_id(index: int) -> str:
    return f"D{index:03d}"
