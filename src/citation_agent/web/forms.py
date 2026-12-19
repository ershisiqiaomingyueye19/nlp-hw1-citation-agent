"""启动台表单 → 学者配置 → 命令行参数：把面板输入翻译成一次运行。"""

from __future__ import annotations

import hashlib
import re
import sys
from datetime import datetime
from pathlib import Path

import yaml

from . import settings as ui_settings
from . import state

# ---------------------------------------------------------------- 学者与配置


def _yaml_defaults() -> dict:
    try:
        data = yaml.safe_load(state.DEFAULT_CONFIG.read_text(encoding="utf-8")) or {}
    except OSError:
        return {}
    scholar = data.get("scholar", {}) or {}
    return {
        "name": scholar.get("name", ""),
        "affiliation": scholar.get("affiliation", ""),
        "homepage": scholar.get("homepage", ""),
        "orcid": scholar.get("orcid", ""),
        "year_from": scholar.get("year_from"),
        "year_to": scholar.get("year_to"),
        "name_variants": scholar.get("name_variants", []),
        "focus_terms": (data.get("collection", {}) or {}).get("focus_terms", []),
        "priority_citers": scholar.get("priority_citers", []),
        "highly_cited_h_index": (data.get("identity", {}) or {}).get("highly_cited_h_index", 40),
    }


def _slug(name: str) -> str:
    ascii_part = re.sub(r"[^0-9A-Za-z]+", "_", name).strip("_").lower()
    if ascii_part:
        return ascii_part[:24]
    digest = hashlib.sha1(name.encode("utf-8")).hexdigest()[:8]
    return f"scholar_{digest}"


def _is_default_scholar(payload: dict) -> bool:
    """面板填的身份是否就是模板里那位学者。

    只比"有没有填"会把「填入默认学者」当成换人：那样每次点开始分析都会另起一份
    配置和下载目录，既复用不到已下载的全文，运行记录也会被拆成一堆同义目录。
    这里改成逐字段比对，留给空值算一致，值不同才算换了人。
    """
    base = _yaml_defaults()
    if (payload.get("name") or "").strip() != base.get("name"):
        return False
    org = (payload.get("affiliation") or "").strip()
    if org and org != (base.get("affiliation") or "").strip():
        return False
    home = (payload.get("homepage") or "").strip().rstrip("/")
    if home and home != (base.get("homepage") or "").strip().rstrip("/"):
        return False
    orcid = (payload.get("orcid") or "").strip()
    if orcid and orcid != (base.get("orcid") or "").strip():
        return False
    return True


def _write_scholar_config(payload: dict, slug: str) -> Path:
    """以 chenlu.yaml 为模板复制一份学者配置：保留流水线参数，只改身份与范围。

    不预置任何论文；只把姓名/机构/主页/ORCID/年份/主题词写进 scholar 与 collection。
    换成其他学者时，模板里属于原学者的身份线索（主页、ORCID、署名词形、白名单、
    锚点 DOI/dblp、主题词、会议词表、引用年份）必须清掉，否则会张冠李戴。
    """
    base = _yaml_defaults()
    is_default = payload["name"] == base.get("name")
    data = yaml.safe_load(state.DEFAULT_CONFIG.read_text(encoding="utf-8")) or {}
    scholar = data.setdefault("scholar", {})
    scholar["name"] = payload["name"]

    variants = [str(v).strip() for v in (payload.get("name_variants") or []) if str(v).strip()]
    if is_default:
        scholar["name_variants"] = sorted(
            set(scholar.get("name_variants") or []) | {payload["name"]} | set(variants)
        )
    else:
        # 换人时不继承模板里的英文署名词形；只保留用户给的词形 + 姓名本身
        scholar["name_variants"] = sorted(set(variants) | {payload["name"]})

    # 这三项一律以面板为准（留空就是空），不沿用模板里原学者的值
    scholar["affiliation"] = (payload.get("affiliation") or "").strip()
    scholar["homepage"] = (payload.get("homepage") or "").strip()
    orcid = (payload.get("orcid") or "").strip()
    scholar["orcid"] = orcid
    scholar["collaborators"] = []
    # 可选的重点引用者接口：留空表示不预设名单；填了会参与下载前的声望排序。
    raw_priority = payload.get("priority_citers") or []
    if isinstance(raw_priority, str):
        raw_priority = list(re.split(r"[,，\n;；]+", raw_priority))
    scholar["priority_citers"] = [
        str(name).strip() for name in raw_priority if str(name).strip()
    ]
    if not is_default:
        scholar["whitelist_titles"] = []

    year_from = int(payload.get("year_from") or base.get("year_from") or 2015)
    year_to = int(payload.get("year_to") or base.get("year_to") or datetime.now().year)
    scholar["year_from"] = year_from
    scholar["year_to"] = year_to

    collection = data.setdefault("collection", {})
    focus = [str(t).strip() for t in (payload.get("focus_terms") or []) if str(t).strip()]
    if focus:
        collection["focus_terms"] = focus
    elif not is_default:
        # 模板里的主题词只对原学者所在领域成立；换学科必须清空，否则会把候选全过滤掉
        collection["focus_terms"] = []
    collection["citation_year_from"] = year_from
    collection["citation_year_to"] = year_to
    if not is_default:
        # 会议/期刊词表也是模板作者所在领域的偏好，换人时应交由程序按通用信号排序
        collection["venue_terms"] = []
        collection["anchor_doi"] = ""
        collection["anchor_evidence"] = ""
        collection["dblp_pid"] = ""

    if payload.get("highly_cited_h_index"):
        data.setdefault("identity", {})["highly_cited_h_index"] = int(payload["highly_cited_h_index"])

    data.setdefault("fulltext", {})["download_dir"] = f"data/fulltext/{slug}"
    data.setdefault("report", {})["title"] = f"{payload['name']}代表作引用影响力调研报告"
    state.GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    target = state.GENERATED_DIR / f"{slug}.yaml"
    if target.exists():
        try:
            existing = (yaml.safe_load(target.read_text(encoding="utf-8")) or {}).get("scholar", {})
        except (OSError, yaml.YAMLError):
            existing = {}
        if (existing or {}).get("name") not in {None, "", payload["name"]}:
            # 同名 slug 被另一位学者占用（拼音重名/中文名撞车）：加摘要区分，别互相覆盖
            digest = hashlib.sha1(payload["name"].encode("utf-8")).hexdigest()[:6]
            target = state.GENERATED_DIR / f"{slug}_{digest}.yaml"
    header = (
        f"# 由启动台生成：{payload['name']}\n"
        "# 以 configs/chenlu.yaml 为模板，仅覆盖身份与调查范围；不代表任何预置论文。\n\n"
    )
    target.write_text(header + yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return target


def _build_command(payload: dict) -> tuple[list[str], Path, Path]:
    name = (payload.get("name") or "").strip()
    slug = "chenlu" if _is_default_scholar(payload) else _slug(name)
    stamp = datetime.now().strftime("%m%d-%H%M%S")
    out = state.OUTPUT_ROOT / f"live_{slug}_{stamp}"
    suffix = 2
    while out.exists():  # 同一秒重复提交：加序号，不覆盖上一轮
        out = state.OUTPUT_ROOT / f"live_{slug}_{stamp}-{suffix}"
        suffix += 1
    if _is_default_scholar(payload):
        config = state.DEFAULT_CONFIG
    else:
        config = _write_scholar_config(payload, slug)
    args = [
        sys.executable,
        "-m",
        "citation_agent.cli",
        "run",
        "--config",
        str(config),
        "--corpus",
        "online",
        "--out",
        str(out),
        "--scholar",
        name,
    ]
    for key, flag in (("affiliation", "--affiliation"), ("homepage", "--homepage"), ("orcid", "--orcid")):
        value = str(payload.get(key) or "").strip()
        if value:
            args += [flag, value]
    for variant in payload.get("name_variants") or []:
        text = str(variant).strip()
        if text and text != name:
            args += ["--variant", text]
    for key, flag in (("year_from", "--year-from"), ("year_to", "--year-to")):
        if payload.get(key):
            args += [flag, str(int(payload[key]))]
    if payload.get("repr_mode"):
        args += ["--repr-mode", str(payload["repr_mode"])]
    if payload.get("repr_cut") not in (None, ""):
        # rank 口径传整数名次（命令行里就是 --repr-cut 4，比 4.0 干净；
        # argparse 侧是 type=float，两种写法都能解析）。
        if payload.get("repr_mode") == "rank":
            args += ["--repr-cut", str(int(float(payload["repr_cut"])))]
        else:
            args += ["--repr-cut", str(float(payload["repr_cut"]))]
    if payload.get("stability_threshold") not in (None, ""):
        args += ["--stability-threshold", str(float(payload["stability_threshold"]))]
    settings = ui_settings.load_settings()
    cache_mode = str(payload.get("cache_mode") or "").strip() or settings["cache_mode"]
    if cache_mode and cache_mode != "network":
        # network 是默认值，不传参数即可；其余模式显式写进命令行，日志里能看到
        args += ["--cache-mode", cache_mode]
    # 两段细口径：留空就是跟随总口径，不写参数；写了就单独覆盖这一段
    for key, flag in (
        ("cache_mode_profile", "--cache-mode-profile"),
        ("cache_mode_fulltext", "--cache-mode-fulltext"),
    ):
        scope_mode = str(payload.get(key) or "").strip() or settings.get(key, "")
        if scope_mode:
            args += [flag, scope_mode]
    llm_mode = str(payload.get("llm_mode") or "").strip() or settings["llm_mode"]
    if llm_mode and llm_mode != "auto":
        args += ["--llm-mode", llm_mode]
    # 运行录像：设置页里选的口径直接落到这一轮的命令行（默认 off 不写参数）
    record_mode = str(payload.get("record_video") or "").strip() or settings.get("record_video", "off")
    if record_mode and record_mode != "off":
        args += ["--record-video", record_mode]
        # 帧率与时长上限只在明确给了才写：默认 2 fps / 2400 秒由 CLI 兜底
        for key, flag in (("record_fps", "--record-fps"), ("record_max_seconds", "--record-max-seconds")):
            value = payload.get(key)
            if value not in (None, ""):
                args += [flag, str(float(value))]
        # 三项可选能力：都没有默认值时（设置页没填）就不写参数，交给 CLI 的默认
        for key, flag in (
            ("record_target_seconds", "--record-target-seconds"),
            ("record_result_seconds", "--record-result-seconds"),
            ("record_hold_seconds", "--record-hold-seconds"),
        ):
            value = payload.get(key, settings.get(key))
            if value not in (None, ""):
                args += [flag, str(float(value))]
        if payload.get("record_log_overlay") is False or settings.get("record_log_overlay") is False:
            args += ["--no-record-log-overlay"]
    window_title = str(payload.get("record_window") or "").strip()
    if window_title:
        args += ["--record-window", window_title]
    # 读取额度：设置页给了正数才写参数；0 = 不限，交给总下载预算
    cap = payload.get("read_max_per_target", settings.get("read_max_per_target", 0))
    if cap not in (None, ""):
        try:
            cap_value = int(float(cap))
        except (TypeError, ValueError):
            cap_value = 0
        if cap_value > 0:
            args += ["--read-per-target", str(cap_value)]
    # 判定调度：本地预筛选与批量条数。默认关 / 逐条，只有偏离默认才写进命令行，
    # 这样日志里能看出"这一轮为什么跑得不一样"。
    prefilter = payload.get("llm_prefilter")
    if not isinstance(prefilter, bool):
        prefilter = bool(settings.get("llm_prefilter"))
    if prefilter:
        args += ["--llm-prefilter"]
    batch = payload.get("llm_batch_size", settings.get("llm_batch_size", 1))
    if batch not in (None, ""):
        try:
            batch_value = int(float(batch))
        except (TypeError, ValueError):
            batch_value = 1
        if batch_value > 1:
            args += ["--llm-batch-size", str(min(10, batch_value))]
    # 设置页的数据源开关：只有与默认不同的项才写进命令行，日志里能看出这一轮差在哪
    args += ui_settings.command_overrides(settings)
    return args, config, out


def _validate_payload(payload: dict) -> str:
    """面板/接口共用的输入体检，返回空串表示可以开跑。"""
    name = (payload.get("name") or "").strip()
    if not name:
        return "请填写学者姓名"
    is_default = _is_default_scholar(payload)
    # 换成其他学者时，至少要有一种消歧线索：机构、主页或 ORCID。
    # 只给姓名既无法排除同名，也无法解释召回结果。
    if not is_default and not (
        (payload.get("homepage") or "").strip()
        or (payload.get("orcid") or "").strip()
        or (payload.get("affiliation") or "").strip()
    ):
        return "换成其他学者时，请至少填机构、主页或 ORCID 之一"
    now = datetime.now().year
    for key, label in (("year_from", "起始年份"), ("year_to", "截止年份")):
        value = payload.get(key)
        if value in (None, ""):
            continue
        try:
            year = int(value)
        except (TypeError, ValueError):
            return f"{label}必须是整数"
        if year < 1950 or year > now + 1:
            return f"{label}需在 1950 到 {now + 1} 之间"
    if payload.get("year_from") and payload.get("year_to"):
        if int(payload["year_from"]) > int(payload["year_to"]):
            return "起始年份不得晚于截止年份"
    h_index = payload.get("highly_cited_h_index")
    if h_index not in (None, ""):
        try:
            h_value = int(h_index)
        except (TypeError, ValueError):
            return "高被引门槛必须是整数"
        if h_value < 0 or h_value > 300:
            return "高被引门槛需在 0 到 300 之间"
    repr_mode = payload.get("repr_mode")
    if repr_mode not in (None, "", "band", "score", "rank"):
        return "代表作选法只有三种：自然断点、分数门槛、前 N 名"
    repr_cut = payload.get("repr_cut")
    if repr_cut not in (None, ""):
        try:
            cut_value = float(repr_cut)
        except (TypeError, ValueError):
            return "分数门槛/前 N 名必须填数字"
        if repr_mode in (None, "", "score") and (cut_value < 0 or cut_value > 30):
            return "分数门槛需在 0 到 30 之间"
        if repr_mode == "rank" and (cut_value < 1 or cut_value > 20 or cut_value != int(cut_value)):
            return "前 N 名需是 1 到 20 的整数"
    threshold = payload.get("stability_threshold")
    if threshold not in (None, ""):
        try:
            share = float(threshold)
        except (TypeError, ValueError):
            return "代表作稳定率门槛必须是小数"
        if share < 0 or share > 1:
            return "代表作稳定率门槛需在 0 到 1 之间"
    cache_mode = payload.get("cache_mode")
    if cache_mode not in (None, "", "network", "fresh", "prefer-cache", "cache-only", "off"):
        return "数据抓取方式只有五种：network / fresh / prefer-cache / cache-only / off"
    for key, label in (
        ("cache_mode_profile", "个人信息获取"),
        ("cache_mode_fulltext", "论文全文下载"),
    ):
        value = payload.get(key)
        if value not in (None, "", "network", "fresh", "prefer-cache", "cache-only", "off"):
            return f"{label}的抓取方式只有五种：network / fresh / prefer-cache / cache-only / off"
    llm_mode = payload.get("llm_mode")
    if llm_mode not in (None, "", "auto", "live", "cache-only"):
        return "判定调用口径只有三种：auto / live / cache-only"
    record_mode = payload.get("record_video")
    if record_mode not in (None, "", "off", "render", "window", "screen"):
        return "运行录像只有四种：不录 / 按进度重绘 / 录看板窗口 / 抓主屏"
    for key, label, high in (
        ("record_target_seconds", "定长副本时长", 3600),
        ("record_result_seconds", "片尾结果页时长", 60),
        ("record_hold_seconds", "片尾定帧秒数", 60),
    ):
        value = payload.get(key)
        if value in (None, ""):
            continue
        try:
            seconds = float(value)
        except (TypeError, ValueError):
            return f"{label}必须是数字（秒）"
        if seconds < 0 or seconds > high:
            return f"{label}需在 0 到 {high} 秒之间"
    cap = payload.get("read_max_per_target")
    if cap not in (None, ""):
        try:
            cap_value = int(float(cap))
        except (TypeError, ValueError):
            return "每篇代表作读全文上限必须是整数篇数"
        if cap_value < 0 or cap_value > 200:
            return "每篇代表作读全文上限需在 0 到 200 之间；0 表示不限"
    batch = payload.get("llm_batch_size")
    if batch not in (None, ""):
        try:
            batch_value = int(float(batch))
        except (TypeError, ValueError):
            return "批量判定条数必须是整数"
        if batch_value < 1 or batch_value > 10:
            return "批量判定条数需在 1 到 10 之间；1 表示逐条"
    return ""
