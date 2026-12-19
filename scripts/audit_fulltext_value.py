"""核验全文获取是否物有所值：逐篇对上"下没下到 / 有没定位到语境 / 有没有产出证据单元"。

为什么单独做一个脚本：`coverage.json` 只给总数（尝试 80、成功 69、定位 58…），
看总数无法判断"多下的那些有没有用"。这里把每一篇施引文献的三段状态连起来，
再对 PDF 做一次内容核对（标题是否对得上、引用语境是否真在正文里），
产出一张可复核的表，结论按表说话。

用法：
    python scripts/audit_fulltext_value.py --run outputs/live_chenlu_1219-192500
    python scripts/audit_fulltext_value.py --run outputs/live_chenlu_1219-192500 --verify 8
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

CJK = re.compile(r"[\u4e00-\u9fff]")


def _norm(text: str) -> str:
    # 先接掉排版断词（"mod-\nels"），否则跨行引文永远匹配不上
    text = re.sub(r"-\s*\n\s*", "", text or "")
    text = text.lower()
    text = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _probe(quote: str) -> str:
    """取引文里最长的一段连续 7 词窗口当探针：整句常被页码/公式截断，整句匹配会假阴性。"""
    words = _norm(quote).split()
    if len(words) < 7:
        return " ".join(words)
    best = ""
    for start in range(0, len(words) - 7 + 1):
        window = " ".join(words[start : start + 7])
        if len(window) > len(best):
            best = window
    return best


def load_evidence(run: Path) -> tuple[dict, dict]:
    """返回 (按来源聚拢的证据行, 每条证据的原文核对信息)。"""
    by_source: dict[str, list[dict]] = defaultdict(list)
    rows: dict[str, dict] = {}
    path = run / "evidence.csv"
    if not path.is_file():
        return by_source, rows
    # evidence.csv 带 BOM，表头首个字段会被读成 "\ufeffevidence_id"
    with path.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            by_source[row["source_id"]].append(row)
            rows[row["evidence_id"]] = row
    return by_source, rows


def load_attempts(fulltext_dir: Path, run_id: str) -> dict[str, dict]:
    """只取本轮 attempts：跨运行的追加日志必须按 run_id 过滤，否则会把历史混进来。"""
    out: dict[str, dict] = {}
    path = fulltext_dir / "attempts.jsonl"
    if not path.is_file():
        return out
    with path.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("run_id") != run_id:
                continue
            out[rec.get("source_id", "")] = rec
    return out


def pdf_path(fulltext_dir: Path, source_id: str) -> Path | None:
    for suffix in (".pdf", ".xml", ".tei.json"):
        cand = fulltext_dir / f"{source_id}{suffix}"
        if cand.is_file():
            return cand
    return None


def pdf_text(path: Path, limit_pages: int = 8) -> str:
    """取前几页文字做内容核对：标题、作者、引用语境通常都在前几页和参考文献区。"""
    import fitz  # PyMuPDF

    doc = fitz.open(str(path))
    try:
        parts = []
        for index, page in enumerate(doc):
            if index >= limit_pages:
                break
            parts.append(page.get_text())
        # 参考文献区常在末尾，另取最后两页
        if doc.page_count > limit_pages:
            for index in range(max(limit_pages, doc.page_count - 2), doc.page_count):
                parts.append(doc.load_page(index).get_text())
        return "\n".join(parts)
    finally:
        doc.close()


def audit(run: Path, fulltext_dir: Path, verify: int) -> dict:
    targets = json.loads((run / "citing_papers.json").read_text(encoding="utf-8"))
    by_source, evidence_rows = load_evidence(run)
    attempts = load_attempts(fulltext_dir, run.name)
    coverage = json.loads((run / "coverage.json").read_text(encoding="utf-8"))

    per_target: dict[str, dict] = {}
    rows: list[dict] = []
    SUBSTANTIVE = {"method_adopt", "method_extend", "data_reuse", "comparison", "negative"}
    for group in targets:
        target = group["target"]
        key = target["paper_id"]
        stat = per_target.setdefault(
            key,
            {
                "title": target["title"],
                "candidates": len(group["sources"]),
                "attempted": 0,
                "fulltext": 0,
                "with_evidence": 0,
                "substantive": 0,
                "background": 0,
                "unclear": 0,
            },
        )
        for source in group["sources"]:
            sid = source["source_id"]
            attempt = attempts.get(sid, {})
            evs = by_source.get(sid, [])
            status = attempt.get("status", "")
            if attempt:
                stat["attempted"] += 1
                if status == "fulltext":
                    stat["fulltext"] += 1
            if evs:
                stat["with_evidence"] += 1
                for ev in evs:
                    cat = ev.get("category", "")
                    if cat in SUBSTANTIVE:
                        stat["substantive"] += 1
                    elif cat == "background":
                        stat["background"] += 1
                    else:
                        stat["unclear"] += 1
            path = pdf_path(fulltext_dir, sid)
            rows.append(
                {
                    "target": target["title"][:60],
                    "source_id": sid,
                    "title": source.get("title", "")[:90],
                    "year": source.get("year", ""),
                    "doi": source.get("doi", ""),
                    "status": status,
                    "reasons": ";".join(attempt.get("reason_codes") or []),
                    "file": path.name if path else "",
                    "mb": round(path.stat().st_size / 1048576, 2) if path and path.suffix == ".pdf" else 0,
                    "evidence": len(evs),
                    "categories": ";".join(sorted({e.get("category", "") for e in evs})),
                    "quote_verified": ";".join({str(e.get("quote_verified")) for e in evs}),
                }
            )

    out_dir = run / "fulltext_audit"
    out_dir.mkdir(exist_ok=True)
    with (out_dir / "audit.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    # 库级：磁盘上的 PDF 有没有在任一轮里产出过证据
    every_evidence_sources: set[str] = set()
    for other in (ROOT / "outputs").glob("*/evidence.csv"):
        if other.parent.name.startswith("_"):
            continue
        with other.open(encoding="utf-8", errors="replace", newline="") as fh:
            for row in csv.DictReader(fh):
                if row.get("source_id"):
                    every_evidence_sources.add(row["source_id"])
    pdfs = sorted(fulltext_dir.glob("src-*.pdf"))
    never = [p for p in pdfs if p.stem not in every_evidence_sources]
    used = [p for p in pdfs if p.stem in every_evidence_sources]

    checks = []
    if verify:
        candidates = [r for r in rows if r["status"] == "fulltext"]
        # 抽样要覆盖"有证据"和"读了但没证据"两类，否则只核验了成功案例
        with_ev = [r for r in candidates if r["evidence"]]
        without = [r for r in candidates if not r["evidence"]]
        sample = with_ev[: verify // 2 + verify % 2] + without[: verify // 2]
        for row in sample:
            path = fulltext_dir / row["file"] if row["file"] else None
            if path is None or path.suffix != ".pdf":
                continue
            try:
                text = pdf_text(path)
            except Exception as exc:  # noqa: BLE001
                checks.append({**row, "check": f"打不开：{type(exc).__name__}"})
                continue
            norm_text = _norm(text)
            title_words = _norm(row["title"]).split()
            title_probe = " ".join(title_words[:6])
            title_hit = bool(title_probe) and title_probe in norm_text
            meta_title = ""
            meta_path = fulltext_dir / "meta" / f"{row['source_id']}.json"
            if meta_path.is_file():
                try:
                    meta_title = json.loads(meta_path.read_text(encoding="utf-8")).get("title", "")
                except ValueError:
                    meta_title = ""
            evs = [e for e in by_source.get(row["source_id"], []) if e.get("quote")]
            quote_hit = None
            if evs:
                probe = _probe(evs[0]["quote"])
                quote_hit = bool(probe) and probe in norm_text
                if quote_hit is False:
                    # 前 8 页＋末 2 页没命中时，全篇再找一次，把"截取范围不够"和"引文不在正文"分开
                    quote_hit = bool(probe) and probe in _norm(pdf_text(path, limit_pages=10_000))
            checks.append(
                {
                    **row,
                    "check": (
                        f"标题命中={title_hit}（库内题名与文件名{'一致' if meta_title and _norm(meta_title)[:40] in _norm(row['title'] + ' ' + meta_title) else '需人工看'}）；"
                        f"引文原文命中={quote_hit}；正文长度={len(text)}"
                    ),
                }
            )

    return {
        "per_target": per_target,
        "rows": rows,
        "coverage": coverage,
        "library": {
            "pdf_total": len(pdfs),
            "pdf_mb": round(sum(p.stat().st_size for p in pdfs) / 1048576, 1),
            "pdf_with_evidence": len(used),
            "pdf_never_evidence": len(never),
            "pdf_never_evidence_mb": round(sum(p.stat().st_size for p in never) / 1048576, 1),
        },
        "checks": checks,
        "out_dir": out_dir,
    }


def render(result: dict) -> str:
    lines = []
    cov = result["coverage"]
    lines.append("## 本轮覆盖率（coverage.json）")
    keys = [
        "candidate_total", "after_dedup", "fulltext_attempted", "fulltext_success",
        "located", "judged", "positive", "background_negative", "no_fulltext",
        "cited_but_no_context", "pdf_mismatch", "fulltext_cache_hits",
    ]
    lines.append("  ".join(f"{k}={cov.get(k)}" for k in keys if k in cov))
    lines.append("")
    lines.append("## 每篇代表作")
    lines.append("| 代表作 | 候选 | 本轮尝试 | 拿到全文 | 有证据 | 实质(方法/数据/对比/否定) | 背景 | 存疑 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for stat in result["per_target"].values():
        lines.append(
            "| {t} | {c} | {a} | {f} | {w} | {s} | {b} | {u} |".format(
                t=stat["title"][:40], c=stat["candidates"], a=stat["attempted"],
                f=stat["fulltext"], w=stat["with_evidence"], s=stat["substantive"],
                b=stat["background"], u=stat["unclear"],
            )
        )
    lib = result["library"]
    lines.append("")
    lines.append("## 全文库")
    lines.append(
        f"PDF {lib['pdf_total']} 个 / {lib['pdf_mb']} MB；其中 {lib['pdf_with_evidence']} 个在某一轮产出过证据，"
        f"{lib['pdf_never_evidence']} 个（{lib['pdf_never_evidence_mb']} MB）从未产出证据"
    )
    status = Counter(r["status"] or "未尝试" for r in result["rows"])
    lines.append("本轮状态分布：" + "，".join(f"{k} {v}" for k, v in status.most_common()))
    if result["checks"]:
        lines.append("")
        lines.append("## 抽样内容核对")
        for row in result["checks"]:
            lines.append(f"- {row['title'][:60]} …\n  {row['check']}")
    lines.append("")
    lines.append(f"明细：{result['out_dir'] / 'audit.csv'}")
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--fulltext", default="data/fulltext")
    ap.add_argument("--verify", type=int, default=0, help="抽多少篇做正文核对（0 = 不核对）")
    args = ap.parse_args()
    run = (ROOT / args.run).resolve() if not Path(args.run).is_absolute() else Path(args.run)
    result = audit(run, (ROOT / args.fulltext).resolve(), args.verify)
    print(render(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
