"""解析 IEEE 官方 Fellow Class 公告 PDF，生成可并入注册表的 JSON。

PDF 版式固定：每人是四行 —— 姓名 / 单位 / 地点 / "for contributions ..."（citation 可能折行）。
页眉页脚形如 "12 | IEEE Fellow Class of 2027 | ieee.org/fellows"，先剔除。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "examples" / "identity" / "raw"
OUT = ROOT / "examples" / "identity"

HEADER = re.compile(r"^\d+\s*\|\s*IEEE Fellow", re.I)
FOOTER = re.compile(r"ieee\.org/fellows", re.I)
PARTICLES = {"de", "van", "von", "der", "den", "da", "du", "di", "la", "le", "del", "bin", "al"}


def looks_like_name(line: str) -> bool:
    tokens = line.replace("’", "'").split()
    if not 2 <= len(tokens) <= 6:
        return False
    if line.lower().startswith("for "):
        return False
    for tok in tokens:
        bare = tok.strip(".,")
        if bare.lower() in PARTICLES:
            continue
        head = bare[:1]
        if not head.isupper():  # isupper 兼容 É/Ø 这类带重音的大写首字母
            return False
        if not re.fullmatch(r"[^\W\d_][\w'’\-\.]*", bare, flags=re.UNICODE):
            return False
    return True


def name_variants(name: str) -> list[str]:
    """姓名别名：原名、去中间名缩写、连字符与空格互换。

    IEEE 公告写全名（Ahmed A Al-Durra），引用文献的署名常省略中间名（Ahmed Al-Durra）；
    不多给几个键，名单命中率会被中间名缩写压到很低。同名风险由机构比对兜底。
    """
    variants = [name]
    tokens = name.split()
    stripped = [t for t in tokens if len(t.strip(".")) > 1 or t.lower() in PARTICLES]
    if stripped and stripped != tokens:
        variants.append(" ".join(stripped))
    for base in list(variants):
        if "-" in base:
            variants.append(base.replace("-", " "))
        if " " in base:
            variants.append(base.replace(" ", "-"))
    seen: set[str] = set()
    unique = []
    for item in variants:
        if item and item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def parse_pdf(path: Path, year: int) -> list[dict]:
    lines: list[str] = []
    for page in PdfReader(str(path)).pages:
        for raw in (page.extract_text() or "").splitlines():
            text = re.sub(r"\s+", " ", raw).strip()
            if not text or HEADER.match(text) or FOOTER.search(text):
                continue
            lines.append(text)

    # 以 citation 行（"for ..."）为锚，往前推 3 行即姓名（单位折行时是 4 行）。
    # 姓名行反而不适合当锚：地点行"València, Spain"、单位行"Universitat Politècnica
    # de València"同样满足大写词组形态，容易把块边界切错。
    people: list[dict] = []
    miss: list[str] = []
    for idx, text in enumerate(lines):
        if not text.lower().startswith("for "):
            continue
        entry = None
        for back in (3, 4):
            at = idx - back
            if at < 0:
                continue
            name = lines[at]
            affil = lines[at + 1]
            location = lines[idx - 1]
            if not looks_like_name(name) or len(affil) < 3:
                continue
            if affil.lower().startswith("for ") or name.lower().startswith("for "):
                continue
            entry = (name, affil, location)
            break
        if entry is None:
            miss.append(text[:60])
            continue
        people.append(
            {
                "names": name_variants(entry[0]),
                "title": f"IEEE Fellow {year}",
                "source": "ieee-fellows",
                "url": "https://ieee.org/fellows",
                "affiliation_at_election": entry[1],
                "location_at_election": entry[2],
                "citation": text,
                "elected_year": year,
            }
        )
    if miss:
        print(f"  未解析 citation {len(miss)} 条，例：{miss[:3]}")

    # 姓名去重（同一页重复出现时保留首条）
    seen: set[str] = set()
    unique = []
    for person in people:
        key = person["names"][0]
        if key in seen:
            continue
        seen.add(key)
        unique.append(person)
    return unique


def main() -> None:
    for pdf in sorted(RAW.glob("ieee_fellow_*.pdf")):
        year = int(re.search(r"(\d{4})", pdf.stem).group(1))
        people = parse_pdf(pdf, year)
        target = OUT / f"ieee_fellows_{year}.json"
        target.write_text(json.dumps(people, ensure_ascii=False, indent=2), encoding="utf-8")
        sample = ", ".join(p["names"][0] for p in people[:5])
        print(f"{pdf.name}: {len(people)} 人 → {target.name}（{sample} …）")


if __name__ == "__main__":
    main()