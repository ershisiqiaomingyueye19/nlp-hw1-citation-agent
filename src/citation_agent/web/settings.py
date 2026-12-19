"""网页设置：数据源开关与取数口径的持久化。

为什么单独一份 JSON 而不是改 yaml：`configs/*.yaml` 是"这次跑哪个学者"的正式配置，
会被提交、会被报告引用；设置页存的是"这台机器默认用哪些源、默认怎么取数"，
属于本地偏好，不该跟着仓库走，也不该在换学者时被覆盖。

存放位置：`data/ui_settings.json`——普通文件，清理、备份、看内容都跟别的一样，
不进 git（`data/` 下的缓存与全文本来也不进）。

取值口径：
1. 设置页没写→用各源自己的默认（Clarivate 默认关）；
2. 设置页写了→以设置页为准；
3. 单次运行的命令行 `--enable-source/--disable-source` 仍可再覆盖（命令行 > 设置页）。
"""

from __future__ import annotations

import json
from typing import Any

from ..ingestion.sources import SOURCE_KEYS, default_policy, key_present
from . import state

CACHE_MODES = ("network", "prefer-cache", "cache-only", "off")
LLM_MODES = ("auto", "live", "cache-only")
# 运行录像：off 不录，render 按进度重绘，screen 抓主屏（抓不到自动退回 render）
RECORD_MODES = ("off", "render", "window", "screen")

# 面板与设置页共用同一套叫法，避免两处文案各说各的
CACHE_LABEL = {
    "network": "联网优先",
    "prefer-cache": "缓存优先",
    "cache-only": "仅用缓存",
    "off": "纯联网",
}
LLM_LABEL = {"auto": "命中缓存就用", "live": "每轮真调模型", "cache-only": "只用缓存"}
RECORD_LABEL = {"off": "不录", "render": "按进度重绘", "window": "录看板窗口", "screen": "抓主屏"}


def settings_path():
    return state.DATA_ROOT / "ui_settings.json"


def default_settings() -> dict[str, Any]:
    return {
        "sources": default_policy(),
        # 默认口径：联网优先，失败才用缓存兜底；判定命中缓存就用。
        "cache_mode": "network",
        # 两段独立口径：留空 = 跟随 cache_mode。拆开是因为「查作者是谁」和
        # 「把论文全文拉下来」是两种完全不同的代价，混在一个开关里没法单独省钱。
        "cache_mode_profile": "",
        "cache_mode_fulltext": "",
        # 判定口径：缓存只管搜索 API，模型每条都真调，所以默认 live
        "llm_mode": "live",
        # 默认录看板窗口：录的是网页上真实存在的运行页（进度 + 终端日志），后台抓帧不占桌面
        "record_video": "window",
        # 定长副本：0 表示不另存；填了就多出一份压到该时长的短片，原片保留
        "record_target_seconds": 0.0,
        # 片尾切到本轮结果页再录几秒（只对 window 模式生效）
        "record_result_seconds": 8.0,
        # 片尾把最后一帧停住几秒：只闪一帧，播放时根本看不清结论页
        "record_hold_seconds": 5.0,
        # 画面底部叠 run.log 实时尾部，用来说明这一轮确实在跑
        "record_log_overlay": True,
        # 每篇代表作最多读多少篇施引文献全文；0 = 不限，交给总下载预算与收口规则
        "read_max_per_target": 0,
        # 判定调度（只影响"怎么请求模型"，不改判定规则与打分公式）：
        # 本地预筛选：语境里连目标论文锚点都没有时不调模型，直接记 unclear
        "llm_prefilter": False,
        # 批量判定：同一篇代表作的多条候选合并进一次请求；1 = 逐条
        "llm_batch_size": 1,
    }


def load_settings() -> dict[str, Any]:
    """读设置；文件缺失/损坏时退回默认值，不因为一个坏文件让页面打不开。"""
    data = default_settings()
    path = settings_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return data
    if not isinstance(raw, dict):
        return data
    sources = raw.get("sources")
    if isinstance(sources, dict):
        for key in SOURCE_KEYS:
            if key in sources:
                data["sources"][key] = bool(sources[key])
    if raw.get("cache_mode") in CACHE_MODES:
        data["cache_mode"] = raw["cache_mode"]
    for key in ("cache_mode_profile", "cache_mode_fulltext"):
        if raw.get(key) in CACHE_MODES:
            data[key] = raw[key]
    if raw.get("llm_mode") in LLM_MODES:
        data["llm_mode"] = raw["llm_mode"]
    if raw.get("record_video") in RECORD_MODES:
        data["record_video"] = raw["record_video"]
    target = raw.get("record_target_seconds")
    if isinstance(target, (int, float)) and 0 <= float(target) <= 3600:
        data["record_target_seconds"] = float(target)
    if isinstance(raw.get("record_result_seconds"), (int, float)) and 0 <= float(
        raw["record_result_seconds"]
    ) <= 60:
        data["record_result_seconds"] = float(raw["record_result_seconds"])
    if isinstance(raw.get("record_hold_seconds"), (int, float)) and 0 <= float(
        raw["record_hold_seconds"]
    ) <= 60:
        data["record_hold_seconds"] = float(raw["record_hold_seconds"])
    if isinstance(raw.get("record_log_overlay"), bool):
        data["record_log_overlay"] = raw["record_log_overlay"]
    cap = raw.get("read_max_per_target")
    if isinstance(cap, (int, float)) and 0 <= float(cap) <= 200:
        data["read_max_per_target"] = int(cap)
    if isinstance(raw.get("llm_prefilter"), bool):
        data["llm_prefilter"] = raw["llm_prefilter"]
    batch = raw.get("llm_batch_size")
    if isinstance(batch, (int, float)) and 1 <= int(batch) <= 10:
        data["llm_batch_size"] = int(batch)
    return data


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """校验后落盘，返回实际生效的设置。非法值不静默接受，直接报错。"""
    current = load_settings()
    sources = payload.get("sources")
    if isinstance(sources, dict):
        for key, value in sources.items():
            if key not in SOURCE_KEYS:
                raise ValueError(f"未知数据源：{key}")
            current["sources"][key] = bool(value)
    cache_mode = payload.get("cache_mode")
    if cache_mode not in (None, ""):
        if cache_mode not in CACHE_MODES:
            raise ValueError("取数口径只有四种：network / prefer-cache / cache-only / off")
        current["cache_mode"] = cache_mode
    for key, label in (
        ("cache_mode_profile", "个人信息获取"),
        ("cache_mode_fulltext", "论文全文下载"),
    ):
        value = payload.get(key)
        if value in (None, ""):
            continue
        if value not in CACHE_MODES:
            raise ValueError(f"{label}的口径只有四种：network / prefer-cache / cache-only / off")
        current[key] = value
    llm_mode = payload.get("llm_mode")
    if llm_mode not in (None, ""):
        if llm_mode not in LLM_MODES:
            raise ValueError("判定口径只有两种：auto / cache-only")
        current["llm_mode"] = llm_mode
    record_mode = payload.get("record_video")
    if record_mode not in (None, ""):
        if record_mode not in RECORD_MODES:
            raise ValueError("运行录像只有四种：off / render / window / screen")
        current["record_video"] = record_mode
    target = payload.get("record_target_seconds")
    if target not in (None, ""):
        try:
            seconds = float(target)
        except (TypeError, ValueError):
            raise ValueError("定长副本时长必须是数字（秒）") from None
        if seconds < 0 or seconds > 3600:
            raise ValueError("定长副本时长需在 0 到 3600 秒之间；0 表示不另存")
        current["record_target_seconds"] = seconds
    result = payload.get("record_result_seconds")
    if result not in (None, ""):
        try:
            seconds = float(result)
        except (TypeError, ValueError):
            raise ValueError("片尾结果页时长必须是数字（秒）") from None
        if seconds < 0 or seconds > 60:
            raise ValueError("片尾结果页时长需在 0 到 60 秒之间")
        current["record_result_seconds"] = seconds
    hold = payload.get("record_hold_seconds")
    if hold not in (None, ""):
        try:
            hold_seconds = float(hold)
        except (TypeError, ValueError):
            raise ValueError("片尾定帧秒数必须是数字（秒）") from None
        if hold_seconds < 0 or hold_seconds > 60:
            raise ValueError("片尾定帧秒数需在 0 到 60 秒之间；0 表示不定帧")
        current["record_hold_seconds"] = hold_seconds
    if isinstance(payload.get("record_log_overlay"), bool):
        current["record_log_overlay"] = payload["record_log_overlay"]
    cap = payload.get("read_max_per_target")
    if cap not in (None, ""):
        try:
            cap_value = int(float(cap))
        except (TypeError, ValueError):
            raise ValueError("每篇代表作读全文上限必须是整数篇数") from None
        if cap_value < 0 or cap_value > 200:
            raise ValueError("每篇代表作读全文上限需在 0 到 200 之间；0 表示不限")
        current["read_max_per_target"] = cap_value
    if isinstance(payload.get("llm_prefilter"), bool):
        current["llm_prefilter"] = payload["llm_prefilter"]
    batch = payload.get("llm_batch_size")
    if batch not in (None, ""):
        try:
            batch_value = int(float(batch))
        except (TypeError, ValueError):
            raise ValueError("批量判定条数必须是整数") from None
        if batch_value < 1 or batch_value > 10:
            raise ValueError("批量判定条数需在 1 到 10 之间；1 表示逐条")
        current["llm_batch_size"] = batch_value
    if not any(current["sources"].values()):
        raise ValueError("至少要留一个数据源，否则没有任何取数入口")
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8")
    return current


def source_rows() -> list[dict[str, Any]]:
    """设置页用的行：开关状态 + 是否配了密钥（只判断有没有，不回显值）。"""
    from ..ingestion.sources import describe

    current = load_settings()
    rows = describe(None)  # 用途/说明/env/default 来自代码里的 SOURCES 表
    for row in rows:
        row["enabled"] = bool(current["sources"].get(row["key"], row["default"]))
        row["key_present"] = key_present(row["key"])
    return rows


def command_overrides(settings: dict[str, Any] | None = None) -> list[str]:
    """把设置翻译成命令行参数：只有偏离默认的项才写，日志里一眼能看出差异。"""
    settings = settings or load_settings()
    args: list[str] = []
    for key, enabled in settings["sources"].items():
        wanted = default_policy().get(key, True)
        if enabled != wanted:
            args += ["--enable-source" if enabled else "--disable-source", key]
    return args
