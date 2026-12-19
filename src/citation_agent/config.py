"""配置加载与默认值。"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from .paths import CACHE_ROOT, PROJECT_ROOT, resolve

_PROJECT_ROOT = PROJECT_ROOT

# 唯一密钥入口：项目根目录 .env（见 .env.example / docs/api_setup.md）。
# 导入时加载一次，已存在的环境变量优先；后续所有模块统一读 os.environ。
from .utils.env import load_env  # noqa: E402  (放在常量之后，避免循环导入)

load_env(_PROJECT_ROOT)


def env_value(name: str, default: str = "") -> str:
    """统一读取：环境变量（含 .env）优先，读不到用默认值。"""
    return os.environ.get(name) or default

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": "0.1.0",
    "paths": {
        "output_dir": "outputs",
        "cache_dir": ".cache/citation_agent",
        "data_dir": "data",
    },
    # 采集层原始响应（检索结果）的跨轮共享库：本轮抓到的响应同时写一份到这里。
    # 目录化存放，清理、打包、搬迁都是普通文件操作。
    "snapshots_dir": "data/snapshots",
    "http": {
        "timeout": 30,
        "max_retries": 4,
        "backoff_base": 1.5,
        "min_interval": 1.1,
        # 按域名分档的请求间隔（秒/请求）。全局 min_interval 仍是最严兜底：
        # 没在这里列出的域名一律按 1.1s 走。下面这几个值取的是各家公开配额的
        # 一半到三分之一，不是压满：
        #   Semantic Scholar 匿名池 1 RPS        → 1.1s（比配额还保守，撞 429 会拖慢整轮）
        #   OpenAlex 礼貌池 10 RPS               → 0.15s（≈6.7 RPS）
        #   Crossref 礼貌池 50 RPS               → 0.2s（5 RPS）
        #   ORCID 公共接口 24 RPS                → 0.2s（5 RPS）
        #   OpenCitations / DBLP / Wikidata      → 0.3 / 0.5 / 1.0s
        #   arXiv 官方要求"每 3 秒一次"          → 3.0s
        # 真撞到 429/503 时，HttpClient 只把撞墙那个域名的间隔翻倍（封顶 5s），
        # 其它站点不受牵连，下一轮也不会比现在更密。
        "min_interval_by_host": {
            "api.semanticscholar.org": 1.1,
            "api.openalex.org": 0.15,
            "api.crossref.org": 0.2,
            "pub.orcid.org": 0.2,
            "api.orcid.org": 0.2,
            "opencitations.net": 0.3,
            "dblp.org": 0.5,
            "export.arxiv.org": 3.0,
            "arxiv.org": 3.0,
            "www.wikidata.org": 1.0,
            "query.wikidata.org": 1.0,
            "api.github.com": 1.0,
        },
        "slowdown_cap": 5.0,
        "cache_ttl": 86400,
        # 缓存口径，四种：
        #   network（默认）每次真联网，成功回写，失败才用过期缓存兜底并标注
        #   prefer-cache  命中未过期缓存就不联网（省配额，可能拿到 TTL 内的旧响应）
        #   cache-only    不新发检索请求，只用此前真实下载并落盘的论文数据
        #   off           不读不写缓存，纯联网（用来验证"缓存没在替网络"取数"）
        # 默认 network：每个请求真发，缓存只在失败时兜底。其余口径同样写进 run_meta
        # 与报告"运行时局限"，标明这一轮的材料取自哪里、什么时候下的。
        "cache_mode": env_value("CACHE_MODE", "network"),
        # 分路口径：留空表示跟随 cache_mode。两路各自独立，
        #   cache_mode_profile  = 个人信息获取（学者/引用者的作者档案、ORCID、机构、头衔名册）
        #   cache_mode_fulltext = 相关论文全文下载（PDF/HTML 取全文，以及 PDF 字节缓存）
        # 典型用法：--cache-mode cache-only --cache-mode-profile network
        # 表示"全文一点不联网，只补一次作者档案"；反过来也能成立。
        "cache_mode_profile": env_value("CACHE_MODE_PROFILE", ""),
        "cache_mode_fulltext": env_value("CACHE_MODE_FULLTEXT", ""),
    },
    "budget": {
        # 默认不设上限：能检索到多少就取多少（施引候选全部展开、全文全部尝试下载）。
        # 需要限时/限量的场合显式给数字即可——CLI 的 --read-per-target 管"每篇代表作读多少"，
        # 这里的 max_downloads 管"整轮总共下多少"。null 与"这一项不写"等价，都表示不限。
        "max_searches": None,
        "max_downloads": None,
        "max_llm_calls": None,
        "max_wall_seconds": None,
    },
    # 数据源开关：关掉的源一次请求都不发（不是查完再丢）。键与 ingestion/sources.py 的
    # SOURCES 一一对应；Clarivate 需要机构订阅密钥，默认关。
    "sources": {
        "openalex": {"enabled": True},
        "semantic_scholar": {"enabled": True},
        "crossref": {"enabled": True},
        "orcid": {"enabled": True},
        "dblp": {"enabled": True},
        "opencitations": {"enabled": True},
        "clarivate": {"enabled": False},
    },
    # Clarivate / Web of Science（可选补充源；未联调，默认不投运）
    "clarivate": {
        "base_url": "https://api.clarivate.com/apis/wos-starter/v1",
        "api_key": env_value("CLARIVATE_API_KEY"),
        "page_limit": 50,
        # 施引检索沿用 WoS 高级检索字段写法；换订阅端点若语法不同，只改模板不改代码
        "citing_query": "CITING:({uid})",
        "citing_query_doi": "CITING:(DOI:{doi})",
    },
    "selection": {
        "cutoff": "score",
        "score_floor": 6.0,
        "max_rank": 5,
        "band_window_share": 0.5,
        "band_min_gap_share": 0.05,
        "perturbation": 0.2,
        "scenarios": 7,
        "stability_threshold": 0.66,
        "citations_mode": "log",
        "weights": {
            "citations": 1.0,
            "corresponding": 0.5,
            "last_author": 0.5,
            "first_author": 0.5,
            "venue": 0.5,
            "focus": 0.4,
            "review": -0.2,
        },
    },
    "anchor": {
        "min_title_similarity": 0.85,
        "year_tolerance": 1,
    },
    "judgment": {
        "default_window": 1,
        "window_ladder": [1, 3, "paragraph"],
        "max_consecutive_no_new": 10,
        "no_fulltext_ratio_stop": 0.8,
        # 正向类别追加多票采样，降低判强风险；背景类不付额外调用成本。
        "positive_vote_samples": 3,
        # 短引未覆盖完整句/含省略号时，正向类别降级为 unclear。
        "require_quote_complete": True,
        # 判定并发：LLM 调用是整轮的主要等待（典型 5–10s/次），串行会把墙钟全吃掉。
        # 结果按来源顺序回收，编号与内容不随并发度变化。
        "max_workers": 6,
        "parallel_window": 6,
        # 本地预筛选（默认关）：语境里完全找不到目标论文的锚点（标题词、作者-年份、
        # 引用标记）时，直接判 unclear 且不计一次模型调用。开了会少调模型、跑得更快，
        # 但跳过的是"模型本来也可能判出点什么"的边角语境；要不要开由运行设置决定。
        "prefilter": False,
        # 批量判定：把同一篇代表作的多条候选合并进一次请求（1 = 逐条，保持原样）。
        # 端点按分钟限流，合并能把"每分钟 11 条候选"提到"每分钟 11×N 条候选"；
        # 单条解析失败会自动回退成逐条重判，不影响证据完整性。
        "batch_size": 1,
    },
    "retrieval": {
        # 每篇代表作最多读多少篇施引文献全文（0 = 不限，交给 budget.max_downloads 与收口规则）。
        # 施引池里排在前面的几十篇之后基本都是点名式背景引用，读多了只花时间不增证据；
        # 设成 20 这类值可让"4 篇代表作各读 20 篇"成为可控口径，而不是被总预算恰好截断。
        "max_per_target": 0,
        # 下载前列出高声望引用者（头衔名册/高 h-index/priority_citers）的开关与配额
        "prestige_enabled": True,
        "high_prestige_quota": 8,
        # 按 author id 取作者计量的最大次数：null = 不限（原默认 60 会把
        # "有 h-index 计量的引用者"压到 60 人以内，进而压低高声望候选的覆盖）。
        "author_lookup_max": None,
        # 取全文并发：只重叠"等待"，请求速率仍由按域名的限速器控制
        "max_workers": 3,
    },
    "fulltext": {
        "grobid_url": env_value("GROBID_URL"),
        "download_dir": "data/fulltext",
        "max_bytes_mb": 80,
        "per_source_seconds": 90,
        # 不写死 UA：留空时 HttpClient 用 .env 的 CONTACT_EMAIL 拼 mailto，
        # 需要固定 UA 就在 config 里显式给 fulltext.user_agent
        "user_agent": "",
    },
    "ecosystem": {
        "enabled": True,
        "github": True,
        "hosting": True,
        "github_per_rep": 8,
    },
    "llm": {
        # 端点与模型名走 .env，避免把地址写死成 OpenAI 官方端点导致静默降级
        "base_url": env_value("LLM_BASE_URL"),
        "model": env_value("LLM_MODEL", "deepseek-chat"),
        "api_key": env_value("LLM_API_KEY"),
        "timeout": 60,
        "temperature": 0.0,
        # 判定调用的缓存口径，与 HTTP 抓取口径分开：
        #   auto        默认。命中缓存就用，没命中就真调模型
        #   cache-only  只用缓存，没命中按"未核验"降级（不调模型，用于复算）
        # 分开的理由：搜索接口有配额、模型接口没有。为了省搜索配额而把判定也锁死，
        # 会让"用本地已下载的全文复跑"跑出 0 条证据（2026-12-17 实测踩过）。
        "mode": env_value("LLM_MODE", "auto"),
        # 客户端限速（只影响调度，不影响任何一次判定的输入输出）：
        # 实测该端点持续只能吃 ~12–13 次/分钟：3 路齐发立刻 429，2 路齐发短突发也会撞，
        # 撞完收敛下来的稳态都还是 12–13 次/分钟。说明是"按分钟计的配额"，堆线程无用。
        # 所以直接按配额发：默认 11 次/分钟（5.45s 一次），从第一发就不去撞墙；
        # 连续成功可把在飞从 2 抬到 3（延迟重叠），遇 429 全体冷却并把撞墙那档记成天花板。
        "max_requests_per_minute": 11,
        "max_inflight": 2,
        "min_interval": 0.5,
        "max_inflight_ceiling": 3,
        "cooldown_cap": 20.0,
    },
    "report": {
        "template": "src/citation_agent/report/render/template.md",
        "title": "学者引用影响力调研报告",
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


@dataclass
class Config:
    data: dict[str, Any]
    path: Path | None = None

    def get(self, dotted: str, default: Any = None) -> Any:
        current: Any = self.data
        for part in dotted.split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    def set(self, dotted: str, value: Any) -> None:
        """按点号写配置（如 selection.cutoff），缺的中间层自动补 dict。"""
        parts = dotted.split(".")
        current: Any = self.data
        for part in parts[:-1]:
            nxt = current.get(part)
            if not isinstance(nxt, dict):
                nxt = {}
                current[part] = nxt
            current = nxt
        current[parts[-1]] = value

    @property
    def output_dir(self) -> Path:
        return resolve(self.get("paths.output_dir", "outputs"))

    @property
    def cache_dir(self) -> Path:
        # 不配或配成默认值时，走 paths.CACHE_ROOT（支持 CITATION_AGENT_CACHE 迁移）
        raw = self.get("paths.cache_dir", ".cache/citation_agent")
        if str(raw).replace("\\", "/").strip("./") == ".cache/citation_agent".strip("./"):
            return CACHE_ROOT
        return resolve(raw)

    @property
    def data_dir(self) -> Path:
        return resolve(self.get("paths.data_dir", "data"))


SCHOLAR_OVERRIDE_FIELDS: tuple[str, ...] = (
    "name",
    "homepage",
    "affiliation",
    "orcid",
    "focus",
    "year_from",
    "year_to",
)


def apply_overrides(config: Config, overrides: dict[str, Any] | None) -> list[str]:
    """把命令行传入的学者/语料字段写进配置，空值忽略。

    默认配置取 configs/chenlu.yaml，这里只是允许在不改 yaml 的前提下换人：
    `--scholar 张伟 --homepage ... --affiliation ...`。返回实际生效的键，便于日志与测试。
    """
    applied: list[str] = []
    if not overrides:
        return applied
    scholar = config.data.setdefault("scholar", {})
    new_name = str(overrides.get("name") or "").strip()
    old_name = str(scholar.get("name") or "").strip()
    if new_name and new_name != old_name:
        # 换人时旧学者的署名词形、代表作白名单、合作者与 ORCID 全部作废，
        # 否则模板里留存的代表作记录会给新学者的记录凭空加分。
        scholar["name_variants"] = []
        scholar["whitelist_titles"] = []
        scholar["collaborators"] = []
        scholar["orcid"] = ""
        scholar["focus"] = ""
        # 主页与机构属于模板里的那位学者，不清就会拿旧教师页去解析新学者的论文标题
        scholar["homepage"] = ""
        scholar["affiliation"] = ""
        applied.append("scholar.reset_for_new_name")
        # 报告标题里写死了旧学者姓名，不改就出现"旧学者的报告 + 新学者的内容"；
        # 新学者的职称未知，标题只保留姓名，避免继承"副教授"。
        if str(config.get("report.title") or ""):
            config.data.setdefault("report", {})["title"] = f"{new_name}代表作引用影响力调研报告"
            applied.append("report.title")
    for key in SCHOLAR_OVERRIDE_FIELDS:
        value = overrides.get(key)
        if value in (None, ""):
            continue
        config.data.setdefault("scholar", {})[key] = value
        applied.append(f"scholar.{key}")
    variants = [v for v in (overrides.get("variants") or []) if v]
    if variants:
        scholar = config.data.setdefault("scholar", {})
        merged = list(scholar.get("name_variants") or [])
        merged.extend(v for v in variants if v not in merged)
        scholar["name_variants"] = merged
        applied.append("scholar.name_variants")
    titles = [t for t in (overrides.get("whitelist_titles") or []) if t]
    if titles:
        config.data.setdefault("scholar", {})["whitelist_titles"] = titles
        applied.append("scholar.whitelist_titles")
    return applied


def load_config(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    override: dict[str, Any] = {}
    if path:
        with open(path, encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"配置文件必须是 YAML 对象: {path}")
        override = loaded
    data = _deep_merge(DEFAULT_CONFIG, override)
    # 学者档案中的预算覆盖全局默认值，采集、全文和判定共用一套限额。
    data["budget"] = _deep_merge(data["budget"], data.get("scholar", {}).get("budget", {}))
    config = Config(data=data, path=Path(path) if path else None)
    apply_overrides(config, overrides)
    return config
