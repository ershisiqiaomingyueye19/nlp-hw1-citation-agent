"""从一次真实运行的证据上下文里抽取待标注候选（只取原文，不取模型标签）。

用法:
    python tools/expand_gold_pool.py --run outputs/live_1218_network_verify \
        --gold examples/eval/gold_pdf_contexts.jsonl \
        --out examples/eval/expand/candidates_round2.jsonl --n 54

输出字段: id / source_id / page / section_title / context / sentence
故意不含任何 object/function/stance，避免沿用被测模型的判断。
"""
from __future__ import annotations

import argparse
import json
import random
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[])")


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def alpha_ratio(text: str) -> float:
    if not text:
        return 0.0
    letters = sum(ch.isalpha() or ch.isspace() for ch in text)
    return letters / len(text)


def pick_sentence(context: str, quote: str) -> str | None:
    """取包含引文的最小完整句；找不到返回 None。"""
    if not quote:
        return None
    sentences = [s.strip() for s in SPLIT.split(context)]
    for sent in sentences:
        if norm(quote)[:40] and norm(quote)[:40] in norm(sent):
            return sent
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", default="outputs/live_1218_network_verify")
    ap.add_argument("--gold", default="examples/eval/gold_pdf_contexts.jsonl")
    ap.add_argument("--out", default="examples/eval/expand/candidates_round2.jsonl")
    ap.add_argument("--n", type=int, default=54)
    ap.add_argument("--seed", type=int, default=20261218)
    args = ap.parse_args()

    gold_path = (ROOT / args.gold) if not Path(args.gold).is_absolute() else Path(args.gold)
    seen = set()
    for line in gold_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        seen.add(norm(row["sentence"]))

    payload = json.loads(Path(ROOT / args.run, "evidence.json").read_text(encoding="utf-8"))
    items = payload["items"] if isinstance(payload, dict) else payload

    # 目标论文的名字线索：只有句子里能认出“指的是哪篇”时，标注才可判定
    reps = json.loads(Path(ROOT / args.run, "representatives.json").read_text(encoding="utf-8"))
    reps = reps["items"] if isinstance(reps, dict) else reps
    hints: dict[str, tuple[list[str], list[str]]] = {}
    for rep in reps:
        paper = rep.get("paper") or {}
        authors = paper.get("authors") or []
        surname = authors[0].split()[-1] if authors else ""
        title = paper.get("title") or ""
        aliases = [
            tok.strip(":,.;()")
            for tok in title.split()
            if len(tok.strip(":,.;()")) >= 4 and any(c.isupper() for c in tok.strip(":,.;()")[1:])
        ]
        hints[paper.get("paper_id", "")] = ([surname] if surname else [], aliases)

    def mentions_target(sentence: str, target_id: str) -> bool:
        surnames, aliases = hints.get(target_id, ([], []))
        low = sentence.lower()
        if any(a.lower() in low for a in aliases):
            return True
        return any(f"{s.lower()} et al" in low or f"({s.lower()}," in low for s in surnames)

    pool, used = [], set()
    for it in items:
        ctx = (it.get("context") or "").strip()
        sent = pick_sentence(ctx, it.get("quote") or "")
        if not sent or not (150 <= len(ctx) <= 1500):
            continue
        if not (40 <= len(sent) <= 400):
            continue
        if alpha_ratio(ctx) < 0.80:
            continue
        if not mentions_target(sent, it.get("target_paper_id", "")):
            continue
        if len(re.findall(r"\d+\.\d+", sent)) >= 3:  # 表格串行
            continue
        if not sent[:1].isupper():  # 跨页/跨栏断句
            continue
        if not sent.rstrip().endswith((".", ":", ";")):
            continue
        if len(re.findall(r"\[\d+[,\d]*\]|\([A-Z][A-Za-z\- ]+,\s*\d{4}", sent)) > 3:  # 多处并列引用
            continue
        key = norm(sent)
        if key in seen or key in used:
            continue
        used.add(key)
        loc = it.get("location") or {}
        pool.append(
            {
                "source_id": it.get("source_id", ""),
                "target_paper_id": it.get("target_paper_id", ""),
                "page": loc.get("page", 0),
                "section_title": loc.get("section_title", "") or "",
                "context": ctx,
                "sentence": sent,
            }
        )

    rng = random.Random(args.seed)
    sample = rng.sample(pool, min(args.n, len(pool)))
    sample.sort(key=lambda r: (str(r["source_id"]), r["page"]))
    out = Path(ROOT / args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8") as fh:
        for idx, row in enumerate(sample, start=1):
            fh.write(json.dumps({"id": f"W{idx:03d}", **row}, ensure_ascii=False) + "\n")
    print(f"pool={len(pool)} sampled={len(sample)} -> {out}")


if __name__ == "__main__":
    main()
