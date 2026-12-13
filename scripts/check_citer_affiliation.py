"""核对"引用文献里的作者"与"名单里同名的人"是否为同一人。

为什么必须做：ACL/AAAI 名单里同名极多（Min Zhang、Yue Zhang、Wei Wang 都是重灾区），
只按姓名全等就写"ACL Fellow 引用"等于把同名当同一人。

做法：
1. 从引用文献 PDF 首页抽出作者单位块（第一页顶部，含邮箱域名）；
2. 与名单自带的机构（AAAI 名单有 affiliation_at_election）比对；
3. 无机构字段的（ACL 名单），只输出候选机构与证据片段，人工确认，不自动判定。

输出：examples/manual/citlist/citer_affiliation_check.csv
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CITLIST = ROOT / "examples" / "manual" / "citlist"
FULLTEXT = ROOT / "examples" / "manual" / "fulltext"
NOTABLE = CITLIST / "notable_citers.csv"
DOWNLOADS = CITLIST / "downloads.csv"
REGISTRY = ROOT / "examples" / "identity" / "titles_registry_production.json"
OVERRIDES = CITLIST / "affiliation_overrides.csv"
OUT = CITLIST / "citer_affiliation_check.csv"

# 常见机构名 → 归一化词根，用于比对 PDF 首页文本
KEYWORDS = {
    "university of north carolina at chapel hill": ["north carolina at chapel hill", "unc chapel hill"],
    "washington university": ["washington university in st. louis", "wustl"],
    "university of illinois at urbana/champaign": ["illinois at urbana", "uiuc"],
    "soochow university": ["soochow university", "suda.edu.cn"],
    "university of waterloo": ["university of waterloo", "uwaterloo"],
    "shanghai jiao tong university": ["shanghai jiao tong university", "sjtu"],
    "tsinghua university": ["tsinghua university", "tsinghua.edu.cn"],
    "peking university": ["peking university", "pku.edu.cn"],
    "baidu": ["baidu"],
    "microsoft research": ["microsoft research", "microsoft"],
    "langboat": ["langboat"],
    "langboat ltd.": ["langboat"],
    "tianjin university": ["tianjin university", "tju.edu.cn"],
    "xidian university": ["xidian university", "xidian.edu.cn"],
    "oracle ai": ["oracle"],
    "chinese university of hong kong": ["chinese university of hong kong", "cuhk"],
    "huawei": ["huawei"],
    "xiaomi": ["xiaomi"],
    "westlake university": ["westlake university"],
}


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).lower()


def _first_page(sid: str, files: dict[tuple[str, str], str]) -> str:
    rep, idx = sid.split("-")
    path = files.get((rep, str(int(idx))))
    if not path:
        return ""
    try:
        return _norm(PdfReader(path).pages[0].extract_text() or "")
    except Exception:
        return ""


def main() -> int:
    files: dict[tuple[str, str], str] = {}
    for row in csv.DictReader(DOWNLOADS.open(encoding="utf-8-sig")):
        name = row.get("file", "")
        if name:
            files[(row["rep"], str(int(row["idx"])))] = str(FULLTEXT / name)

    registry: dict[str, list[dict]] = {}
    for record in json.loads(REGISTRY.read_text(encoding="utf-8"))["people"]:
        for alias in record.get("names", []):
            registry.setdefault(" ".join(str(alias).lower().split()), []).append(record)

    notable = list(csv.DictReader(NOTABLE.open(encoding="utf-8-sig")))
    # 人工判定表优先：自动比对只看当选时机构，换单位/双聘会误判
    overrides: dict[str, dict[str, str]] = {}
    if OVERRIDES.exists():
        for row in csv.DictReader(OVERRIDES.open(encoding="utf-8-sig")):
            key = " ".join(str(row.get("citer", "")).lower().split())
            if key:
                overrides[key] = row
    out: list[dict] = []
    for row in notable:
        sid = f"{row['rep']}-{row['idx']}"
        page = _first_page(sid, files)
        entries = registry.get(" ".join(row["citer"].lower().split()), [])
        declared = next((e.get("affiliation_at_election", "") for e in entries if e.get("affiliation_at_election")), "")
        verdict, detail = "name_only", ""
        if declared:
            needles = KEYWORDS.get(declared.lower(), [declared.lower()])
            hit = next((n for n in needles if n in page), "")
            if hit:
                verdict, detail = "confirmed_by_affiliation", f"PDF 首页出现「{hit}」，与名单机构「{declared}」一致"
            else:
                verdict, detail = "affiliation_conflict", f"名单机构「{declared}」未在 PDF 首页出现，需人工核"
        else:
            # 无机构字段：抽取首页里出现的已知机构名，供人工判断
            found = [canonical for canonical, needles in KEYWORDS.items() if any(n in page for n in needles)]
            detail = "PDF 首页机构：" + ("、".join(found) if found else "未识别")
        manual = overrides.get(" ".join(row["citer"].lower().split()))
        if manual:
            verdict = f"manual_{manual['verdict']}"
            detail = f"人工结案（{manual.get('evidence_url', '')}）：{manual.get('evidence', '')}"[:200]
        out.append(
            {
                "source_id": sid,
                "paper": row["title"][:70],
                "citer": row["citer"],
                "declared_title": row["title_hit"],
                "position": row["position"],
                "declared_affiliation": declared,
                "verdict": verdict,
                "detail": detail,
            }
        )

    with OUT.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(out[0].keys()))
        writer.writeheader()
        writer.writerows(out)

    counts: dict[str, int] = {}
    for row in out:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    print("核对结果：", counts)
    for row in out:
        print(f"  {row['source_id']:<12} {row['citer']:<14} {row['verdict']:<24} {row['detail'][:80]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())