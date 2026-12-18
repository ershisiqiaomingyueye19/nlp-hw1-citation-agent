"""核对一次真实采集，在临时目录按完整与减半预算各重放一次。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

from citation_agent.agent.orchestrator import CitationAgent
from citation_agent.config import load_config
from citation_agent.ingestion.representative import select_across_sources
from citation_agent.ingestion.sources import ranking_sources
from citation_agent.schemas import CitationSource, PaperRecord
from citation_agent.utils.text import normalize_title

FILES = [
    "disambiguation.json",
    "whitelist.json",
    "ranking.json",
    "ranking.csv",
    "representative_ranking.json",
    "representatives.json",
    "handoff.csv",
    "citing_papers.json",
    "recall.json",
]


def read(path):
    return json.loads(path.read_bytes())


def fingerprints(folder):
    # Windows 和 Linux 文本换行不同。原始 HTTP 快照另行按原字节逐个验证。
    return {
        name: hashlib.sha256((folder / name).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for name in FILES
    }


def check_data(folder):
    scope = read(folder / "scope.json")
    decisions = read(folder / "disambiguation.json")
    whitelist = read(folder / "whitelist.json")
    confirmed = {row["dedup_key"] for row in whitelist}
    if len(decisions) != scope["candidates"] or Counter(r["state"] for r in decisions) != scope["states"]:
        raise ValueError("消歧三态统计与范围记录不一致")
    if confirmed != {r["dedup_key"] for r in decisions if r["state"] == "confirmed"}:
        raise ValueError("白名单与消歧确认集合不一致")
    first, last = scope["publication_years"]
    if any(not first <= r["year"] <= last for r in whitelist):
        raise ValueError("确认论文超出发表年份范围")
    ranked = read(folder / "ranking.json")
    enabled = set(ranking_sources(scope.get("sources")))
    scored = {
        r["dedup_key"]: len(enabled.intersection(r["citation_counts"]))
        for r in whitelist if enabled.intersection(r["citation_counts"])
    }
    if ranked["sources_scored"] != scored:
        raise ValueError("总排名与启用库的逐篇计数来源不一致")
    selected = {row["paper"]["dedup_key"] for row in read(folder / "representatives.json")}
    if (enabled and not selected) or not selected <= scored.keys() or selected != set(ranked["selected"]):
        raise ValueError("代表作必须来自有计数的确认论文且与排名一致")
    targets = {}
    keys = set()
    unique = set()
    start, end = scope["citation_years"]
    for group in read(folder / "citing_papers.json"):
        target = PaperRecord.from_dict(group["target"])
        if target.dedup_key not in selected or target.dedup_key in targets:
            raise ValueError("交接文件中的代表作重复或未入选")
        targets[target.dedup_key] = len(group["sources"])
        for entry in group["sources"]:
            source = CitationSource.from_dict(entry)
            if not source.dedup_key or not source.observed_in or source.read_version:
                raise ValueError(f"来源缺少去重键、方向来源或提前填了阅读版本 {source.title}")
            if not max(target.year, start) <= source.year <= end:
                raise ValueError(f"超出施引范围 {source.title}")
            key = (target.dedup_key, source.dedup_key, source.source_id)
            if key in keys:
                raise ValueError(f"重复关系 {key}")
            keys.add(key)
            unique.add(source.source_id)
    expected = {row["target"]: row["after_dedup"] for row in scope["targets"]}
    if set(targets) != selected or targets != expected:
        raise ValueError("代表作集合或逐篇来源数与调查记录不一致")
    if (len(keys), len(unique)) != (scope["pairs"], scope["unique_sources"]):
        raise ValueError("关系或独立来源数量与调查记录不一致")
    with (folder / "handoff.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = [(r["代表作键"], r["施引论文键"], r["来源ID"]) for r in csv.DictReader(f)]
    if set(rows) != keys or len(rows) != len(keys):
        raise ValueError("CSV 与 JSON 交接关系不一致")
    matched = total = 0
    for ref in read(folder / "recall.json"):
        found, missing = set(ref.get("matched", [])), set(ref.get("missing", []))
        if found & missing or found | missing != set(ref.get("baseline_dois", [])):
            raise ValueError("对照 DOI 集合不一致")
        matched += len(found)
        total += len(found | missing)
    if (matched, total) != (scope["reference_matched"], scope["reference_total"]):
        raise ValueError("对照分子和分母与范围记录不一致")
    return scope


def selection_controls(folder, config):
    """固定同一份已确认论文，单独改变排序参数，不再请求任何接口。"""
    papers = [PaperRecord.from_dict(row) for row in read(folder / "whitelist.json")]
    cfg = load_config(config)
    settings = cfg.get("selection")
    policy = read(folder / "scope.json").get("sources")
    sources = {k: {"enabled": v} for k, v in policy.items()} if policy else cfg.get("sources")
    controls = {
        "all_weights": {"scenarios": 1 + 2 * len(settings["weights"])},
        "band": {"cutoff": "band"},
        "top_three": {"cutoff": "rank", "max_rank": 3},
        "alternate_citations": {
            "citations_mode": "log_per_year" if settings["citations_mode"] == "log" else "log"
        },
    }
    result = {}
    for name, overrides in controls.items():
        params = {**settings, **overrides}
        chosen, audit = select_across_sources(papers, {"selection": params, "sources": sources})
        result[name] = {
            "overrides": overrides,
            "scenarios": list(audit["weights"]),
            "selected": {r.paper.dedup_key: r.stability for r in chosen if r.selected},
        }
    return result


def version_review(folder):
    """同一代表作下，列出同题而 DOI 不同的候选，交给全文核查，避免重复计入支持。"""
    review = []
    for group in read(folder / "citing_papers.json"):
        by_title = defaultdict(list)
        for source in group["sources"]:
            if source["doi"]:
                by_title[normalize_title(source["title"])].append(source)
        for rows in by_title.values():
            if len({s["doi"] for s in rows}) > 1:
                review.append({
                    "target": group["target"]["dedup_key"],
                    "title": rows[0]["title"],
                    "dois": sorted(s["doi"] for s in rows),
                })
    return review


def compare(folder, config):
    scope = check_data(folder)
    original = fingerprints(folder)
    report = {"sha256_lf": original, "checks": {}}
    with tempfile.TemporaryDirectory() as temp:
        for label in ("full", "half"):
            target = Path(temp) / label
            # CLI 的 --disable-source 覆盖不会回写原 YAML，不能在复核时重新打开。
            agent = CitationAgent(config, output_dir=target, sources=scope.get("sources"))
            if label == "half":
                agent.budget.halve()
            summary = agent.run(collect_only=True, replay=folder)
            hashes = fingerprints(target)
            different = [name for name in FILES if original[name] != hashes[name]]
            if summary["network_calls"] or (label == "full" and different):
                raise ValueError(f"重放未通过 {label} {different}")
            report["checks"][label] = {
                "network_calls": summary["network_calls"],
                "search_limit": summary["budget"]["limits"]["max_searches"],
                "attempts": summary["budget"]["used"]["max_searches"],
                "same_representatives": summary["selected"] == scope["selected"],
                "pairs": summary["pairs"],
                "unique_sources": summary["unique_sources"],
                "budget_stop": summary["budget_stop"],
                "different_files": different,
            }
    report["selection_controls"] = selection_controls(folder, config)
    report["version_review"] = version_review(folder)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--config", type=Path, default=Path("configs/chenlu.yaml"))
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    result = json.dumps(compare(args.folder, args.config), ensure_ascii=False, indent=2)
    if args.out:
        args.out.write_text(result, encoding="utf-8")
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
