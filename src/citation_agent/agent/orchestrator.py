"""端到端编排：只做依赖装配与串联，四个 stage 已拆到独立模块。

阶段：resolve → disambiguate → select → collect → locate → judge → aggregate → report
每个 stage 是独立函数（agent/stages/ 包下），不共享可变状态，便于分工修改与单测。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..agent.llm import LLMClient
from ..config import Config, load_config
from ..fulltext.parser import load_document
from ..fulltext.resolver import FulltextResolver
from ..ingestion.budget import Budget
from ..ingestion.clients import OpenAlexClient, SemanticScholarClient
from ..ingestion.disambiguation import disambiguate
from ..ingestion.representative import select_representatives
from ..judgment.policy import DecisionLog, PolicyEngine
from ..schemas import (
    EvidenceItem,
    PaperRecord,
    ScholarProfile,
)
from ..utils.cache import DiskCache
from ..utils.http import HttpClient
from ..utils.logging import setup_logging
from ..utils.text import normalize_title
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
    ) -> None:
        self.config: Config = load_config(config_path)
        self.offline = offline
        self.output_dir = Path(output_dir) if output_dir else self.config.output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.budget = Budget(limits=dict(self.config.get("budget", {})))
        self.decision_log = DecisionLog(self.output_dir / "decisions.jsonl")
        self.policy = PolicyEngine(self.config.get("judgment", {}))
        self._decision_index = 0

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
            )
            self.s2 = SemanticScholarClient(self.http, self.budget)
            self.openalex = OpenAlexClient(self.http, self.budget)

        self.resolver = FulltextResolver(
            self.config.get("fulltext", {}),
            self.http,
            self.budget,
            download_dir=self.config.get("fulltext.download_dir", "data/fulltext"),
        )
        self.llm = LLMClient(
            base_url=self.config.get("llm.base_url"),
            model=self.config.get("llm.model"),
            timeout=int(self.config.get("llm.timeout", 60)),
            temperature=float(self.config.get("llm.temperature", 0.0)),
            budget_spend=self.budget.spend,
        )

    # ---------- 学者与代表作 ----------

    def _load_papers(self, profile: ScholarProfile) -> list[PaperRecord]:
        if self.offline:
            import json as _json
            path = DEMO_DIR / "papers.json"
            return [PaperRecord.from_dict(row) for row in _json.loads(path.read_text(encoding="utf-8"))]

        assert self.s2 is not None and self.openalex is not None
        collected: dict[str, PaperRecord] = {}
        queries = [profile.name, *profile.whitelist_titles]
        for query in queries:
            for paper in self.s2.search_papers(query, limit=20):
                collected[normalize_title(paper.title)] = paper
        try:
            for paper in self.openalex.search_papers(profile.name, limit=20):
                collected.setdefault(normalize_title(paper.title), paper)
        except Exception:  # OpenAlex 是备份源，失败不阻塞主流程
            pass
        for title in profile.whitelist_titles:
            for paper in collected.values():
                if normalize_title(paper.title) == normalize_title(title):
                    paper.is_whitelist = True
        return list(collected.values())

    def _fixture_map(self) -> dict[str, str]:
        import json as _json
        path = DEMO_DIR / "fulltexts.json"
        if not path.exists():
            return {}
        raw = _json.loads(path.read_text(encoding="utf-8"))
        return {key: str(DEMO_DIR / value) for key, value in raw.items()}

    def _record(self, **kwargs: Any) -> None:
        self._decision_index += 1
        record = self.policy.record(self._decision_index, **kwargs)
        self.decision_log.append(record)

    # ---------- 编排 ----------

    def run(self) -> dict[str, Any]:
        setup_logging()
        profile = ScholarProfile.from_dict(self.config.get("scholar", {}))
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
        }

        papers = self._load_papers(profile)
        decisions = disambiguate(profile, papers)
        confirmed = [d.paper for d in decisions if d.state == "confirmed"]
        pending = [d for d in decisions if d.state == "pending"]
        if pending:
            self._record(
                trigger="同名候选无法自动判定",
                observation=f"{len(pending)} 篇候选处于待定",
                action="入选三态表附录，不进入代表作打分",
                before="候选集",
                after="待定/人工复核",
                phase="disambiguate",
            )
        if not confirmed:
            raise RuntimeError(
                "没有确认的候选论文。请补充 scholar.whitelist_titles / 合作者 / 机构等消歧锚点，"
                "不要直接使用 authorId 结果。"
            )
        representatives = select_representatives(
            confirmed,
            top_k=int(self.config.get("selection.top_k", 3)),
            perturbation=float(self.config.get("selection.perturbation", 0.2)),
            scenarios=int(self.config.get("selection.scenarios", 7)),
            stability_threshold=float(self.config.get("selection.stability_threshold", 0.66)),
            weights=self.config.get("selection.weights"),
        )
        selected = [r for r in representatives if r.selected]
        if not selected:
            raise RuntimeError("没有通过扰动稳定性检验的代表作：请放宽 top_k 或补充候选论文")

        # Stage 1 采集：返回 (代表作 × 来源列表) 成对结构
        pairs, budget_interrupted = stage_collect(
            selected, profile, coverage,
            offline=self.offline,
            s2=self.s2,
            budget=self.budget,
            config=self.config,
            record_fn=self._record,
        )

        # Stage 2+3 定位 + 判定：按 (target, sources) 成对迭代
        evidence: list[EvidenceItem] = []
        evidence_index = 0
        identity_cache: dict[str, Any] = {}  # source_id → IdentityResult（缺陷 3 修复）
        fixture_map = self._fixture_map() if self.offline else {}
        min_similarity = float(self.config.get("anchor.min_title_similarity", 0.85))
        year_tolerance = int(self.config.get("anchor.year_tolerance", 1))

        for target, sources in pairs:
            for source in sources:
                if self._budget_stopped(budget_interrupted):
                    break
                coverage["fulltext_attempted"] += 1
                result = self.resolver.resolve(source, fixture_path=fixture_map.get(source.source_id))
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
                    continue
                coverage["fulltext_success"] += 1
                document = load_document(result.path, source.source_id)
                points = stage_locate(
                    document, target, coverage,
                    min_similarity=min_similarity,
                    year_tolerance=year_tolerance,
                )
                # 身份核验：每个 source 只查一次（缺陷 3 修复）
                if source.source_id not in identity_cache:
                    from .stages.judge import _verify_identity_cached
                    identity_cache[source.source_id] = _verify_identity_cached(
                        source, offline=self.offline, openalex=self.openalex
                    )
                for point in points:
                    evidence_index += 1
                    item = stage_judge_point(
                        source, target, point, document, document.text,
                        evidence_index=evidence_index,
                        llm=self.llm,
                        policy=self.policy,
                        config=self.config,
                        offline=self.offline,
                        openalex=self.openalex,
                        identity_result=identity_cache[source.source_id],
                        record_fn=self._record,
                    )
                    item.note = f"target={target.title}; " + item.note
                    evidence.append(item)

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
