"""从 ACL Wiki 抓取 Fellow 的所属机构，补进注册表。

为什么需要：ACL 名单原本只有姓名 + 当选年份，没有机构。同名极多（Min Zhang、
Yue Zhang 都是重灾区），没有机构就无法判断引用文献里的那个人是不是名单上的那个人。
本轮已实证：ACL Fellow 2024 的 Min Zhang 在哈工大（深圳），而引用文献里的 Min Zhang
在苏州大学——只按姓名匹配就会把两位不同的人并成一位。

来源：https://aclweb.org/aclwiki/ACL_Fellows （HTML 结构为
`<h2 id="2024_Fellows">` 分节，节内 `<li>姓名<ul><li>机构</li><li>当选理由</li>`）
"""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "examples" / "identity" / "titles_registry_production.json"
URL = "https://aclweb.org/aclwiki/ACL_Fellows"


def fetch() -> str:
    req = urllib.request.Request(URL, headers={"User-Agent": "Mozilla/5.0 citation-agent/0.1"})
    return urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")


def parse(html: str) -> dict[tuple[str, str], str]:
    """返回 {(姓名, 年份): 机构}。

    年份锚点在 `<span class="mw-headline" id="2024_Fellows">` 上，不在 h2 上，
    直接按 id 出现位置切片，避免依赖具体标签嵌套。
    """
    table: dict[tuple[str, str], str] = {}
    anchors = [(m.group(1), m.start()) for m in re.finditer(r'id="(\d{4})_Fellows"', html)]
    for index, (year, start) in enumerate(anchors):
        end = anchors[index + 1][1] if index + 1 < len(anchors) else len(html)
        body = html[start:end]
        for match in re.finditer(r"<li>\s*([^<\n]+?)\s*<ul>\s*<li>\s*([^<]+?)\s*</li>", body):
            name = " ".join(match.group(1).split())
            affiliation = " ".join(match.group(2).split())
            if name and affiliation and not affiliation.lower().startswith("for "):
                table[(name, year)] = affiliation
    return table


def main() -> int:
    table = parse(fetch())
    print(f"解析到 {len(table)} 条（姓名, 年份）→ 机构")

    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    updated = 0
    for record in registry["people"]:
        if record.get("source") != "acl-fellows":
            continue
        year = ""
        match = re.search(r"(\d{4})", str(record.get("title", "")))
        if match:
            year = match.group(1)
        for name in record.get("names", []):
            key = (" ".join(str(name).split()), year)
            if key in table:
                record["affiliation_at_election"] = table[key]
                updated += 1
                break

    # 个别年份表里可能缺条目，兜底按姓名唯一匹配
    names_index: dict[str, str] = {}
    for (name, _year), affiliation in table.items():
        names_index.setdefault(name, affiliation)
    fallback = 0
    for record in registry["people"]:
        if record.get("source") != "acl-fellows" or record.get("affiliation_at_election"):
            continue
        for name in record.get("names", []):
            if name in names_index:
                record["affiliation_at_election"] = names_index[name]
                fallback += 1
                break

    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"按年份精确补入 {updated} 条，按姓名兜底补入 {fallback} 条")
    missing = [
        (r["names"][0], r["title"])
        for r in registry["people"]
        if r.get("source") == "acl-fellows" and not r.get("affiliation_at_election")
    ]
    print(f"仍未补到机构：{len(missing)} 条")
    for name, title in missing[:10]:
        print("   ", name, title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())