"""端到端编排：只做依赖装配与串联，四个 stage 已拆到独立模块。

阶段：resolve → disambiguate → select → collect → locate → judge → aggregate → report
每个 stage 是独立函数（agent/stages/ 包下），不共享可变状态，便于分工修改与单测。
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from ..agent.llm import LLMClient
from ..config import Config, load_config
from ..fulltext.parser import load_document
from ..fulltext.tei_resolver import TeiResolver
from ..ingestion.budget import Budget, BudgetExceeded
from ..ingestion.clients import OpenAlexClient, SemanticScholarClient
from ..ingestion.disambiguation import disambiguate
from ..ingestion.manual_corpus import load_manual_corpus
from ..ingestion.pipeline import prepare, write_collection
from ..ingestion.representative import select_representatives
from ..ingestion.snapshots import SnapshotClient
from ..ingestion.versions import mark_read_version
from ..judgment.classifier import POSITIVE_CATEGORIES
from ..judgment.identity import (
    ExternalAuthor,
    load_affiliation_overrides,
    load_title_registry,
)
from ..judgment.policy import DecisionLog, PolicyEngine
from ..schemas import (
    EvidenceItem,
    PaperRecord,
    ScholarProfile,
)
from ..utils.cache import DiskCache
from ..utils.env import load_env
from ..utils.http import HttpClient
from ..utils.logging import setup_logging
from .stages.aggregate import (
    stage_aggregate,
    stage_final_stop_check,
    write_and_validate,
)
from .stages.collect import stage_collect
from .stages.judge import stage_judge_point
from .stages.locate import stage_locate

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEMO_DIR = PROJECT_ROOT / "examples" / "demo"


class CitationAgent:
    def __init__(
        self,
        config_path: str | Path,
        offline: bool = False,
        output_dir: str | Path | None = None,
        corpus: str = "auto",
        overrides: dict[str, Any] | None = None,
    ) -> None:
        self.config: Config = load_config(config_path, overrides=overrides)
        load_env()  # 直接以脚本/库方式调用时也认 .env，不只 CLI 入口
        self.offline = offline
        # corpus: auto / demo / manual / online
        # auto = offline 时用合成 demo 数据，否则走在线接口
        self.corpus = ("demo" if offline else "online") if corpus == "auto" else corpus
        if self.corpus == "demo":
            self.offline = True
        self.output_dir = Path(output_dir) if output_dir else self.config.output_dir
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
        if not offline:
            cache = DiskCache(self.config.cache_dir, ttl=int(self.config.get("http.cache_ttl", 86400)))
            self.http = HttpClient(
                cache=cache,
                timeout=int(self.config.get("http.timeout", 30)),
                max_retries=int(self.config.get("http.max_retries", 4)),
                backoff_base=float(self.config.get("http.backoff_base", 1.5)),
                min_interval=float(self.config.get("http.min_interval", 1.1)),
                user_agent=str(self.config.get("fulltext.user_agent", "citation-agent/0.1")),
                max_retry_wait=float(self.config.get("http.max_retry_wait", 20)),
            )
            self.s2 = SemanticScholarClient(self.http, self.budget)
            self.openalex = OpenAlexClient(self.http, self.budget)

        # 2026-12-12 实测：OpenAlex /authors 返回 429 Insufficient budget（当日配额耗尽，
        # Retry-After 66652s）；S2 author/search 虽 200，但无 key 时返回 "Cao Rui-sheng"
        # 这类缩写实体且无 ORCID/机构，按姓名搜人反而制造同名混淆。
        # 因此身份核验改用引用文献自身的书目元数据作者表作锚点，S2/OpenAlex 仅兜底；
        # 任一源被限流都降级为“未核验”，不阻塞整轮。
        self._s2_for_identity = self.s2
        if self.corpus == "manual":
            self._record(
                trigger="身份核验数据源",
                observation="OpenAlex 429 配额耗尽；S2 姓名检索返回无 ORCID/机构的缩写实体",
                action="以引用文献书目元数据的作者表为锚点，头衔只认静态名单；S2/OpenAlex 仅在没有作者表时兜底，限流即降级为未核验",
                before="按姓名检索 S2/OpenAlex 作者档案",
                after="书目元数据锚点 + 静态头衔名单",
                phase="identity",
            )

        self.resolver = TeiResolver(
            self.config.get("fulltext", {}),
            self.http,
            self.budget,
            download_dir=self.config.get("fulltext.download_dir", "data/fulltext"),
        )
        # demo 语料是管线自检，不调用 LLM：否则 .env 里配了 key 之后，
        # 一次网络抖动就会把 120 秒的墙钟预算耗在连接超时上（曾出现 5 条证据掉成 1 条）。
        self.llm = (
            None
            if self.corpus == "demo"
            else LLMClient(
                base_url=self.config.get("llm.base_url"),
                model=self.config.get("llm.model"),
                timeout=int(self.config.get("llm.timeout", 60)),
                temperature=float(self.config.get("llm.temperature", 0.0)),
                max_retries=int(self.config.get("llm.max_retries", 3)),
                backoff_base=float(self.config.get("llm.backoff_base", 2.0)),
                budget_spend=self.budget.spend,
                cache=DiskCache(self.config.cache_dir, ttl=int(self.config.get("http.cache_ttl", 86400))),
            )
        )

    # ---------- 学者与代表作 ----------

    def _load_demo_papers(self) -> list[PaperRecord]:
        rows = json.loads((DEMO_DIR / "papers.json").read_text(encoding="utf-8"))
        return [PaperRecord.from_dict(row) for row in rows]

    def _fixture_map(self) -> dict[str, str]:
        import json as _json
        path = DEMO_DIR / "fulltexts.json"
        if not path.exists():
            return {}
        raw = _json.loads(path.read_text(encoding="utf-8"))
        return {key: str(DEMO_DIR / value) for key, value in raw.items()}

    def _record(self, **kwargs: Any) -> None:
        with self._record_lock:
            self._decision_index += 1
            record = self.policy.record(self._decision_index, **kwargs)
            self.decision_log.append(record)

    def _load_identity_fixture(self) -> dict[str, dict[str, Any]]:
        """离线模式的外部作者档案：用于演示“有来源才认头衔”的身份核验。"""
        if not self.offline:
            return {}
        path = DEMO_DIR / "identity.json"
        if not path.exists():
            return {}
        return json.loads(path.read_text(encoding="utf-8"))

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

        换学者时要求不同：manual 语料只认本地清单，不需要主页与白名单；
        在线线的首跳是主页作品列表，主页必须有，缺了直接失败。
        """
        if self.offline:
            return
        problems: list[str] = []
        if not profile.name:
            problems.append("scholar.name 为空")
        if self.corpus == "manual":
            if not (self.config.get("manual.representatives") or {}):
                problems.append("manual.representatives 为空（manual 语料必须显式列出代表作）")
            if problems:
                raise RuntimeError(
                    "人工语料输入未就绪："
                    + "；".join(problems)
                    + "。请补齐配置或改走 --corpus online。"
                )
            return
        homepage = profile.homepage or ""
        if not homepage or "example.org" in homepage or "replace-with" in homepage:
            problems.append("scholar.homepage 仍是占位地址，在线线首跳要读主页作品列表")
        if problems:
            raise RuntimeError(
                "真实运行输入未就绪："
                + "；".join(problems)
                + "。可用 --scholar NAME --homepage URL 等参数覆盖配置，"
                "或改走 --corpus manual；流程自检可用 configs/demo.yaml --offline。"
            )
        if not profile.whitelist_titles:
            self._record(
                trigger="输入配置告警",
                observation="目标学者代表作白名单为空",
                action="继续运行，消歧只依赖姓名/机构/DBLP，代表作打分稳定性下降",
                before="白名单锚定",
                after="仅姓名与机构锚定",
                phase="preflight",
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

    def run(self, *, collect_only: bool = False, replay: str | Path | None = None) -> dict[str, Any]:
        if self.offline and (collect_only or replay):
            raise ValueError("合成 demo 与真实元数据采集或重放不能混用")
        setup_logging()
        profile = ScholarProfile.from_dict(self.config.get("scholar", {}))
        self._preflight(profile)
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
        }

        fixture_map: dict[str, str] = {}
        client = None
        if self.corpus == "manual":
            # 人工下载语料：代表作与来源都由本地清单装配，不联网重查
            corpus = load_manual_corpus(self.config.get("manual", {}) or {}, profile)
            representatives = corpus.representatives
            selected = corpus.representatives
            pairs = corpus.pairs
            fixture_map = corpus.fixture_map
            decisions = []
            budget_interrupted = False
            coverage["candidate_total"] = corpus.stats.get("rows_total", 0)
            coverage["after_dedup"] = corpus.stats.get("rows_usable", 0)
            coverage["pdf_corrupt"] = corpus.stats.get("pdf_corrupt", 0)
            self._record(
                trigger="语料来源：人工下载语料",
                observation=(
                    f"清单 {corpus.stats.get('rows_total', 0)} 行，可用 {corpus.stats.get('rows_usable', 0)} 条；"
                    f"PDF 结构损坏 {corpus.stats.get('pdf_corrupt', 0)} 篇、文件缺失 "
                    f"{corpus.stats.get('file_missing', 0)} 篇"
                ),
                action="只用本地 PDF 与清单，不联网重查；损坏文件不进全文成功计数",
                before="在线五跳获取",
                after="人工语料离线链路",
                phase="collect",
            )
            papers = []
        elif self.offline:
            papers = self._load_demo_papers()
            decisions = disambiguate(profile, papers)
            confirmed = [d.paper for d in decisions if d.state == "confirmed"]
            pending = sum(d.state == "pending" for d in decisions)
            if pending:
                self._record(
                    trigger="同名候选无法自动判定",
                    observation=f"{pending} 篇候选处于待定",
                    action="入选三态表附录，不进入代表作打分",
                    before="候选集", after="待定/人工复核", phase="disambiguate",
                )
            representatives = select_representatives(confirmed, **self.config.get("selection"))
            selected = [r for r in representatives if r.selected]
            if not selected:
                raise RuntimeError("没有稳定入选的代表作，请检查消歧表、排名和检索预算")
            pairs, budget_interrupted = stage_collect(
                selected, profile, coverage, offline=True,
                config=self.config, record_fn=self._record,
            )
            fixture_map = self._fixture_map()
        else:
            cache = (Path(replay) if replay else self.output_dir) / "cache"
            client = SnapshotClient(self.http, self.budget, cache, replay=bool(replay))
            decisions, representatives, audit = prepare(client, profile, self.config, self._record)
            pending = sum(d.state == "pending" for d in decisions)
            if pending:
                self._record(
                    trigger="同名候选无法自动判定",
                    observation=f"{pending} 篇候选处于待定",
                    action="入选三态表附录，不进入代表作打分",
                    before="候选集", after="待定/人工复核", phase="disambiguate",
                )
            selected = [r for r in representatives if r.selected]
            pairs, budget_interrupted = stage_collect(
                selected, profile, coverage, offline=False, client=client,
                config=self.config, record_fn=self._record,
            )
            if client is not None:
                summary = write_collection(self.output_dir, profile, self.config, client, decisions,
                                           representatives, audit, pairs, coverage, self._record)
                budget_interrupted = bool(client.stopped)
                if collect_only:
                    return summary
            if not selected:
                raise RuntimeError("没有稳定入选的代表作，请检查消歧表、排名和检索预算")
            fixture_map = self._fixture_map() if self.corpus == "demo" else {}

        # Stage 2+3 定位 + 判定：按 (target, sources) 成对迭代
        evidence: list[EvidenceItem] = []
        identity_cache: dict[str, Any] = {}  # source_id → IdentityResult
        identity_fixture = self._load_identity_fixture() if self.corpus == "demo" else {}
        registry_path = self.config.get("identity.titles_registry")
        if registry_path and not Path(registry_path).is_absolute():
            registry_path = PROJECT_ROOT / registry_path
        title_registry = load_title_registry(registry_path)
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
        min_similarity = float(self.config.get("anchor.min_title_similarity", 0.85))
        year_tolerance = int(self.config.get("anchor.year_tolerance", 1))
        max_streak = int(self.config.get("judgment.max_consecutive_no_new", 10))
        no_new_streak = 0
        stopped_on_material_gap = False
        unverified_sources: list[str] = []

        for target, sources in pairs:
            if self._budget_stopped(budget_interrupted) or stopped_on_material_gap:
                break
            for source in sources:
                if self._budget_stopped(budget_interrupted) or stopped_on_material_gap:
                    break
                positive_before = sum(1 for e in evidence if e.category in POSITIVE_CATEGORIES)

                coverage["fulltext_attempted"] += 1
                try:
                    result = self.resolver.resolve(source, fixture_path=fixture_map.get(source.source_id))
                except BudgetExceeded as exc:
                    # 下载/解析预算耗尽同样必须收口，不能掀掉整个 run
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
                if result.status != "fulltext":
                    coverage["no_fulltext"] += 1
                    self._record(
                        trigger="全文获取五跳失败",
                        observation=f"{source.source_id} 失败原因码: {result.reason_codes}",
                        action="标记 no_fulltext，不进入判定，也不推断引用用途",
                        before="待判定",
                        after="用途未知",
                        phase="retrieve",
                    )
                else:
                    coverage["fulltext_success"] += 1
                    successful_url = next((a.url for a in result.attempts if a.status == "success"), "")
                    if not self.offline:
                        mark_read_version(source, successful_url)
                    document = load_document(result.path, source.source_id)
                    points = stage_locate(
                        document, target, coverage,
                        min_similarity=min_similarity,
                        year_tolerance=year_tolerance,
                        lock=self._coverage_lock,
                    )
                    with self._coverage_lock:
                        # 方括号制与作者-年份制分开计：两者都不核对参考文献条目，
                        # 但定位靠的信号不同，混在一个数字里说不清为什么"近似"。
                        coverage["keyword_located"] += sum(
                            1 for point in points if point.match_method == "keyword"
                        )
                        coverage["author_year_located"] = coverage.get(
                            "author_year_located", 0
                        ) + sum(1 for point in points if point.match_method == "keyword_author_year")                    # 身份核验：每个来源只查一次（跨代表作复用缓存）
                    cache_key = source.source_id
                    if cache_key not in identity_cache:
                        from .stages.judge import _verify_identity_cached

                        # 首页文本用于机构比对：作者单位几乎总在第一页，
                        # 拿它核"名单上的同名者"是否真是这篇引用文献的作者。
                        first_page = " ".join(
                            sent.text for sent in document.sentences if sent.page <= 1
                        ) or document.text[:3000]
                        identity = _verify_identity_cached(
                            source,
                            offline=self.offline,
                            openalex=self.openalex,
                            s2=self._s2_for_identity,
                            target_scholar=profile.name,
                            target_names=profile.name_variants,
                            target_authors=target.authors,
                            target_affiliation=profile.affiliation,
                            external_lookup=lambda name: self._externals_for_name(name, identity_fixture),
                            registry=title_registry,
                            record_fn=self._record,
                            first_page_text=first_page,
                            affiliation_overrides=affiliation_overrides,
                        )
                        identity_cache[cache_key] = identity
                        if identity.relation == "unverified":
                            unverified_sources.append(source.source_id)
                        # 名单上有同名的人、但引用文献首页找不到其机构：可能是同名陌生人，
                        # 也可能是本人换过单位。按作业要求宁可不算，也不写成正面证据。
                        if identity.titles and identity.titles_match == "unconfirmed":
                            self._record(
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
                    max_workers = int(self.config.get("judgment.max_workers", 4))
                    try:
                        if max_workers <= 1:
                            # 串行路径（保持原行为）
                            for point in points:
                                item = stage_judge_point(
                                    source, target, point, document, document.text,
                                    evidence_index=len(evidence) + 1,
                                    llm=self.llm,
                                    policy=self.policy,
                                    config=self.config,
                                    offline=self.offline,
                                    openalex=self.openalex,
                                    s2=self._s2_for_identity,
                                    target_scholar=profile.name,
                                    target_names=profile.name_variants,
                                    target_authors=target.authors,
                                    target_affiliation=profile.affiliation,
                                    external_lookup=lambda name: self._externals_for_name(name, identity_fixture),
                                    registry=title_registry,
                                    identity_result=identity_cache[cache_key],
                                    record_fn=self._record,
                                    affiliation_overrides=affiliation_overrides,
                                )
                                item.note = f"target={target.title}; " + item.note
                                with self._coverage_lock:
                                    evidence.append(item)
                        else:
                            # 并发路径：同一 source 的所有 point 并行判定
                            from concurrent.futures import ThreadPoolExecutor as TPE, as_completed

                            with TPE(max_workers=max_workers) as executor:
                                futures = {}
                                for idx, point in enumerate(points):
                                    future = executor.submit(
                                        stage_judge_point,
                                        source, target, point, document, document.text,
                                        evidence_index=idx + 1,
                                        llm=self.llm,
                                        policy=self.policy,
                                        config=self.config,
                                        offline=self.offline,
                                        openalex=self.openalex,
                                        s2=self._s2_for_identity,
                                        target_scholar=profile.name,
                                        target_names=profile.name_variants,
                                        target_authors=target.authors,
                                        target_affiliation=profile.affiliation,
                                        external_lookup=lambda name: self._externals_for_name(name, identity_fixture),
                                        registry=title_registry,
                                        identity_result=identity_cache[cache_key],
                                        record_fn=self._record,
                                        affiliation_overrides=affiliation_overrides,
                                    )
                                    futures[future] = (idx, point)
                                # 按完成顺序收集结果
                                completed_items = []
                                for future in as_completed(futures):
                                    idx, point = futures[future]
                                    item = future.result()
                                    item.note = f"target={target.title}; " + item.note
                                    completed_items.append((idx, item))
                                # 按原始 point 顺序分配编号
                                completed_items.sort(key=lambda x: x[0])
                                for new_idx, (_, item) in enumerate(completed_items):
                                    item.evidence_id = f"E{len(evidence) + new_idx + 1:02d}"
                                with self._coverage_lock:
                                    evidence.extend(item for _, item in completed_items)
                    except BudgetExceeded as exc:
                        # 预算耗尽必须停止并收口，不能继续用关键词法批量产出证据
                        budget_interrupted = True
                        self._record(
                            trigger="LLM/预算耗尽",
                            observation=str(exc),
                            action="停止判定并收口，仅用已判定证据出报告",
                            before="继续判定",
                            after="收口",
                            phase="stop",
                        )
                        break

                if budget_interrupted:
                    break

                # 连续无新增证据 → 材料不足就停手。
                # 人工语料是固定清单：不联网、不消耗检索预算，提前收口只会白丢材料，
                # 所以 manual 模式不启用这条停手规则（run15 就因此只跑了 44/72 篇）。
                positive_after = sum(1 for e in evidence if e.category in POSITIVE_CATEGORIES)
                no_new_streak = 0 if positive_after > positive_before else no_new_streak + 1
                if no_new_streak >= max_streak and self.corpus != "manual":
                    stopped_on_material_gap = True
                    self._record(
                        trigger=f"连续 {no_new_streak} 篇无新增正向证据",
                        observation="继续核查的边际收益过低，可用材料不足",
                        action="材料不足就停手：停止继续核查，仅用已获取材料出报告",
                        before="继续",
                        after="收口",
                        phase="stop",
                    )
            if stopped_on_material_gap:
                break

        # 全局独立来源数（跨代表作去重），与按代表作累计的 after_dedup 区分
        coverage["unique_sources"] = len({s.source_id for _, srcs in pairs for s in srcs})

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
            "validation_ok": not issues,
            "validation_issues": issues,
            "offline": self.offline,
        }
        (self.output_dir / "run_meta.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return meta

    def _budget_stopped(self, budget_interrupted: bool) -> bool:
        """循环间预算检查：已到墙钟上限或已因 BudgetExceeded 中断则停止。"""
        if budget_interrupted:
            return True
        wall_limit = float(self.config.get("budget.max_wall_seconds", 0))
        return bool(wall_limit and self.budget.elapsed_seconds() >= wall_limit)
