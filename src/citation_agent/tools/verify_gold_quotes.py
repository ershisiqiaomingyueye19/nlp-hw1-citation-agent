"""逐字回查 gold 引用语境：把标注里的 sentence/context 与 PDF 同一页原文比对。

作业要求“每项判断可经证据编号回查到原文片段与大致位置”，本脚本回答三个问题：
1. 标注的句子是否真的出现在声明的物理页码上；
2. 若不能逐字命中，差异是否只来自 PDF 换行断字（sketch-\\nbased）或全角引号；
3. 哪些条目连上下文都找不到，属于必须修掉的错标。

用法：
    python -m citation_agent.tools.verify_gold_quotes
    python -m citation_agent.tools.verify_gold_quotes --fulltext /path/to/pdfs
输出：
    examples/eval/gold_quote_check.json

注意 PDF 目录：标注表 `gold_pdf_contexts.meta.json` 的 `file` 是可读文件名
（如 `lgesql_02_av-sql-....pdf`），运行时缓存 `data/fulltext/` 按来源哈希命名，
两者不能直接对上。若 `examples/manual/fulltext` 不存在，本脚本会明确报错退出，
而不是给出一份全是 `pdf_error` 的空结论。
"""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from pathlib import Path

from pypdf import PdfReader

from ..paths import PROJECT_ROOT

ROOT = PROJECT_ROOT
GOLD = ROOT / "examples" / "eval" / "gold_pdf_contexts.jsonl"
META = ROOT / "examples" / "eval" / "gold_pdf_contexts.meta.json"
FULLTEXT = ROOT / "examples" / "manual" / "fulltext"
OUT = ROOT / "examples" / "eval" / "gold_quote_check.json"


def _basic(text: str) -> str:
    """只折叠空白，保留原字符——最低限度的逐字比对。"""
    return re.sub(r"\s+", " ", text).strip()


def _dehyphen(text: str) -> str:
    """还原 PDF 排版造成的跨行断字。

    `sketch-\\nbased`、`Cat- SQL`、`Chem- LLM` 都要还原成 `sketchbased` / `CatSQL` / `ChemLLM`：
    PDF 的文本层在换行处会保留连字符和一个空格，后接的字母大小写都有。
    """
    text = re.sub(r"(?<=[A-Za-z])-[ \t]*\r?\n[ \t]*(?=[A-Za-z])", "", text)
    text = re.sub(r"(?<=[A-Za-z])-[ \t]+(?=[A-Za-z])", "", text)
    return _basic(text)


def _loose(text: str) -> str:
    """最宽松：去连字符、统一全角/弯引号、去所有空白，仅用于判断是否“同一句话”。"""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"[\s\-‐‑–—]+", "", text)
    return text.lower()


def _page_texts(path: Path) -> list[str]:
    reader = PdfReader(str(path))
    return [page.extract_text() or "" for page in reader.pages]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="逐字回查 gold 引用语境是否在所声明页面上")
    parser.add_argument("--gold", default=str(GOLD), help="标注 jsonl（默认 examples/eval/gold_pdf_contexts.jsonl）")
    parser.add_argument("--meta", default=str(META), help="标注元信息（默认 examples/eval/gold_pdf_contexts.meta.json）")
    parser.add_argument("--fulltext", default=str(FULLTEXT), help="PDF 目录，按 meta 的 file 字段直接取名")
    parser.add_argument("--out", default=str(OUT), help="结果 json 落盘位置")
    args = parser.parse_args(argv)

    gold_path, meta_path = Path(args.gold), Path(args.meta)
    fulltext, out_path = Path(args.fulltext), Path(args.out)
    if not gold_path.exists() or not meta_path.exists():
        print(f"[FAIL] 标注文件缺失：{gold_path} / {meta_path}")
        return 2
    if not fulltext.is_dir():
        print(f"[FAIL] PDF 目录不存在：{fulltext}")
        print("       meta 里的 file 是可读文件名，data/fulltext 里是按哈希命名的缓存，两者名字不同；")
        print("       请先把对应 PDF 按 meta 的 file 名复制到该目录，或用 --fulltext 指向已整理好的目录。")
        return 2

    gold = [json.loads(line) for line in gold_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    meta = {item["id"]: item for item in json.loads(meta_path.read_text(encoding="utf-8"))}

    cache: dict[str, list[str]] = {}
    rows: list[dict[str, object]] = []
    for item in gold:
        gid = item["id"]
        info = meta[gid]
        fname = info["file"]
        page = int(item["page"])
        if fname not in cache:
            path = fulltext / fname
            try:
                cache[fname] = _page_texts(path)
            except Exception as exc:  # 截断 PDF 在这里也会暴露
                rows.append({"id": gid, "file": fname, "page": page, "level": "pdf_error", "detail": str(exc)[:120]})
                continue
        pages = cache[fname]

        sentence = item["sentence"]
        context = item["context"]
        level = "miss"
        detail = ""
        found_page = 0
        for offset in (0, -1, 1):
            idx = page - 1 + offset
            if not (0 <= idx < len(pages)):
                continue
            raw = pages[idx]
            if _basic(sentence) in _basic(raw):
                level, found_page = "exact", idx + 1
                break
            if _dehyphen(sentence) in _dehyphen(raw):
                level, found_page = "dehyphen", idx + 1
                break
            if _loose(context)[:80] and _loose(context)[:80] in _loose(raw):
                level, found_page = "context_only", idx + 1
                detail = "句子未命中，但上下文前 80 字可定位"
                break

        if level == "miss":
            # 全篇找一次，判断是页码标错还是整条标注有问题
            for idx, raw in enumerate(pages):
                if _dehyphen(sentence) in _dehyphen(raw):
                    level, found_page = "wrong_page", idx + 1
                    detail = f"标注页 {page}，实际在第 {found_page} 页"
                    break

        rows.append(
            {
                "id": gid,
                "file": fname,
                "page": page,
                "page_found": found_page,
                "level": level,
                "detail": detail,
                "category": item.get("category", ""),
            }
        )

    out_path.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")

    counts: dict[str, int] = {}
    for row in rows:
        counts[str(row["level"])] = counts.get(str(row["level"]), 0) + 1
    print("总计", len(rows), "条")
    for key, value in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {key:14s} {value}")
    print("\n非 exact 明细：")
    for row in rows:
        if row["level"] != "exact":
            print(f"  {row['id']} p{row['page']} -> {row['level']} {row.get('detail','')} ({row['file']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())