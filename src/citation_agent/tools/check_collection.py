"""核对一次真实采集，在临时目录按完整与减半预算各重放一次。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import tempfile
from pathlib import Path

from citation_agent.agent.orchestrator import CitationAgent
from citation_agent.schemas import CitationSource, PaperRecord

FILES = [
    "disambiguation.json",
    "whitelist.json",
    "ranking.json",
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
    confirmed = {row["dedup_key"] for row in read(folder / "whitelist.json")}
    selected = {row["paper"]["dedup_key"] for row in read(folder / "representatives.json")}
    if not selected or not selected <= confirmed:
        raise ValueError("代表作必须来自确认论文")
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


def compare(folder, config):
    scope = check_data(folder)
    original = fingerprints(folder)
    report = {"sha256_lf": original, "checks": {}}
    with tempfile.TemporaryDirectory() as temp:
        for label in ("full", "half"):
            target = Path(temp) / label
            agent = CitationAgent(config, output_dir=target)
            if label == "half":
                agent.budget.halve()
            summary = agent.run(collect_only=True, replay=folder)
            hashes = fingerprints(target)
            different = [name for name in FILES if original[name] != hashes[name]]
            if summary["network_calls"] or (label == "full" and different):
                raise ValueError(f"重放未通过 {label} {different}")
            report["checks"][label] = {
                "network_calls": summary["network_calls"],
                # 上限可能是"不设上限"（null/缺省）：这里照实写 None，不伪造一个数字
                "search_limit": summary["budget"]["limits"].get("max_searches"),
                "attempts": summary["budget"]["used"]["max_searches"],
                "same_representatives": summary["selected"] == scope["selected"],
                "pairs": summary["pairs"],
                "unique_sources": summary["unique_sources"],
                "budget_stop": summary["budget_stop"],
                "different_files": different,
            }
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
