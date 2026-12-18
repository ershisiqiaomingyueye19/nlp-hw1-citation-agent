"""数据源开关：把"这一轮用哪些源"变成配置项，而不是散落在代码里的 if。

为什么要有这一层：项目现在会碰 7 个外部源（OpenAlex、Semantic Scholar、Crossref、
ORCID、DBLP、OpenCitations，加上新接入的 Clarivate Web of Science）。它们的配额、
稳定性、订阅条件都不一样——某天 OpenAlex 配额耗尽、或某个机构没有 WoS 订阅时，
用户应该能"关掉这个源、用剩下的源继续跑"，而不是改代码。

约定：
- 默认全开（Clarivate 除外：需要机构订阅密钥，且默认不联网，见 `DEFAULT_POLICY`）。
- 关掉的源不只是"少查一次"：候选池、施引枚举、身份核验该源的分支都不再发生请求，
  报告里会写明哪些源被关掉了（run_meta 的 `sources` 字段）。
- 只关掉"取数"，不影响判定与打分口径；关源后的证据当然会和全开时不同，
  这不是"结果变差"，是用户自己选的取数范围，报告会如实标注。
"""

from __future__ import annotations

import os
from typing import Any

# key 与配置里 `sources.<key>.enabled` 对应；顺序即设置页的展示顺序。
SOURCES: tuple[dict[str, Any], ...] = (
    {
        "key": "openalex",
        "label": "OpenAlex",
        "role": "作者档案、作品列表、被引数与施引枚举",
        "env": ("OPENALEX_API_KEY", "OPENALEX_MAILTO"),
        "default": True,
        "note": "免费池按出口 IP 共享，配额耗尽会 429；配了 key 更稳",
    },
    {
        "key": "semantic_scholar",
        "label": "Semantic Scholar",
        "role": "作品列表、施引文献与引用片段/意图",
        "env": ("S2_API_KEY",),
        "default": True,
        "note": "引用片段与 isInfluential 只有这个源给；无 key 时 1 RPS 且易 429",
    },
    {
        "key": "crossref",
        "label": "Crossref",
        "role": "按 ORCID 反查作品列表、同名核对",
        "env": ("CONTACT_EMAIL",),
        "default": True,
        "note": "登记元数据，没有被引数；用作独立题名/DOI 对照",
    },
    {
        "key": "orcid",
        "label": "ORCID",
        "role": "学者自维护的作品列表、身份锚点",
        "env": (),
        "default": True,
        "note": "公共接口，无需密钥；只有填了 ORCID 才用得上",
    },
    {
        "key": "dblp",
        "label": "DBLP",
        "role": "计算机领域作品列表校验（排除 CoRR 重复收录）",
        "env": (),
        "default": True,
        "note": "只在配置里给了 dblp_pid 时才会请求",
    },
    {
        "key": "opencitations",
        "label": "OpenCitations",
        "role": "施引关系召回对照（只用于记录覆盖率，不参与证据）",
        "env": (),
        "default": True,
        "note": "免费接口，偶尔超时；关掉不影响证据链",
    },
    {
        "key": "clarivate",
        "label": "Clarivate Web of Science",
        "role": "订阅端点的元数据与被引数（可选补充源）",
        "env": ("CLARIVATE_API_KEY",),
        "default": False,
        "note": "需要机构订阅密钥；未配置时程序会跳过并记录原因，不影响其余源",
    },
)

SOURCE_KEYS: tuple[str, ...] = tuple(item["key"] for item in SOURCES)

# 源标签 → 中文名，报告与设置页共用，避免两处各写一套
SOURCE_LABELS: dict[str, str] = {item["key"]: item["label"] for item in SOURCES}


def _declared(config: Any, key: str) -> Any:
    """从 Config 对象或普通 dict 里读 `sources.<key>.enabled`，读不到返回 None。"""
    if config is None:
        return None
    if isinstance(config, dict):
        row = (config.get("sources") or {}).get(key) or {}
        return row.get("enabled", config.get(f"sources.{key}.enabled"))
    return config.get(f"sources.{key}.enabled", None)


def default_policy() -> dict[str, bool]:
    return {item["key"]: bool(item["default"]) for item in SOURCES}


def source_policy(config: Any = None) -> dict[str, bool]:
    """当前生效的源开关：配置里显式给了就用配置，没给用默认（Clarivate 默认关）。"""
    policy = default_policy()
    for key in SOURCE_KEYS:
        value = _declared(config, key)
        if value is not None:
            policy[key] = bool(value)
    return policy


def policy_from_options(options: dict[str, Any] | None) -> dict[str, bool]:
    """采集函数拿到的往往是 `config["collection"]` 子字典，策略由调用方塞进 `_sources`。"""
    if isinstance(options, dict) and isinstance(options.get("_sources"), dict):
        return {key: bool(options["_sources"].get(key, on)) for key, on in default_policy().items()}
    return default_policy()


def is_enabled(policy: dict[str, bool] | None, key: str) -> bool:
    if not policy:
        return True
    return bool(policy.get(key, True))


def ranking_sources(policy: dict[str, bool] | None) -> tuple[str, ...]:
    """参与分库打分的计数源，WoS 仅作补充元数据。"""
    return tuple(
        src for src, key in (("OA", "openalex"), ("S2", "semantic_scholar"))
        if is_enabled(policy, key)
    )


def key_present(key: str) -> bool:
    """设置页用：这个源需要的密钥/联系邮箱是否已配置（只判断有没有，不显示值）。"""
    item = next((row for row in SOURCES if row["key"] == key), None)
    if not item or not item["env"]:
        return True
    return any(os.environ.get(name) for name in item["env"])


def describe(config: Any = None) -> list[dict[str, Any]]:
    """给设置页与报告用的一份清单：每个源的开关、是否具备凭据、用途与说明。"""
    policy = source_policy(config)
    rows = []
    for item in SOURCES:
        rows.append(
            {
                "key": item["key"],
                "label": item["label"],
                "role": item["role"],
                "note": item["note"],
                "env": list(item["env"]),
                "key_present": key_present(item["key"]),
                "default": item["default"],
                "enabled": policy[item["key"]],
            }
        )
    return rows


def disabled(policy: dict[str, bool]) -> list[str]:
    return [SOURCE_LABELS[key] for key in SOURCE_KEYS if not policy.get(key, True)]
