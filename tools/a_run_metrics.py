"""课程报告、汇报稿与图表共用的运行口径。只读同一个完整运行目录。"""

from __future__ import annotations

import csv
import json
from collections import Counter
from pathlib import Path

POSITIVE_CATS = ("method_adopt", "method_extend", "result_positive")


def short_name(title: str) -> str:
    for key in ("LGESQL", "SciEval", "Schema-Guided", "WebSRC"):
        if title.startswith(key):
            return key
    head = title.split(":")[0]
    return head if len(head) <= 14 else head[:12] + "…"


class RunMetrics:
    def __init__(self, path: Path):
        self.path = path

        def load(name):
            return json.loads((path / name).read_text(encoding="utf-8-sig"))

        self.scope = load("scope.json")
        self.audit = load("ranking.json")
        self.reps = load("representatives.json")
        self.cov = load("coverage.json")
        self.meta = load("run_meta.json")
        self.evidence = load("evidence.json")
        with (path / "ranking.csv").open(encoding="utf-8-sig", newline="") as fh:
            self.ranking = list(csv.DictReader(fh))
        self.papers = sorted(self.reps, key=lambda r: -float(r["score"]))
        # aggregate.stage_aggregate 只为正文证据分配 support_unit。
        self.in_text = [e for e in self.evidence if e.get("support_unit")]
        self.by_paper: dict[str, list[dict]] = {r["paper"]["paper_id"]: [] for r in self.reps}
        for e in self.evidence:
            if e["target_paper_id"] not in self.by_paper:
                raise ValueError("evidence.json 中有不属于本轮代表作的证据")
            if e.get("support_unit"):
                self.by_paper[e["target_paper_id"]].append(e)
        self._validate()

    def _validate(self):
        def check(label, actual, expected):
            if actual != expected:
                raise ValueError(f"{label} 不一致（{actual} 与 {expected}），请核对 --run 目录")

        for key, field in (
            ("candidate_total", "raw"),
            ("after_dedup", "pairs"),
            ("unique_sources", "unique_sources"),
        ):
            check(key, self.cov[key], self.scope[field])
        for key in (
            "fulltext_attempted",
            "fulltext_success",
            "pdf_mismatch",
            "no_fulltext",
            "cited_but_no_context",
            "located",
            "judged",
            "positive",
        ):
            if key not in self.cov:
                raise ValueError(f"coverage.json 缺少 {key}，请提供包含正文判读的完整运行目录")
        check("候选作品", self.scope["candidates"], sum(self.scope["states"].values()))
        check("确认作品", self.confirmed, self.audit["confirmed"])
        check("计分作品", len(self.ranking), len(self.audit["sources_scored"]))
        check(
            "入选分数及稳定率",
            sorted(
                (r["论文"], float(r["基准分"]), float(r["稳定率"]))
                for r in self.ranking
                if r["是否入选"].strip().lower() == "true"
            ),
            sorted((r["paper"]["title"], r["score"], r["stability"]) for r in self.papers),
        )
        check("入选作品", {r["paper"]["dedup_key"] for r in self.reps}, set(self.audit["selected"]))
        check("代表作 ID", set(self.by_paper), set(self.meta["selected_representatives"]))
        check("证据条数", len(self.evidence), self.meta["evidence_count"])
        check("正文证据", len(self.in_text), self.cov["in_text_evidence"])
        check("参考文献条目", len(self.evidence) - len(self.in_text), self.cov["in_bibliography"])
        check("支持单元", self.cov["judged"], self.meta["independent_support_units"])
        check("正文支持单元", len({e["support_unit"] for e in self.in_text}), self.cov["judged"])
        if not 0 <= self.cov["positive"] <= self.cov["judged"]:
            raise ValueError("正向支持单元数超出判读总数")
        if self.meta.get("validation_ok") is not True:
            raise ValueError("run_meta.json 标明本轮校验失败，请先检查 validation.json")
        for key, count in self.meta.get("coverage", {}).items():
            check("coverage." + key, self.cov.get(key), count)
        if not self.papers:
            raise ValueError("本轮没有入选代表作，无法生成代表作案例报告")

    @property
    def confirmed(self):
        return self.scope["states"].get("confirmed", 0)

    @property
    def pending(self):
        return self.scope["states"].get("pending", 0)

    @property
    def mode(self):
        cache = self.meta.get("cache", {})
        mode = cache.get("mode") or cache.get("mode_label") or "未记录"
        return ("A 快照重放，" if self.scope.get("replay") else "") + f"缓存模式 {mode}"

    @property
    def limitations(self):
        notes = []
        if self.scope.get("budget_stop"):
            notes.append("采集因预算限制停止")
        if self.scope.get("incomplete_queries"):
            notes.append(f"{len(self.scope['incomplete_queries'])} 项查询未翻至末页")
        if self.scope.get("failed_queries"):
            notes.append(f"{self.scope['failed_queries']} 项查询失败")
        if not self.in_text:
            notes.append("未取得正文证据，引用用途未知")
        return "，".join(notes) + "。" if notes else ""

    @property
    def stability(self):
        values = sorted(float(r["stability"]) for r in self.papers)
        if values[0] == values[-1]:
            return f"{values[0]:.2f}"
        return f"{values[0]:.2f}–{values[-1]:.2f}"

    @property
    def scenarios(self):
        weights = self.audit["weights"]
        base = weights["base"]
        changes = {
            round(row[k] / v - 1, 8) for row in weights.values() for k, v in base.items() if v and row[k] != v
        }
        delta = ""
        if len(changes) == 2 and min(changes) == -max(changes):
            delta = f"±{max(changes):.0%} "
        return f"{delta}扰动，含基准共 {len(weights)} 组" if changes else "仅基准权重"

    @property
    def formula(self):
        citation = "年均被引" if self.audit["citations_mode"] == "log_per_year" else "被引数"
        terms = [
            ("citations", f"ln(1 + {citation})"),
            ("corresponding", "通讯"),
            ("first_author", "首位"),
            ("last_author", "末位"),
            ("venue", "会议期刊"),
            ("focus", "主题匹配"),
            ("review", "综述"),
        ]
        w = self.audit["weights"]["base"]
        return " ".join(f"{w[k]:+g}×{label}" for k, label in terms).lstrip("+")

    @property
    def recall_note(self):
        total = self.scope.get("reference_total")
        if not total:
            return "OpenCitations 无可用对照分母，本轮相对召回率未定义。"
        hit = self.scope["reference_matched"]
        return (
            f"OpenCitations 对照命中 {hit}/{total}（{hit / total:.2%}）。"
            "该比例只度量对照集内的召回情况，不能外推到全部施引论文。"
        )

    def evidence_counts(self, paper_id):
        """逐篇图表按证据行分类，正向支持单元另用 coverage.positive。"""
        cats = Counter(e["category"] for e in self.by_paper[paper_id])
        cats["positive"] = sum(cats.pop(key, 0) for key in POSITIVE_CATS)
        return cats
