"""把新增头衔名单并入生产注册表。

规则：
- 只增不删；同一来源整体替换（避免重复运行产生重复记录）；
- 记录保留 url，报告里的"身份核验依据"要能点开回查；
- 合并后打印来源分布与姓名键数量，便于核对是否被意外覆盖。
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = ROOT / "examples" / "identity"
REGISTRY = IDENTITY / "titles_registry_production.json"

# 来源文件（支持通配）→ 记录的 source 字段
SOURCES = {
    "nobel_laureates.json": "nobel",
    "ieee_fellows_*.json": "ieee-fellows",
}


def _norm(name: str) -> str:
    return " ".join(name.lower().split())


def main() -> int:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    people: list[dict] = registry["people"]

    added: dict[str, int] = {}
    for pattern, source in SOURCES.items():
        files = sorted(IDENTITY.glob(pattern))
        if not files:
            print(f"跳过（文件不存在）：{pattern}")
            continue
        incoming: list[dict] = []
        for path in files:
            incoming.extend(json.loads(path.read_text(encoding="utf-8")))
        people = [p for p in people if p.get("source") != source]
        people.extend(incoming)
        added[source] = len(incoming)

    # 同名同头衔去重：必须连 url 一起比。中科院院士里有两位“郭雷”同名同年当选，
    # 只按 (姓名, 头衔) 去重会把其中一个真院士删掉。
    seen: set[tuple[str, str, str]] = set()
    deduped: list[dict] = []
    for record in people:
        key = (
            _norm(str(record.get("names", [""])[0])),
            str(record.get("title", "")),
            str(record.get("url", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        deduped.append(record)

    registry["people"] = deduped
    REGISTRY.write_text(json.dumps(registry, ensure_ascii=False, indent=1), encoding="utf-8")

    keys = {_norm(str(n)) for record in deduped for n in record.get("names", [])}
    print(f"并入：{added}")
    print(f"总记录 {len(deduped)} 条，姓名键 {len(keys)} 个")
    print("来源分布：", dict(Counter(p.get("source") for p in deduped)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())