"""端到端编排：只做依赖装配与串联，四个 stage 已拆到独立模块。

阶段：resolve → disambiguate → select → collect → locate → judge → aggregate → report
每个 stage 是独立函数（agent/stages/ 包下），不共享可变状态，便于分工修改与单测。
"""

from __future__ import annotations

import json
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..agent.llm import LLMClient
from ..config import Config, load_config
from ..fulltext import library, parsecache
from ..fulltext.anchor import derive_citation_aliases
from ..fulltext.context import select_points
from ..fulltext.parser import load_document
from ..fulltext.resolver import FulltextResult
from ..fulltext.tei_resolver import TeiResolver
from ..impact.ecosystem import collect_ecosystem
from ..ingestion.budget import Budget, BudgetExceeded
from ..ingestion.clarivate import ClarivateClient
from ..ingestion.clients import OpenAlexClient, SemanticScholarClient
from ..ingestion.pipeline import prepare, write_collection
from ..ingestion.snapshots import SnapshotClient
from ..ingestion.sources import SOURCE_KEYS, SOURCE_LABELS, source_policy
from ..ingestion.versions import mark_read_version
from ..judgment.identity import (
    ExternalAuthor,
    configure_affiliation_aliases,
    load_affiliation_overrides,
    load_title_registry,
    merge_title_registries,
    registry_orcid_index,
    title_registry_from_payload,
)
from ..judgment.policy import DecisionLog, PolicyEngine
from ..judgment.prefetch import stats as prefetch_stats
from ..judgment.titles import fetch_orcid_awards, fetch_registry_sources
from ..paths import resolve, run_dir
from ..schemas import (
    EvidenceItem,
    ScholarProfile,
)
from ..utils.cache import LLM_MODE_LABEL, MODE_LABEL, DiskCache, normalize_llm_mode, normalize_mode
from ..utils.env import load_env
from ..utils.http import HttpClient
from ..utils.logging import setup_logging
from ..utils.progress import Progress
from ..utils.text import (
    is_bibliography_evidence,
    is_title_only_quote,
    looks_like_reference_entry,
    title_in_head,
)
from .prompts import PROMPT_VERSION
from .stages.aggregate import (
    identity_eminence,
    intent_agreement,
    stage_aggregate,
    stage_final_stop_check,
    write_and_validate,
)
from .stages.collect import stage_collect
from .stages.judge import (
    person_cache_stats,
    prefetch_point_key,
    prefetch_source_points,
    reset_online_cache,
    stage_judge_point,
)
from .stages.locate import stage_locate

PROJECT_ROOT = Path(__file__).resolve().parents[3]


@dataclass
class _PreparedSource:
    """一条来源"取全文 → 定位 → 身份核验"的结果。

    并发改造的关键约束：这个阶段会写三种共享状态（决策日志、覆盖统计、名单外列表）。
    为了既提速又不让日志顺序随线程调度漂移，阶段内只把要说的话攒进 `records`、
    把计数攒进 `coverage`，由主线程按来源顺序统一补记。
    """

    target: Any
    source: Any
    # ready=有可判定语境；no_fulltext=五跳都没拿到正文；mismatch=下到的不是这篇；
    # budget=取全文时预算耗尽（由主线程收口）
    status: str = "ready"
    points: list[Any] = field(default_factory=list)
    document: Any = None
    identity: Any = None
    unverified: bool = False
    # 墙钟不足、跳过了在线作者档案查询（由主线程汇总成一条决策，避免每个来源各记一次）
    wall_skip: bool = False
    snippet_lead: dict[str, Any] | None = None
    records: list[dict[str, Any]] = field(default_factory=list)
    coverage: dict[str, int] = field(default_factory=dict)


class CitationAgent:
    def __init__(
        self,
        config_path: str | Path,
        offline: bool = False,
        output_dir: str | Path | None = None,
        corpus: str = "auto",
        overrides: dict[str, Any] | None = None,
        cache_mode: str | None = None,
        llm_mode: str | None = None,
        sources: dict[str, bool] | None = None,
        identity_live: bool | None = None,
        cache_mode_profile: str | None = None,
        cache_mode_fulltext: str | None = None,
    ) -> None:
        self.config: Config = load_config(config_path, overrides=overrides)
        # 数据源开关必须在"建客户端"之前落进配置：关掉的源连客户端都不会创建。
        for key, enabled in (sources or {}).items():
            if key in SOURCE_KEYS:
                self.config.set(f"sources.{key}.enabled", bool(enabled))
        # 机构别名只从配置来：代码不登记任何具体机构，换学者改 yaml 即可
        self.affiliation_aliases = configure_affiliation_aliases(
            self.config.get("identity.affiliation_aliases") or {}
        )
        load_env()  # 直接以脚本/库方式调用时也认 .env，不只 CLI 入口
        self.offline = offline
        # corpus: auto / demo / online
        # auto = offline 时用合成 demo 数据，否则走在线接口。
        # 不存在"读本地已抓语料"的分支：调查范围由输入决定，数据一律运行时抓取。
        # 只有一种语料来源：运行时按输入范围联网抓取。
        # 离线只用于 --replay 重放已经跑过的元数据快照，不接受任何预置论文语料。
        self.corpus = "online" if corpus == "auto" else corpus
        if self.corpus != "online":
            raise ValueError(
                f"未知语料模式: {corpus}（只支持 online：材料必须由程序运行时下载）"
            )
        # 缓存口径：命令行 > 配置 http.cache_mode > 默认 network。
        # 默认联网优先，缓存只做兜底；换成 cache-only 这种"没联网就出结论"的模式时，
        # 模式名会写进 run_meta 与报告，读的人不会把它当成一次真实抓取。
        self.cache_mode = normalize_mode(cache_mode or self.config.get("http.cache_mode", "network"))
        # 两段独立口径：个人信息获取（作者档案/ORCID/机构/名册）与论文全文下载可以各走各的。
        # 留空即跟随全局 cache_mode，行为与之前完全一致。
        self.profile_cache_mode = normalize_mode(
            cache_mode_profile or self.config.get("http.cache_mode_profile") or self.cache_mode
        )
        self.fulltext_cache_mode = normalize_mode(
            cache_mode_fulltext or self.config.get("http.cache_mode_fulltext") or self.cache_mode
        )
        # LLM 判定口径与 HTTP 抓取口径分开：搜索接口有配额，模型接口没有。
        # 只认 auto / cache-only 两种（LLM 侧没有"缓存优先"的意义，也没有"off"）。
        self.llm_mode = normalize_llm_mode(llm_mode or self.config.get("llm.mode", "auto"))
        # 身份核验补查开关：只在 cache-only 轮里放行作者档案查询（一次性的"最后验证"）。
        self.identity_live = bool(
            identity_live
            if identity_live is not None
            else self.config.get("identity.allow_live_in_cache_only", False)
        )
        self.output_dir = run_dir(output_dir) if output_dir else self.config.output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.budget = Budget(limits=dict(self.config.get("budget", {})))
        self.decision_log = DecisionLog(self.output_dir / "decisions.jsonl")
        self.policy = PolicyEngine(self.config.get("judgment", {}))
        self._decision_index = 0
        # 判定阶段用线程池并发，record_fn 会被多个线程同时调用：
        # 序号自增与写盘必须原子，否则会撞号或写出交错的行。
        self._record_lock = threading.Lock()
        self._coverage_lock = threading.Lock()

        self.http: HttpClient | None = None
        self.s2: SemanticScholarClient | None = None
        self.openalex: OpenAlexClient | None = None
        self.clarivate: ClarivateClient | None = None
        # 数据源开关：关掉的源这里就把客户端置 None，下游各处已有 None 守卫，
        # 因此"关源"是真的不登录请求队列，而不是查完再丢弃。
        self.source_policy = source_policy(self.config)
        self.ecosystem: dict[str, Any] = {}
        # 头衔名册的抓取报告（哪几份、各多少条、失败原因），写进 run_meta 供报告引用
        self.registry_report: list[dict[str, Any]] = []
        if not offline:
            cache = DiskCache(self.config.cache_dir, ttl=int(self.config.get("http.cache_ttl", 86400)))
            # 记下 HTTP 层缓存实例，run_meta 里要用它的 hits 说明"哪些数据来自缓存"
            self.http_cache = cache
            self.http = HttpClient(
                cache=cache,
                timeout=int(self.config.get("http.timeout", 30)),
                max_retries=int(self.config.get("http.max_retries", 4)),
                backoff_base=float(self.config.get("http.backoff_base", 1.5)),
                min_interval=float(self.config.get("http.min_interval", 1.1)),
                user_agent=(
                    str(self.config.get("fulltext.user_agent"))
                    if self.config.get("fulltext.user_agent")
                    else None
                ),
                max_retry_wait=float(self.config.get("http.max_retry_wait", 20)),
                cache_mode=self.cache_mode,
                scope_modes={
                    "profile": self.profile_cache_mode,
                    "fulltext": self.fulltext_cache_mode,
                },
                # 按域名分档：S2 1.1s、OpenAlex 0.15s、Crossref 0.2s…… 没配的仍走全局 1.1s
                min_interval_by_host=self.config.get("http.min_interval_by_host") or {},
                slowdown_cap=float(self.config.get("http.slowdown_cap", 5.0)),
            )
            if self.source_policy.get("semantic_scholar", True):
                self.s2 = SemanticScholarClient(self.http, self.budget)
            if self.source_policy.get("openalex", True):
                self.openalex = OpenAlexClient(self.http, self.budget)
            # Clarivate 是可选补充源：默认关闭；打开但没有密钥时也不建客户端，
            # 由 _record 在 identity 阶段写明原因，绝不"假装查过"。
            if self.source_policy.get("clarivate", False):
                self.clarivate = ClarivateClient(
                    self.http,
                    self.budget,
                    api_key=self.config.get("clarivate.api_key") or None,
                    base_url=self.config.get("clarivate.base_url") or None,
                    limit=int(self.config.get("clarivate.page_limit", 50)),
                )
                if not self.clarivate.available:
                    self._record(
                        trigger="Clarivate 已启用但缺少密钥",
                        observation="未配置 CLARIVATE_API_KEY，WoS 请求全部跳过",
                        action="其余启用的源照常采集；Clarivate 不产生任何证据",
                        before="sources.clarivate.enabled = true",
                        after="跳过 WoS（记录原因，不伪造成功）",
                        phase="resolve",
                    )
                    self.clarivate = None

        # 2026-12-12 实测：OpenAlex /authors 返回 429 Insufficient budget（当日配额耗尽，
        # Retry-After 66652s）；S2 author/search 虽 200，但无 key 时返回 "Cao Rui-sheng"
        # 这类缩写实体且无 ORCID/机构，按姓名搜人反而制造同名混淆。
        # 因此身份核验改用引用文献自身的书目元数据作者表作锚点，S2/OpenAlex 仅兜底；
        # 任一源被限流都降级为“未核验”，不阻塞整轮。
        self._s2_for_identity = self.s2

        self.download_dir = resolve(self.config.get("fulltext.download_dir", "data/fulltext"))
        self.resolver = TeiResolver(
            self.config.get("fulltext", {}),
            self.http,
            self.budget,
            download_dir=self.download_dir,
            cache_mode=self.fulltext_cache_mode,
            scholar=str(self.config.get("scholar.name", "") or ""),
        )
        # 全文轨迹按本轮输出目录名打标，统计脚本可只取本轮
        if hasattr(self.resolver, "run_id"):
            self.resolver.run_id = Path(self.output_dir).name

        # demo 语料是管线自检，不调用 LLM：否则 .env 里配了 key 之后，
        # 一次网络抖动就会把 120 秒的墙钟预算耗在连接超时上（曾出现 5 条证据掉成 1 条）。
        # off 模式下 LLM 回复也不进缓存，否则"不用任何缓存"就只对 HTTP 生效、名不副实
        # 判定结果不进任何缓存：缓存目录只放网络响应、下载的全文与解析出的正文。
        self.llm_cache = None
        self.llm = LLMClient(
                base_url=self.config.get("llm.base_url"),
                model=self.config.get("llm.model"),
                api_key=self.config.get("llm.api_key") or None,
                timeout=int(self.config.get("llm.timeout", 60)),
                temperature=float(self.config.get("llm.temperature", 0.0)),
                max_retries=int(self.config.get("llm.max_retries", 3)),
                backoff_base=float(self.config.get("llm.backoff_base", 2.0)),
                budget_spend=self.budget.spend,
                cache=self.llm_cache,
                cache_only=self.llm_mode == "cache-only",
                bypass_cache=self.llm_mode == "live",
                max_inflight=int(self.config.get("llm.max_inflight", 3)),
                min_interval=float(self.config.get("llm.min_interval", 0.4)),
                inflight_ceiling=int(self.config.get("llm.max_inflight_ceiling", 5)),
                cooldown_cap=float(self.config.get("llm.cooldown_cap", 20.0)),
                max_requests_per_minute=float(self.config.get("llm.max_requests_per_minute", 0) or 0) or None,
            )

    # ---------- 学者与代表作 ----------

    def _record(self, **kwargs: Any) -> None:
        with self._record_lock:
            self._decision_index += 1
            record = self.policy.record(self._decision_index, **kwargs)
            self.decision_log.append(record)

    @staticmethod
    def _externals_for_name(name: str, fixture: dict[str, dict[str, Any]]) -> list[ExternalAuthor]:
        record = fixture.get(name)
        if not record:
            return []
        return [
            ExternalAuthor(
                source=str(record.get("source", "fixture")),
                display_name=str(record.get("display_name", name)),
                affiliation=str(record.get("affiliation", "")),
                orcid=str(record.get("orcid", "")),
                titles=[str(t) for t in record.get("titles", [])],
                url=str(record.get("url", "")),
                paper_count=int(record.get("paper_count", 1)),
            )
        ]

    # ---------- 编排 ----------

    def _preflight(self, profile: ScholarProfile) -> None:
        """真实运行前的输入体检：占位地址直接失败，ORCID 缺失给出降级告警。

        输入只需要学者消歧线索（姓名 / 主页 / ORCID / 机构）与调查范围；
        代表作由程序在运行时从抓到的发表记录里筛，配置不再预先指定篇目。
        """
        if self.offline:
            return
        problems: list[str] = []
        if not profile.name:
            problems.append("scholar.name 为空")
        homepage = (profile.homepage or "").strip()
        placeholder = "example.org" in homepage or "replace-with" in homepage
        if placeholder:
            problems.append("scholar.homepage 仍是占位地址，请换成真实主页或学院教师页")
        # 主页 / ORCID / 机构都是消歧线索，三者至少要有其一；只有姓名时无法排除同名作者。
        # 机构单独作锚点时召回与置信度都会下降，但不应因此拒绝启动。
        affiliation = (profile.affiliation or "").strip()
        if not homepage and not profile.orcid and not affiliation:
            problems.append("主页、ORCID 与机构都为空，无法确认同名作者（至少填一项）")
        if problems:
            raise RuntimeError(
                "真实运行输入未就绪："
                + "；".join(problems)
                + "。可用 --scholar NAME --homepage URL --orcid ... 等参数覆盖配置。"
            )
        if not homepage and profile.orcid:
            self._record(
                trigger="输入配置告警",
                observation="目标学者未提供主页，仅用 ORCID 与姓名/机构消歧",
                action="继续运行；作者档案由 ORCID 反查，主页作品列表这一路跳过",
                before="主页 + ORCID 双线索",
                after="仅 ORCID 单线索（召回可能略低）",
                phase="preflight",
            )
        if not homepage and not profile.orcid and affiliation:
            self._record(
                trigger="输入配置告警",
                observation=f"目标学者只给了姓名与机构（{affiliation}），没有主页与 ORCID",
                action="继续运行；以机构 + 姓名在 OpenAlex/S2 检索并做同名打分，结论里标注置信度偏低",
                before="主页 / ORCID 锚点",
                after="姓名 + 机构弱锚点（同名风险与漏检率上升）",
                phase="preflight",
            )
        if not getattr(self.llm, "api_key", None) and not self.config.get(
            "judgment.allow_heuristic", False
        ):
            problems.append(
                "未配置 LLM（LLM_API_KEY / LLM_BASE_URL / LLM_MODEL），判定会退化成关键词规则；"
                "确认要用关键词基线演示时加 --allow-heuristic 或设 judgment.allow_heuristic: true"
            )
        if problems:
            raise RuntimeError(
                "真实运行输入未就绪："
                + "；".join(problems)
                + "。可将 --scholar NAME --homepage URL 覆盖配置；"
                "离线自检用 configs/demo.yaml --offline。"
            )
        if not profile.orcid:
            self._record(
                trigger="输入配置告警",
                observation="目标学者 ORCID 为空",
                action="继续运行，但作者消歧与身份核验置信度下降",
                before="高置信锚点",
                after="降级为姓名/机构锚点",
                phase="preflight",
            )

    def _prepare_source(
        self,
        target: Any,
        source: Any,
        *,
        fixture_path: str | None,
        aliases: tuple[str, ...] | list[str],
        min_similarity: float,
        year_tolerance: int,
        max_points_per_source: int,
        identity_cache: dict[str, Any],
        profile: ScholarProfile,
        identity_fixture: dict[str, dict[str, Any]],
        title_registry: dict[str, list[dict[str, str]]],
        affiliation_overrides: dict[str, str],
        registry_by_orcid: dict[str, list[dict[str, str]]] | None = None,
        orcid_title_lookup: Any = None,
        title_vocabulary: set[str] | None = None,
    ) -> _PreparedSource:
        """取全文 → 解析 → 定位 → 身份核验，返回"待判定语境"。

        在取全文池里执行：只读共享缓存/预算/限速器，写操作全部攒进返回值的
        `records` 与 `coverage`，由主线程按来源顺序补记（日志与计数不会随调度漂移）。
        """
        prepared = _PreparedSource(target=target, source=source)
        cov = prepared.coverage
        # stage_locate 用 += 记账，先给这两个键归零（主线程合并时再累加）
        cov["cited_but_no_context"] = 0
        cov["located"] = 0

        def note(**kwargs: Any) -> None:
            prepared.records.append(dict(kwargs))

        cov["fulltext_attempted"] = 1
        try:
            result = self.resolver.resolve(source, fixture_path=fixture_path)
        except BudgetExceeded:
            # 预算耗尽必须整体收口：交给主线程判定并停轮，不在这里吞掉
            raise
        except Exception as exc:  # noqa: BLE001 - 单篇失败不能拖垮整轮
            result = FulltextResult(
                source_id=source.source_id,
                status="no_fulltext",
                reason_codes=[f"resolver_error:{type(exc).__name__}"],
            )
            note(
                trigger="取全文异常",
                observation=f"{source.source_id} {type(exc).__name__}: {exc}"[:200],
                action="该来源记 no_fulltext，继续下一篇",
                before="待判定",
                after="用途未知",
                phase="retrieve",
            )

        if result.status != "fulltext":
            prepared.status = "no_fulltext"
            cov["no_fulltext"] = 1
            # 五跳都失败时，S2 的引用片段只能当“线索”，不能替代正文：
            # 单列成 snippet_leads，既不进证据表也不进正向统计，
            # 报告里明说“有片段、未读正文”，避免把摘要措辞当成正文评价。
            if source.s2_contexts:
                cov["snippet_only"] = 1
                prepared.snippet_lead = {
                    "source_id": source.source_id,
                    "title": source.title,
                    "year": source.year,
                    "doi": source.doi,
                    "url": source.url,
                    "intents": list(source.s2_intents),
                    "influential": bool(source.s2_influential),
                    "snippets": list(source.s2_contexts)[:3],
                    "reason_codes": list(result.reason_codes or []),
                    "note": "仅有 S2 引用片段，未取得正文，不参与正向证据统计",
                }
            note(
                trigger="全文获取五跳失败",
                observation=f"{source.source_id} 失败原因码: {result.reason_codes}",
                action=(
                    "标记 no_fulltext；有 S2 片段则列入线索表（不计证），不推断引用用途"
                    if source.s2_contexts
                    else "标记 no_fulltext，不进入判定，也不推断引用用途"
                ),
                before="待判定",
                after="用途未知（仅有片段）" if source.s2_contexts else "用途未知",
                phase="retrieve",
            )
            return prepared

        cov["fulltext_success"] = 1
        # 记一次"这篇被用上了"：清理策略按最近使用时间判断冷热，不按文件 mtime
        library.touch(self.download_dir, source.source_id)
        cached_hit = next(
            (a for a in result.attempts if a.strategy in {"cache", "tei_cache"}), None
        )
        if cached_hit is not None:
            cov["fulltext_cache_hits"] = 1
            note(
                trigger="复用本地已下载全文",
                observation=(
                    f"{source.source_id} 命中 data/fulltext 缓存"
                    + ("（PDF + 已解析 TEI）" if cached_hit.strategy == "tei_cache" else "")
                    + "，且文首标题一致"
                ),
                action="直接复用，跳过五跳下载与 GROBID 重解析（不消耗下载预算）",
                before="重新下载并重新解析",
                after="缓存复用",
                phase="retrieve",
            )
        successful_url = next((a.url for a in result.attempts if a.status == "success"), "")
        if not successful_url.startswith(("http://", "https://")):
            # 命中本地缓存时"成功地址"是磁盘路径。所读版本只能由当初的下载地址判定，
            # 所以先把它找回来；找不回来才留空，让报告如实写"未知"。
            successful_url = (
                library.download_url(self.download_dir, source.source_id) or successful_url
            )
        if not self.offline:
            mark_read_version(source, successful_url)
        document = load_document(result.path, source.source_id)
        # 下到的可能不是这篇论文：S2 的 openAccessPdf 有时指向会议整卷或同作者另一篇。
        # 文首找不到标题就先判为错件，继续下一篇——否则会拿别人的正文去"定位引用"，
        # 既产出不了证据，又白花解析与判定预算。
        if source.title and not (
            title_in_head(source.title, document.text)
            or title_in_head(source.title, getattr(document, "title", ""))
        ):
            prepared.status = "mismatch"
            cov["pdf_mismatch"] = 1
            note(
                trigger="下载到的 PDF 与来源标题不符",
                observation=f"{source.source_id} 文首未出现标题「{source.title[:40]}」",
                action="判为错件，不进定位与判定；该来源记为无可用全文",
                before="按成功全文处理",
                after="错件（pdf_mismatch）",
                phase="retrieve",
            )
            return prepared

        points = stage_locate(
            document, target, cov,
            min_similarity=min_similarity,
            year_tolerance=year_tolerance,
            aliases=aliases,
        )
        # 方括号制与作者-年份制分开计：两者都不核对参考文献条目，
        # 但定位靠的信号不同，混在一个数字里说不清为什么"近似"。
        # 一律累加：早期写成赋值，等于只剩最后一篇文献的数，读起来像"全是精确位置"。
        cov["keyword_located"] = cov.get("keyword_located", 0) + sum(1 for point in points if point.match_method == "keyword")
        cov["author_year_located"] = cov.get("author_year_located", 0) + sum(
            1 for point in points if point.match_method == "keyword_author_year"
        )
        # 简称补召回与“纯作者—年份”两条新通路单列，便于说明改动带来的增量
        cov["alias_located"] = cov.get("alias_located", 0) + sum(
            1 for point in points if point.match_method.startswith("keyword_alias")
        )
        cov["author_year_ref_located"] = cov.get("author_year_ref_located", 0) + sum(
            1 for point in points if point.match_method.startswith("author_year_ref_title")
        )
        # 结构化解析整段漏标时用关键词通路补回来的位置：全部标了近似，
        # 单列计数，报告里与精确位置分开写。
        cov["structured_fallback_located"] = cov.get("structured_fallback_located", 0) + sum(
            1 for point in points if point.match_method.endswith("_fallback")
        )
        # 参考文献条目在送 LLM 之前就拦掉：这类片段只有作者、刊名、卷号、页码，
        # 没有"采用/比较/评价"可言，送判定只会稳定产出 unclear，白花一次调用，
        # 还会让决策日志里堆满"证据不足"（看起来像判定器失灵）。
        if points:
            kept_points: list[Any] = []
            dropped = 0
            for point in points:
                cp = getattr(point, "point", point)  # 兼容 ContextBundle / CitationPoint
                sentence = getattr(cp, "sentence", "") or ""
                section = getattr(cp, "section_title", "") or ""
                if (
                    is_bibliography_evidence(section, sentence)
                    or is_title_only_quote(sentence, target.title)
                    # 条目里带着完整标题、却没有谓语：参考文献页被拆行后的碎片
                    or (
                        looks_like_reference_entry(sentence)
                        and title_in_head(
                            target.title, sentence, head_chars=max(len(sentence), 1)
                        )
                    )
                ):
                    dropped += 1
                    continue
                kept_points.append(point)
            if dropped:
                cov["bibliography_prefiltered"] = dropped
                note(
                    trigger="参考文献条目提前拦截",
                    observation=f"{source.source_id} 有 {dropped} 处命中落在书目串上",
                    action="不送 LLM 判定，直接按附录条目处理（不进证据表、不进类别统计）",
                    before=f"{len(points)} 处待判定",
                    after=f"{len(kept_points)} 处送判定",
                    phase="judge",
                )
                points = kept_points

        # 名额分配：前置节（引言/相关工作）最多留 1 条，其余给方法/实验节。
        # 早期按文档顺序取前 N 条，等于把预算全压在“某某也做过”的并列提及上，
        # 采用与比较类的语境整批被切掉，正向数自然偏低。
        if points and len(points) > max_points_per_source:
            kept = select_points(points, max_points_per_source)
            note(
                trigger="单篇文献命中过多引用语境",
                observation=f"{source.source_id} 命中 {len(points)} 处，送判定 {len(kept)} 处",
                action="前置节留 1 条做“确实在正文被引”的凭据，其余名额给方法/实验节，避免整篇只剩背景提及",
                before=f"按文档顺序取前 {max_points_per_source} 处",
                after="前置节 ≤1 条 + 正文节补足（仍按文档顺序编号）",
                phase="judge",
            )
            points = kept

        # 身份核验：每个来源只查一次（跨代表作复用缓存）
        cache_key = source.source_id
        identity = identity_cache.get(cache_key)
        if identity is None:
            from .stages.judge import _verify_identity_cached

            # 首页文本用于机构比对：作者单位几乎总在第一页，
            # 拿它核"名单上的同名者"是否真是这篇引用文献的作者。
            first_page = " ".join(
                sent.text for sent in document.sentences if sent.page <= 1
            ) or document.text[:3000]
            # 墙钟所剩不多时不再做在线作者档案查询：
            # 姓名检索会 404 → OpenAlex 兜底 → 429 退避，能把剩余预算全吃掉，
            # 结果反而一条证据都判不出来。此时只用文献作者名单 + 本地头衔名单。
            wall_left = self._wall_left()
            online_identity = wall_left is None or wall_left > 90
            if not online_identity:
                prepared.wall_skip = True
            identity = _verify_identity_cached(
                source,
                offline=self.offline,
                identity_online=self._identity_online() and online_identity,
                openalex=self.openalex if online_identity else None,
                s2=self._s2_for_identity if online_identity else None,
                target_scholar=profile.name,
                target_names=profile.name_variants,
                target_authors=target.authors,
                target_affiliation=profile.affiliation,
                external_lookup=lambda name: self._externals_for_name(name, identity_fixture),
                registry=title_registry,
                registry_by_orcid=registry_by_orcid,
                orcid_title_lookup=orcid_title_lookup if online_identity else None,
                title_vocabulary=title_vocabulary,
                record_fn=note,
                first_page_text=first_page,
                affiliation_overrides=affiliation_overrides,
            )
            identity_cache[cache_key] = identity
            # 名单上有同名的人、但引用文献首页找不到其机构：可能是同名陌生人，
            # 也可能是本人换过单位。按作业要求宁可不算，也不写成正面证据。
            if identity.titles and identity.titles_match == "unconfirmed":
                note(
                    trigger="引用者身份同名待核",
                    observation=(
                        f"{source.source_id} 的作者 {identity.name} 与名单"
                        f"「{'、'.join(identity.titles)}」同名，但该机构未出现在文献首页"
                    ),
                    action="头衔记为待核，不计入高影响力证据，留待人工核对机构",
                    before="按姓名命中头衔",
                    after="同名待核（不计入）",
                    phase="identity",
                )
        prepared.identity = identity
        prepared.document = document
        prepared.points = points
        prepared.unverified = identity.relation == "unverified"
        return prepared

    def run(self, *, collect_only: bool = False, replay: str | Path | None = None) -> dict[str, Any]:
        setup_logging()
        profile = ScholarProfile.from_dict(self.config.get("scholar", {}))
        self._preflight(profile)
        # 进度快照写在本轮输出目录：页面轮询读它，命令行则把阶段横幅打在 stdout。
        progress = Progress(self.output_dir)
        progress.stage("prepare", f"检索 {profile.name or '目标学者'} 的作者档案与候选论文", note="七源交叉 + ORCID 锚定")
        coverage = {
            "candidate_total": 0,
            "after_dedup": 0,
            "fulltext_attempted": 0,
            "fulltext_success": 0,
            "located": 0,
            "judged": 0,
            "positive": 0,
            "data_reuse": 0,
            "background_negative": 0,
            "unclear": 0,
            "no_fulltext": 0,
            "cited_but_no_context": 0,
            "conflict_units": 0,
            "unique_sources": 0,
            "heuristic_judged": 0,
            "heuristic_positive": 0,
            "unverified_identity": 0,
            "approx_location": 0,
            "quote_failed": 0,
            "pdf_corrupt": 0,
            "keyword_located": 0,
            "author_year_located": 0,
            # 结构化解析漏标、用关键词通路补回来的近似位置
            "structured_fallback_located": 0,
            "alias_located": 0,
            "author_year_ref_located": 0,
            # 全文没拿到、但 S2 给了引用片段的来源数：只作线索表，不当作已读正文
            "snippet_only": 0,
            "s2_influential_sources": 0,
            "s2_intent_compared": 0,
            "s2_intent_agree": 0,
            "s2_intent_coverage": 0.0,
            "s2_sources_with_intents": 0,
            "s2_sources_total": 0,
            "s2_api_key_configured": 0,
            # 送判定前就识别为书目串、直接拦掉的语境数（不花 LLM 调用）
            "bibliography_prefiltered": 0,
            "pdf_mismatch": 0,
            # 复用上次运行已下载并核过标题的 PDF（不发网络请求、不耗下载预算）
            "fulltext_cache_hits": 0,
            # 高声望引用者预筛（下载前按头衔名册/author id 计量/priority_citers 排序）
            "prestige_candidates": 0,
            "priority_candidates": 0,
            "titled_candidates": 0,
            "high_h_candidates": 0,
            "prestiged_candidates": 0,
            "prestige_lookups": 0,
            "prestige_lookup_failures": 0,
            "prestige_lookup_budget_stopped": 0,
            "prestige_lookup_limit_reached": 0,
            # 判定质量与缓存 provenance（聚合阶段回填）
            "quote_incomplete": 0,
            "low_confidence": 0,
            "judge_cached": 0,
            "judge_live": 0,
            "background_praise": 0,
            # 过滤项拆开计数：背景/对比/负向不能合成一个数字对外说
            "background_units": 0,
            "comparison_units": 0,
            "negative_units": 0,
            # 身份核验覆盖率：取得可核验计量的来源数 / 有硬锚点的来源数
            "identity_with_metrics": 0,
            "identity_hard_anchor": 0,
        }

        fixture_map: dict[str, str] = {}
        client = None
        if self.offline and not replay:
            raise RuntimeError(
                "离线模式只接受 --replay 重放已跑过的元数据快照；"
                "本系统不读取任何预置语料，论文与引文必须由程序运行时下载"
            )
        cache = (Path(replay) if replay else self.output_dir) / "cache"
        # 共享快照库：跨轮复用同一份"真实响应"。之前快照只留在本轮输出目录，
        # cache-only 轮必然空库，旧代码于是偷偷联网补请求（"不联网"名不副实）。
        shared_cache = resolve(self.config.get("snapshots_dir", "data/snapshots"))
        client = SnapshotClient(
            self.http, self.budget, cache, replay=bool(replay), shared=shared_cache
        )
        # 身份核验补查：cache-only 轮默认不联网，只有显式开启时才放行"作者档案"这几个域名。
        # 补到的响应照常写进共享快照库，下一轮 cache-only 直接复用，不会反复消耗接口。
        if self.identity_live and self.cache_mode == "cache-only" and not replay:
            client.allow_live_hosts = {
                "api.openalex.org",
                "api.semanticscholar.org",
                "pub.orcid.org",
            }
            # 作者档案走的是 HttpClient（不是快照层），白名单也要给到它；
            # 补查次数设硬上限，到顶即退回严格 cache-only。
            if self.http is not None:
                self.http.allow_live_hosts = set(client.allow_live_hosts)
                self.http.identity_live_max = int(
                    self.config.get("identity.live_lookup_max", 400)
                )
        # 留住实例：cache_usage 要报"检索请求真的发了多少、复用了多少旧快照"
        self._snapshot_client = client
        decisions, representatives, audit = prepare(
            client, profile, self.config, self._record, clarivate=self.clarivate
        )
        progress.tick(
            f"候选论文 {len(representatives)} 篇，进入代表作打分",
            counters={"代表作候选": len(representatives)},
            done=len(representatives),
            total=len(representatives) or 1,
        )
        progress.stage("select", "按打分曲线与稳定率定入选口径", note="分数门槛 / 断点定档 / 前 N 名")
        pending = sum(d.state == "pending" for d in decisions)
        if pending:
            self._record(
                trigger="同名候选无法自动判定",
                observation=f"{pending} 篇候选处于待定",
                action="入选三态表附录，不进入代表作打分",
                before="候选集", after="待定/人工复核", phase="disambiguate",
            )
        selected = [r for r in representatives if r.selected]
        # 入选口径写进 coverage：报告"代表作筛选"一节要一句话说清"为什么正好这几篇"，
        # 数据从审计结果来，不在模板里写死。
        rule = audit.get("cutoff")
        coverage["selection_cutoff"] = rule.get("cutoff") if isinstance(rule, dict) else rule
        coverage["selection_label"] = audit.get("cutoff_label")
        coverage["selection_band_diag"] = audit.get("band_diag") or {}
        coverage["selection_stability_threshold"] = audit.get("stability_threshold")
        coverage["representative_count"] = len(selected)
        pairs, budget_interrupted = stage_collect(
            selected, profile, coverage, offline=False, client=client,
            config=self.config, record_fn=self._record, clarivate=self.clarivate,
            progress=progress,
        )
        if client is not None:
            summary = write_collection(self.output_dir, profile, self.config, client, decisions,
                                       representatives, audit, pairs, coverage, self._record)
            budget_interrupted = bool(client.stopped)
            if collect_only:
                return summary
        if not selected:
            # 换学者时可能出现"机构与姓名都没对上任何候选"（例如超常见姓名 + 机构英文名缺失）。
            # 这时不中断，产出空证据报告并明确写清未确证原因，交由用户补充 ORCID/主页后重跑。
            self._record(
                trigger="代表性论文为空",
                observation="候选池里没有通过消歧的代表作（姓名/机构线索不足或同名者过多）",
                action="跳过引用检索与判定，直接产出空证据结果，并在结论与校验里标注“未确证”",
                before="代表作 Top-k",
                after="空集（置信度低）",
                phase="select",
            )
        fixture_map = {}

        # Stage 2+3 定位 + 判定：按 (target, sources) 成对迭代
        evidence: list[EvidenceItem] = []
        identity_cache: dict[str, Any] = {}  # source_id → IdentityResult
        identity_fixture: dict[str, dict[str, Any]] = {}
        # 头衔名单不随仓库分发：正式运行由配置给 URL，程序运行时下载并合并。
        # 没配就只用动态声望（h-index）与人工同名判定，绝不按姓名直接认头衔。
        title_registry: dict[str, list[dict[str, str]]] = {}
        registry_spec = str(self.config.get("identity.titles_registry") or "").strip()
        registry_urls = list(self.config.get("identity.titles_registry_urls") or [])
        if registry_spec.startswith(("http://", "https://")):
            registry_urls.insert(0, registry_spec)
        elif registry_spec:
            registry_path = Path(registry_spec)
            if not registry_path.is_absolute():
                registry_path = PROJECT_ROOT / registry_path
            title_registry = load_title_registry(registry_path)
        registry_report: list[dict[str, Any]] = []
        if registry_urls:
            # 名册解析器写在配置里（acl_fellow_html / wikidata_awards / json），
            # 抓取结果逐份记进决策日志：报告要能回答“查了哪几份名单、各多少条”。
            records, registry_report = fetch_registry_sources(registry_urls, self.http)
            fetched = title_registry_from_payload(records)
            title_registry = merge_title_registries(title_registry, fetched)
            ok = [r for r in registry_report if r.get("status") == "ok"]
            failed = [r for r in registry_report if r.get("status") != "ok"]
            self._record(
                trigger="头衔名单运行时获取",
                observation="；".join(
                    f"{r['url'].split('/')[2] if '//' in r['url'] else r['url']} → {r['count']} 条"
                    + (f"（{r['detail']}）" if r.get("detail") and r.get("status") != "ok" else "")
                    for r in registry_report
                )[:400],
                action=(
                    "合并进本轮头衔名单，按“姓名命中 + 机构可核对”分两档计入；"
                    "名单只有姓名时只标 name_only，不当作已核验"
                ),
                before="无名单（头衔一律留空）",
                after=f"名单覆盖 {len(title_registry)} 个姓名（成功 {len(ok)} 份、失败 {len(failed)} 份）",
                phase="identity",
            )
            self.registry_report = registry_report
            with self._coverage_lock:
                coverage["titles_registry_lists"] = len(ok)
                coverage["titles_registry_people"] = len(title_registry)
        # 名册按 ORCID 再索引一份：ACL Wiki 只有姓名，Wikidata 那份才带 P496。
        # 引用文献作者的 ORCID 来自书目署名，两者全等就不必再靠机构猜身份。
        registry_by_orcid = registry_orcid_index(title_registry)
        # 本轮名册覆盖的奖项标签集合：ORCID 反查得到的其它领域奖项一律不算，
        # 避免同名不同人（如另一位做生物的 Jian Yang）的荣誉被挂到引用者身上。
        title_vocabulary = {
            str(record.get("title") or "").strip()
            for entries in title_registry.values()
            for record in entries
            if str(record.get("title") or "").strip()
        }
        orcid_title_cache: dict[str, tuple[str, list[dict[str, Any]]]] = {}
        orcid_lookups = {"used": 0}

        def orcid_title_lookup(orcid: str) -> tuple[str, list[dict[str, Any]]]:
            """姓名命中名册但名册无机构时，按作者 ORCID 去 Wikidata 反查奖项。

            只为“已经命中名册”的作者调用，单轮上限 40 次，命中结果进内存缓存；
            失败或超限一律返回空，判定退回 name_only，不当成已核验。
            """
            key = orcid.strip().lower()
            if not key:
                return "", []
            if key in orcid_title_cache:
                return orcid_title_cache[key]
            cap = int(self.config.get("identity.orcid_lookup_max", 40) or 40)
            if orcid_lookups["used"] >= cap:
                orcid_title_cache[key] = ("", [])
                return "", []
            orcid_lookups["used"] += 1
            qid, awards = fetch_orcid_awards(self.http, key)
            if awards:
                self._record(
                    trigger="头衔按 ORCID 反查核实",
                    observation=f"ORCID {key} → {qid or '未定位'}，命中 {len(awards)} 条奖项："
                    + "、".join(f"{a['title']}{a.get('year') or ''}" for a in awards[:3]),
                    action="按 ORCID 确认“名册上这位”就是引用文献的作者，头衔计入已核验",
                    before="name_only（名册无机构）",
                    after="orcid_confirmed",
                    phase="identity",
                )
            orcid_title_cache[key] = (qid, awards)
            return qid, awards
        if not title_registry:
            self._record(
                trigger="未配置正式头衔名单",
                observation="identity.titles_registry 为空且未提供 URL",
                action="只用动态声望（h-index/被引）与人工同名判定，不凭姓名认定头衔",
                before="按名单认头衔",
                after="头衔留空（unconfirmed 才写）",
                phase="identity",
            )
        # 人工核过的同名判定（same_person / different_person）：优先于自动机构比对，
        # 名单里写的是当选时单位，学者换过单位就会误判成"同名不同人"。
        overrides_path = self.config.get("identity.affiliation_overrides")
        if overrides_path and not Path(overrides_path).is_absolute():
            overrides_path = PROJECT_ROOT / overrides_path
        affiliation_overrides = load_affiliation_overrides(overrides_path)
        if affiliation_overrides:
            self._record(
                trigger="引用者同名判定",
                observation=f"人工核验表载入 {len(affiliation_overrides)} 条判定",
                action="same_person 直接采信头衔，different_person 一律不采信头衔",
                before="仅按文献首页机构自动比对",
                after="人工结论优先",
                phase="identity",
            )
        # 高声望引用者预筛：头衔名册已加载，先给每条候选打声望分再重排，
        # 保证 160 篇左右的下载预算不会全被普通背景引用占满。
        if pairs:
            from ..ingestion.incoming import promote_prestige_sources, sort_sources
            from ..ingestion.prestige import attach_prestige

            prestige_stats = attach_prestige(
                pairs,
                profile=profile,
                registry=title_registry,
                openalex=self.openalex,
                s2=self.s2,
                offline=self.offline,
                config=self.config,
                record_fn=self._record,
            )
            with self._coverage_lock:
                coverage.update(prestige_stats)
            quota = int(self.config.get("retrieval.high_prestige_quota", 8) or 0)
            for _target, target_sources in pairs:
                sort_sources(target_sources)
                promote_prestige_sources(target_sources, quota)

        # 每篇代表作的读全文额度：默认 0 = 不限（由 budget.max_downloads 与收口规则决定）。
        # 额度算的是"真的拿到正文的篇数"，不是"知道标题的候选数"：排在前面的候选里有相当
        # 一部分拿不到正文（付费墙、只有摘要片段、下到的 PDF 与标题不符），若按候选截断，
        # 设 20 篇实际只读到 3 篇正文，额度就形同虚设。这里不预砍候选，改成边读边记账：
        # 某篇代表作拿到 cap 篇正文后，它后面的候选直接跳过、不再发下载请求，额度让给
        # 其他代表作。计数与缓存口径无关——正文来自联网还是本地全文库都算一篇。
        per_target_cap = int(self.config.get("retrieval.max_per_target", 0) or 0)
        read_cap = _PerTargetReadCap(per_target_cap)
        min_similarity = float(self.config.get("anchor.min_title_similarity", 0.85))
        year_tolerance = int(self.config.get("anchor.year_tolerance", 1))
        max_points_per_source = int(self.config.get("judgment.max_points_per_source", 2))
        max_streak = int(
            self.config.get("judgment.max_consecutive_no_evidence")
            or self.config.get("judgment.max_consecutive_no_new", 10)
        )
        if max_streak <= 0:
            # 0 = 不因"连续无新增"收口：要严格读完全部候选时用这一档（默认 10 篇）。
            # 直接设成一个不可能达到的数，避免 `_no_new_streak() >= 0` 一上来就收口。
            max_streak = 10**9
        stopped_on_material_gap = False
        # 已尝试过的 (代表作, 来源)，用于判断"剩余候选里还有没有值得读的"
        attempted: set[tuple[str, str]] = set()
        promising_extensions = int(self.config.get("judgment.max_promising_extensions", 2))
        extensions_used = 0
        unverified_sources: list[str] = []
        snippet_leads: list[dict[str, Any]] = []
        wall_skip_noted = False
        reset_online_cache()
        parsecache.reset_stats()

        # 跨代表作轮转配额：每篇代表作先各读一条最高价值来源，再进入第二轮。
        # 否则预算会被被引最多的那篇吃光，其余代表作在报告里连一条证据都没有。
        work_pairs = _round_robin_pairs(pairs)
        # 每篇代表作先反推“社区简称”：标题里没有简称时（如某篇只以系统名被引用），
        # 例：引用者只写三字母简称 + [6]，或 (第一作者 et al., 年份)），
        # 只按标题定位会整篇漏检。简称只作补充键，且要求参考文献区含目标标题才采信。
        target_aliases: dict[str, tuple[str, ...]] = {}
        for target, sources in pairs:
            contexts = [
                str(ctx)
                for source in sources
                for ctx in (source.s2_contexts or [])
            ]
            aliases = derive_citation_aliases(
                contexts, target.authors[0] if target.authors else ""
            )
            if aliases:
                target_aliases[target.dedup_key] = tuple(aliases)
                self._record(
                    trigger="引用简称自动反推",
                    observation=f"{target.title[:36]}… 片段中出现：{'、'.join(aliases)}",
                    action="作为定位补充键（仅在参考文献区列出目标标题时采信），用于标题无简称的论文",
                    before="只按标题词定位",
                    after=f"标题词 + {len(aliases)} 个社区简称",
                    phase="locate",
                )
        if len(pairs) > 1:
            self._record(
                trigger="多篇代表作争用同一份取全文预算",
                observation="、".join(
                    f"{t.title[:32]}… {len(srcs)} 篇候选" for t, srcs in pairs
                ),
                action="按代表作轮转分配：每篇先读一条最高价值来源，再回到第一轮之后的候选",
                before="按代表作顺序逐篇读到底",
                after="跨代表作轮转，保证每篇都有证据或明确的失败原因",
                phase="retrieve",
            )
        # 两级流水线：抓取/解析（等网络 + CPU）与判定（等模型回包）是两种互不相干的等待。
        # 串行跑时后者把前者的时间整段浪费掉——实测一轮 42:41 里有约 39 分钟只是在等 LLM 回包。
        # 现在拆成两个池：
        #   · 取全文池：下载、GROBID 解析、定位、身份核验。并发只是把"等待"重叠起来，
        #     请求速率仍由 HttpClient 按域名串行放行（_throttle 锁），不会把站点打出 429；
        #   · 判定池：只送已定位的语境，并发上限可配。
        # 回收严格按来源顺序：证据编号与决策日志顺序和串行跑法一致，产物内容不随调度变化。
        judge_workers = max(1, int(self.config.get("judgment.max_workers", 6)))
        judge_window = max(1, int(self.config.get("judgment.parallel_window", 6)))
        retrieval_workers = max(1, int(self.config.get("retrieval.max_workers", 3)))
        if judge_workers == 1:
            judge_window = 1
        tasks: list[tuple[Any, Any]] = [
            (task_target, task_source)
            for task_target, task_sources in work_pairs
            for task_source in task_sources
        ]
        progress.stage(
            "read",
            f"逐篇读 {len(tasks)} 篇施引文献：取全文 → 定位引用语境 → 判读性质",
            total=len(tasks),
            note="并发只重叠等待，请求速率仍按站点限速",
        )
        retrieval_pool = ThreadPoolExecutor(max_workers=retrieval_workers, thread_name_prefix="fulltext")
        judge_pool = ThreadPoolExecutor(max_workers=judge_workers, thread_name_prefix="judge")
        lookahead = max(retrieval_workers * 2, 2)
        prepared_futures: dict[int, Any] = {}
        pending: deque[dict[str, Any]] = deque()
        source_deltas: list[int] = []

        def _submit_retrieval(index: int) -> None:
            if index >= len(tasks):
                return
            task_target, task_source = tasks[index]
            if not read_cap.allows(task_target.dedup_key):
                # 这篇代表作正文额度已满：不再为它发下载请求，名额让给别的代表作
                read_cap.note_skipped(task_target.dedup_key)
                return
            prepared_futures[index] = retrieval_pool.submit(
                self._prepare_source,
                task_target,
                task_source,
                fixture_path=fixture_map.get(task_source.source_id),
                aliases=target_aliases.get(task_target.dedup_key, ()),
                min_similarity=min_similarity,
                year_tolerance=year_tolerance,
                max_points_per_source=max_points_per_source,
                identity_cache=identity_cache,
                profile=profile,
                identity_fixture=identity_fixture,
                title_registry=title_registry,
                affiliation_overrides=affiliation_overrides,
                registry_by_orcid=registry_by_orcid,
                orcid_title_lookup=orcid_title_lookup,
                title_vocabulary=title_vocabulary,
            )

        def _recorder(sink: list[dict[str, Any]]) -> Any:
            """并发判定时的"延迟记账"：先把决策攒起来，回到主线程再按顺序写。"""

            def _keep(**kwargs: Any) -> None:
                sink.append(kwargs)

            return _keep

        def _drain_one() -> int:
            """按来源顺序回收一个来源的判定结果；证据编号在回收时统一分配。"""
            entry = pending.popleft()
            added = 0
            for future, records in entry["items"]:
                item = future.result()  # 预算耗尽会在此抛出，由调用方收口
                for record in records:
                    self._record(**record)
                item.note = f"target={entry['target'].title}; " + item.note
                item.evidence_id = f"E{len(evidence) + 1:03d}"
                evidence.append(item)
                added += 1
            source_deltas.append(added)
            return added

        def _drain_all() -> None:
            while pending:
                _drain_one()

        def _no_new_streak() -> int:
            """已回收来源里，末尾连续"没有新增证据单元"的篇数。"""
            streak = 0
            for delta in reversed(source_deltas):
                if delta:
                    break
                streak += 1
            return streak

        budget_record = dict(
            trigger="LLM/预算耗尽",
            action="停止判定并收口，仅用已判定证据出报告",
            before="继续判定",
            after="收口",
            phase="stop",
        )

        try:
            for index in range(min(lookahead, len(tasks))):
                _submit_retrieval(index)
            for index, (target, source) in enumerate(tasks):
                if self._budget_stopped(budget_interrupted) or stopped_on_material_gap:
                    break
                future = prepared_futures.pop(index, None)
                if future is None:
                    # 这篇代表作已满"取到正文"的额度，候选按额度跳过：
                    # 不算尝试、不进施引覆盖，也不占下载预算
                    continue
                attempted.add((target.dedup_key, source.source_id))
                try:
                    prepared = future.result()
                except BudgetExceeded as exc:
                    budget_interrupted = True
                    self._record(
                        trigger="全文下载/解析预算耗尽",
                        observation=str(exc),
                        action="停止获取并收口，仅用已获取材料出报告",
                        before="继续获取",
                        after="收口",
                        phase="retrieve",
                    )
                    break
                finally:
                    # 队尾补一个新任务，保持"取全文"比"判定"提前 lookahead 篇
                    _submit_retrieval(index + lookahead)

                if read_cap.full(target.dedup_key):
                    # 取全文比判定提前几篇预取，额度刚好用满时手里可能还捏着这篇的多余正文。
                    # 这一篇不进证据、不计覆盖、不占额度，保证"设 6 篇就是 6 篇"。
                    read_cap.note_skipped(target.dedup_key)
                    progress.advance(1, message=f"额度已满，这一篇不再计入：{source.title[:36]}")
                    continue
                for record in prepared.records:
                    self._record(**record)
                with self._coverage_lock:
                    for name, value in prepared.coverage.items():
                        coverage[name] = coverage.get(name, 0) + value
                # 额度按"真拿到正文"计：document 非空才算这一篇读到了，
                # 只有标题/摘要片段、PDF 与标题不符的都不占额度，也就不会把额度虚耗掉
                if prepared.document is not None:
                    key = target.dedup_key
                    if read_cap.note_fulltext(key):
                        self._record(
                            trigger=f"代表作取到 {per_target_cap} 篇正文，达到设定上限",
                            observation=(
                                f"{target.title[:36]}… 已拿到 {read_cap.reads[key]} 篇正文"
                                f"（按正文计，不按候选标题计）"
                            ),
                            action="这一篇后面的候选不再下载，额度让给其他代表作",
                            before="继续读这一篇的全部候选",
                            after=f"每篇最多 {per_target_cap} 篇正文",
                            phase="retrieve",
                        )
                if prepared.snippet_lead is not None:
                    snippet_leads.append(prepared.snippet_lead)
                if prepared.unverified:
                    unverified_sources.append(source.source_id)
                if prepared.wall_skip and not wall_skip_noted:
                    wall_skip_noted = True
                    self._record(
                        trigger="剩余墙钟不足以保证身份查询",
                        observation=f"剩余约 {int(self._wall_left() or 0)} 秒",
                        action="停用在线作者档案查询，改用文献作者名单与本地头衔名单核验",
                        before="逐名在线核验",
                        after="降级为名单核验（unverified 照实标注）",
                        phase="identity",
                    )

                progress.advance(
                    1,
                    message=f"刚读完：{source.title[:44] or source.source_id}",
                    counters={
                        "已定位语境": coverage.get("located", 0),
                        "已判读": coverage.get("judged", 0),
                        "无全文": coverage.get("no_fulltext", 0),
                    },
                )

                if prepared.status != "ready" or not prepared.points:
                    source_deltas.append(0)
                else:
                    items: list[tuple[Any, list[dict[str, Any]]]] = []
                    # 批量判定（设置页可调，默认 1 = 逐条）：先把这一篇的多条候选合并成
                    # 若干次请求，答案存进 prefetch 表；随后逐条 submit 时命中就直接用。
                    # 合并失败只会退回逐条，不改变任何一条的校验路径。
                    batch_level = self.config.get("judgment.default_window", 1)
                    try:
                        prefetch_source_points(
                            source, target, prepared.points, prepared.document, self.llm, self.config
                        )
                    except Exception:  # noqa: BLE001 - 批量是加速项，失败就回退逐条
                        pass
                    for point_index, point in enumerate(prepared.points):
                        records: list[dict[str, Any]] = []
                        future = judge_pool.submit(
                            stage_judge_point,
                            source, target, point, prepared.document, prepared.document.text,
                            evidence_index=point_index + 1,
                            llm=self.llm,
                            policy=self.policy,
                            config=self.config,
                            offline=self.offline,
                            identity_online=self._identity_online(),
                            openalex=self.openalex,
                            s2=self._s2_for_identity,
                            target_scholar=profile.name,
                            target_names=profile.name_variants,
                            target_authors=target.authors,
                            target_affiliation=profile.affiliation,
                            external_lookup=lambda name: self._externals_for_name(name, identity_fixture),
                            registry=title_registry,
                            registry_by_orcid=registry_by_orcid,
                            orcid_title_lookup=orcid_title_lookup,
                            identity_result=prepared.identity,
                            record_fn=_recorder(records),
                            affiliation_overrides=affiliation_overrides,
                            prefetch_key=prefetch_point_key(
                                source.source_id, point, batch_level
                            ),
                        )
                        items.append((future, records))
                    pending.append({"target": target, "source": source, "items": items})

                try:
                    # 判定积压超过窗口就先收队首：内存里同时挂着的证据不会被无上限放大
                    while len(pending) > judge_window:
                        _drain_one()
                except BudgetExceeded as exc:
                    budget_interrupted = True
                    self._record(observation=str(exc), **budget_record)
                    break

                if _no_new_streak() >= max_streak:
                    # 收口前先把在飞的判定收完，再按完整计数重算——否则会把"还没回收"误当"没有证据"
                    try:
                        _drain_all()
                    except BudgetExceeded as exc:
                        budget_interrupted = True
                        self._record(observation=str(exc), **budget_record)
                        break
                    streak = _no_new_streak()
                    if streak >= max_streak:
                        # 收口前先看剩余候选：S2 标为具影响力或片段意图是方法/结果的那些，
                        # 很可能藏着实质引用。还剩就按中间证据继续读，别在背景引用上提前停手。
                        remaining = [
                            (t, s)
                            for t, srcs in pairs
                            for s in srcs
                            if (t.dedup_key, s.source_id) not in attempted
                            and (
                                s.s2_influential
                                or any(i.lower() in {"methodology", "result"} for i in s.s2_intents)
                            )
                        ]
                        if remaining and extensions_used < promising_extensions:
                            extensions_used += 1
                            sample = "、".join(s.title[:40] for _, s in remaining[:3])
                            self._record(
                                trigger=f"连续 {streak} 篇无新增证据单元",
                                observation=f"仍有 {len(remaining)} 篇高价值候选未读（S2 具影响力或方法/结果型），样例：{sample}",
                                action="按中间证据继续核查高价值候选，暂不收口",
                                before="准备停止",
                                after=f"继续（第 {extensions_used}/{promising_extensions} 次延展）",
                                phase="stop",
                            )
                            source_deltas.append(1)  # 延展后重新计数，避免下一轮立刻再触发
                        else:
                            stopped_on_material_gap = True
                            self._record(
                                trigger=f"连续 {streak} 篇无新增证据单元",
                                observation=(
                                    "剩余候选已无 S2 具影响力/方法结果型线索"
                                    if not remaining
                                    else f"延展次数已用尽（{extensions_used} 次），仍有 {len(remaining)} 篇未读"
                                ),
                                action="材料不足就停手：停止继续核查，仅用已获取材料出报告",
                                before="继续",
                                after="收口",
                                phase="stop",
                            )
                            break
            for index in list(prepared_futures):
                if index >= len(tasks):
                    prepared_futures.pop(index)
        finally:
            # 未启动的取全文任务直接取消，不再白等
            retrieval_pool.shutdown(wait=False, cancel_futures=True)
            prepared_futures.clear()

        # 收尾：把还在飞的判定按来源顺序收干净（预算已耗尽就放弃，不再扣额度）
        if not budget_interrupted:
            try:
                _drain_all()
            except BudgetExceeded as exc:
                budget_interrupted = True
                self._record(observation=str(exc), **budget_record)
        judge_pool.shutdown(wait=False, cancel_futures=True)

        # 全局独立来源数（跨代表作去重），与按代表作累计的 after_dedup 区分
        coverage["unique_sources"] = len({s.source_id for _, srcs in pairs for s in srcs})
        if per_target_cap > 0:
            # 额度账：每篇代表作真读到几篇正文、因满额跳过了多少候选，都能回查
            coverage.update(read_cap.summary())

        if unverified_sources:
            preview = "、".join(unverified_sources[:6])
            more = f" 等 {len(unverified_sources)} 个来源" if len(unverified_sources) > 6 else ""
            self._record(
                trigger="身份核验降级（汇总）",
                observation=f"{preview}{more}未取得可回查的外部作者档案",
                action="统一记为 unverified、头衔留空，不放大为个人评价；逐条记录见证据表",
                before="待核验",
                after="未核验",
                phase="identity",
            )

        # Stage 4 聚合
        progress.stage("aggregate", "回填覆盖统计、意图一致率与头衔口径", note="不追加网络请求")
        stage_aggregate(evidence, coverage, record_fn=self._record)

        # 收口检查
        stage_final_stop_check(
            coverage, budget_interrupted,
            config=self.config,
            policy=self.policy,
            budget=self.budget,
            record_fn=self._record,
        )

        # Stage 5 落盘 + 校验
        all_sources = [s for _, srcs in pairs for s in srcs]
        coverage["s2_influential_sources"] = sum(1 for s in all_sources if s.s2_influential)
        # 第三方标签交叉核验 + 高价值引用者统计：都是加分项③要的“可量化评测”，
        # 数据全部来自运行期已抓到的内容，不再额外发请求。
        agreement = intent_agreement(evidence)
        coverage["s2_intent_compared"] = agreement["compared"]
        coverage["s2_intent_agree"] = agreement["agree"]
        # 数据源健康度：S2 意图覆盖率、S2 key 是否配置，失败时能看出“缺意图”而非零命中
        coverage["s2_intent_coverage"] = round(
            agreement["compared"] / max(1, len(evidence)), 4
        )
        coverage["s2_sources_with_intents"] = sum(1 for s in all_sources if s.s2_intents)
        coverage["s2_sources_total"] = len(all_sources)
        coverage["s2_api_key_configured"] = int(bool(getattr(self.s2, "api_key", "")))
        (self.output_dir / "intent_agreement.json").write_text(
            json.dumps(agreement, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        highly_cited_cutoff = int(self.config.get("identity.highly_cited_h_index", 40))
        coverage.update(identity_eminence(evidence, h_index_cutoff=highly_cited_cutoff))
        coverage["highly_cited_cutoff"] = highly_cited_cutoff
        if snippet_leads:
            (self.output_dir / "snippet_leads.json").write_text(
                json.dumps(snippet_leads, ensure_ascii=False, indent=2), encoding="utf-8"
            )

        # 论文之外的影响力（加分项 1）：GitHub 仓库与产业界引用，运行时抓取；
        # 取不到的维度（如 HF 被 DNS 拦）如实记 unavailable，不用引用数替代。
        if self.http is not None and self.config.get("ecosystem.enabled", True):
            try:
                self.ecosystem = collect_ecosystem(
                    self.http, representatives, all_sources, self.config, self._record
                )
                (self.output_dir / "ecosystem.json").write_text(
                    json.dumps(self.ecosystem, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except Exception as exc:  # noqa: BLE001 - 单维度失败不拖垮整轮
                self.ecosystem = {"error": f"{type(exc).__name__}: {exc}"}
                self._record(
                    trigger="生态影响力采集失败",
                    observation=str(exc)[:160],
                    action="该维度记失败，报告与看板不展示估算值",
                    before="计划采集 GitHub/HF",
                    after="仅保留引文维度",
                    phase="ecosystem",
                )

        cache_meta = self._cache_meta(coverage)
        # 先落 cache_usage.json：报告的「运行时局限」要读这份文件把"本次联网几次、
        # 缓存命中几次"写进正文。旧顺序是先出报告、最后才写这个文件，
        # 于是报告里的缓存口径数字永远是空的——等于没交代。
        self._write_cache_usage(cache_meta)

        progress.stage("publish", "写报告、看板与证据表并做一致性自检")
        issues = write_and_validate(
            profile, representatives, evidence, all_sources, coverage, decisions,
            config=self.config,
            output_dir=self.output_dir,
            decision_log=self.decision_log,
            record_fn=self._record,
            project_root=PROJECT_ROOT,
        )

        from ..judgment.dedup import support_units, unique_source_ids

        unique_units = support_units(evidence)
        meta = {
            "profile": profile.to_dict(),
            "selected_representatives": [r.paper.paper_id for r in selected],
            "evidence_count": len(evidence),
            "independent_support_units": unique_units,
            "unique_sources": unique_source_ids(evidence),
            "coverage": coverage,
            "budget": self.budget.snapshot(),
            "titles_registry": self.registry_report,
            "validation_ok": not issues,
            "validation_issues": issues,
            "offline": self.offline,
            "ecosystem": self.ecosystem,
            "prompt_version": PROMPT_VERSION,
            # 缓存溯源：区分"本次真的访问了网络/模型"和"读了上次的缓存"，
            # 复跑时报告里的数字不是凭空来的，也不是每次都重新下载。
            "cache": cache_meta,
        }
        (self.output_dir / "run_meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        progress.finish(
            f"完成：{len(evidence)} 条证据、{unique_units} 个支持单元"
            + ("" if not issues else f"（{len(issues)} 条自检提示，见 report）")
        )
        return meta

    def _snapshot_freshness(self, snap: Any) -> str:
        """采集层真实性：fresh 全部新抓 / mixed 新旧混用 / reused 全部复用。"""
        live = int(getattr(snap, "live_fetches", 0) or 0)
        reused = int(getattr(snap, "reused", 0) or 0)
        if live and not reused:
            return "fresh"
        if live and reused:
            return "mixed"
        if reused:
            return "reused"
        return "unknown"

    def _cache_meta(self, coverage: dict[str, Any]) -> dict[str, Any]:
        """这次运行"抓了多少、从缓存拿多少"的一份快照。报告与 run_meta 共用。"""
        snap = getattr(self, "_snapshot_client", None)
        return {
            "mode": self.cache_mode,
            "mode_label": MODE_LABEL.get(self.cache_mode, self.cache_mode),
            # 两段独立口径：报告里要能说清"个人信息"和"论文全文"各是什么模式
            "cache_mode_profile": self.profile_cache_mode,
            "cache_mode_fulltext": self.fulltext_cache_mode,
            "llm_mode": self.llm_mode,
            "llm_mode_label": LLM_MODE_LABEL.get(self.llm_mode, self.llm_mode),
            # 每篇代表作读全文的上限：产物里要能回查"这一轮是读了全部候选还是只读前 N 篇"
            "read_max_per_target": int(self.config.get("retrieval.max_per_target", 0) or 0),
            "llm_live_calls": getattr(self.llm, "live_calls", 0),
            "llm_cache_hits": getattr(self.llm, "cache_hits", 0),
            # 判定请求的限速实况：被端点 429 压过几次、收尾时的并发与起跑间隔
            "llm_throttled": getattr(self.llm, "throttled", 0),
            "llm_inflight_cap": getattr(self.llm, "pacing_state", lambda: {})().get("inflight_cap"),
            "llm_min_interval": getattr(self.llm, "pacing_state", lambda: {})().get("min_interval"),
            "llm_model": str(getattr(self.llm, "model", "") or ""),
            # 判定调度：批量条数、预筛选开关，以及批量实际省下的调用（写进 run_meta，
            # 两轮对照时能分清"变快是因为批量"还是"因为材料变少"）
            "llm_batch_size": int(self.config.get("judgment.batch_size", 1) or 1),
            "llm_prefilter": bool(self.config.get("judgment.prefilter", False)),
            **{f"llm_batch_{k}": v for k, v in prefetch_stats().items()},
            "prompt_version": PROMPT_VERSION,
            "http_live_requests": getattr(getattr(self, "http", None), "live_requests", 0),
            "http_cache_hits": getattr(getattr(self, "http", None), "cache_hits", 0),
            "http_stale_fallbacks": getattr(getattr(self, "http", None), "stale_hits", 0),
            "http_cache_misses": getattr(getattr(self, "http", None), "cache_misses", 0),
            # 按域名限速的实际档位与降速次数：核对"这一轮到底按谁的限额在走"
            "http_host_intervals": getattr(
                getattr(self, "http", None), "interval_report", lambda: {}
            )(),
            # 采集层的原始响应快照：真正发出去的检索请求 vs 复用旧快照 vs 按口径不补请求
            "snapshot_live_fetches": getattr(snap, "live_fetches", 0),
            "snapshot_reused": getattr(snap, "reused", 0),
            "snapshot_misses": getattr(snap, "misses", 0),
            # 身份核验补查单独记一笔：这轮到底为"作者档案"发了多少请求
            "identity_live_calls": int(
                getattr(getattr(self, "http", None), "identity_live_requests", 0)
            )
            + int(getattr(snap, "identity_live_calls", 0)),
            # 按人缓存：同一个人（OpenAlex 作者 id / ORCID 优先，姓名兜底）
            # 一轮只查一次，hits/misses 直接说明省下了多少重复请求。
            **person_cache_stats(),
            "identity_live_enabled": bool(getattr(snap, "allow_live_hosts", None)),
            # 一句话回答"这次到底有没有重新抓"：fresh 全部新抓 / mixed 新旧混用 /
            # reused 全部复用。network 默认会复用旧快照，光看 mode 容易误读成"全抓"。
            "snapshot_freshness": self._snapshot_freshness(snap),
            "llm_cache_entries": getattr(
                getattr(self, "llm_cache", None), "stats", lambda: {}
            )().get("files", 0),
            "fulltext_cache_hits": coverage.get("fulltext_cache_hits", 0),
            # 解析缓存：同一份原文复跑不再重抽文本，这组数字用来说明"省掉的不是抓取"
            "parse_cache": parsecache.stats(),
            # 这一轮实际启用了哪些源：换学者/换设置后的两轮数字不可直接比较，
            # 报告与看板要能一眼看出差异来自"源开关"而不是"结果变差"。
            "sources": getattr(self, "source_policy", {}),
            "sources_disabled": [
                label for key, label in SOURCE_LABELS.items() if not getattr(self, "source_policy", {}).get(key, True)
            ],
        }

    def _write_cache_usage(self, cache_meta: dict[str, Any]) -> None:
        """把这一轮"哪些数据是抓的、哪些是缓存兜的"单独落一份文件。

        run_meta.json 会被报告和看板读取，但那份文件很长；演示答辩时被问
        "这个数字是当场抓的还是上次的"要能一眼翻到，所以缓存使用情况另存一份。
        """
        payload = dict(cache_meta)
        http = getattr(self, "http", None)
        payload["fallbacks"] = getattr(http, "fallbacks", [])
        payload["cache_dir"] = str(self.config.cache_dir)
        (self.output_dir / "cache_usage.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _identity_online(self) -> bool:
        """按署名作者 id 取档案这一路是否可以联网。

        cache-only 轮里整条流水线不联网，但"作者档案"这一路可以单独放行：
        域名白名单 + 响应落共享快照，只补一次、下一轮直接复用。
        """
        if self.identity_live and self.cache_mode == "cache-only":
            return True
        return not self.offline

    def _wall_left(self) -> float | None:
        """距离墙钟上限还剩多少秒；没设上限（配置为 null / 0）时返回 None。"""
        wall_limit = float(self.config.get("budget.max_wall_seconds") or 0)
        if not wall_limit:
            return None
        return wall_limit - self.budget.elapsed_seconds()

    def _budget_stopped(self, budget_interrupted: bool) -> bool:
        """循环间预算检查：已到墙钟上限或已因 BudgetExceeded 中断则停止。"""
        if budget_interrupted:
            return True
        wall_limit = float(self.config.get("budget.max_wall_seconds") or 0)
        return bool(wall_limit and self.budget.elapsed_seconds() >= wall_limit)


class _PerTargetReadCap:
    """每篇代表作的"取到正文"额度。

    计的是正文（`document` 非空），不是候选标题：候选里常有拿不到正文的（付费墙、
    只有摘要、PDF 与标题不符），按候选截断会让"设 20 篇只读到 3 篇"变成常态。
    额度与缓存口径无关：正文来自联网下载还是本地全文库，都算一篇。
    """

    def __init__(self, cap: int) -> None:
        self.cap = max(0, int(cap or 0))
        self.reads: dict[str, int] = {}
        self.skipped: dict[str, int] = {}
        self._capped: set[str] = set()

    def allows(self, key: str) -> bool:
        """这篇代表作还能不能继续要正文（cap<=0 恒为 True）。"""
        return self.cap <= 0 or key not in self._capped

    def full(self, key: str) -> bool:
        """额度是否已经用满（流水线预取会多抓几篇，回收时要靠它兜底）。"""
        return self.cap > 0 and self.reads.get(key, 0) >= self.cap

    def note_fulltext(self, key: str) -> bool:
        """记一篇读到正文；返回是否"这一刻刚好满额"（用于只记一次决策）。"""
        self.reads[key] = self.reads.get(key, 0) + 1
        if self.cap > 0 and self.reads[key] >= self.cap and key not in self._capped:
            self._capped.add(key)
            return True
        return False

    def note_skipped(self, key: str) -> None:
        self.skipped[key] = self.skipped.get(key, 0) + 1

    def summary(self) -> dict[str, int]:
        return {
            "per_target_read_cap": self.cap,
            "per_target_reads": sum(self.reads.values()),
            "per_target_reads_max": max(self.reads.values(), default=0),
            "per_target_cap_skipped": sum(self.skipped.values()),
            "per_target_capped_targets": len(self._capped),
        }


def _round_robin_pairs(pairs: list[tuple[Any, list[Any]]]) -> list[tuple[Any, list[Any]]]:
    """把 (代表作, 来源列表) 摊平成跨代表作轮转的顺序，每个元素只带一个来源。

    输入里每个来源列表已按价值排好序，这里只改读取顺序，不改排序结果。
    """
    queues = [(target, list(sources)) for target, sources in pairs if sources]
    ordered: list[tuple[Any, list[Any]]] = []
    round_index = 0
    while True:
        taken = False
        for target, sources in queues:
            if round_index < len(sources):
                ordered.append((target, [sources[round_index]]))
                taken = True
        if not taken:
            return ordered
        round_index += 1


