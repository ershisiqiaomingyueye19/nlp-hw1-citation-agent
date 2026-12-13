"""配置加载与默认值。"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": "0.1.0",
    "paths": {
        "output_dir": "outputs",
        "cache_dir": ".cache/citation_agent",
        "data_dir": "data",
    },
    "http": {
        "timeout": 30,
        "max_retries": 4,
        "backoff_base": 1.5,
        "min_interval": 1.1,
        "cache_ttl": 86400,
    },
    "budget": {
        "max_searches": 200,
        "max_downloads": 80,
        "max_llm_calls": 500,
        "max_wall_seconds": 1800,
    },
    "selection": {
        "top_k": 3,
        "perturbation": 0.2,
        "scenarios": 7,
        "stability_threshold": 0.66,
        "weights": {
            "citations": 1.0,
            "last_author": 0.8,
            "first_author": 0.5,
            "venue": 0.5,
            "focus": 0.4,
            "review": -0.6,
        },
    },
    "anchor": {
        "min_title_similarity": 0.85,
        "year_tolerance": 1,
    },
    "judgment": {
        "default_window": 1,
        "window_ladder": [1, 3, "paragraph"],
        "max_consecutive_no_new": 10,
        "no_fulltext_ratio_stop": 0.8,
    },
    "fulltext": {
        "grobid_url": "",
        "download_dir": "data/fulltext",
        "user_agent": "citation-agent/0.1 (course project)",
    },
    "llm": {
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "timeout": 60,
        "temperature": 0.0,
    },
    "report": {
        "template": "src/citation_agent/report/template.md",
        "title": "学者引用影响力调研报告",
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


@dataclass
class Config:
    data: dict[str, Any]
    path: Path | None = None

    def get(self, dotted: str, default: Any = None) -> Any:
        current: Any = self.data
        for part in dotted.split("."):
            if not isinstance(current, dict) or part not in current:
                return default
            current = current[part]
        return current

    @property
    def output_dir(self) -> Path:
        return Path(self.get("paths.output_dir", "outputs"))

    @property
    def cache_dir(self) -> Path:
        return Path(self.get("paths.cache_dir", ".cache/citation_agent"))


SCHOLAR_OVERRIDE_FIELDS: tuple[str, ...] = (
    "name",
    "homepage",
    "affiliation",
    "orcid",
    "focus",
    "year_from",
    "year_to",
)
MANUAL_OVERRIDE_FIELDS: tuple[str, ...] = ("citlist", "fulltext_dir", "authors_csv", "health")


def apply_overrides(config: Config, overrides: dict[str, Any] | None) -> list[str]:
    """把命令行传入的学者/语料字段写进配置，空值忽略。

    默认配置仍是陈露（configs/chenlu.yaml），这里只是允许在不改 yaml 的前提下换人：
    `--scholar 张伟 --homepage ... --affiliation ...`。返回实际生效的键，便于日志与测试。
    """
    applied: list[str] = []
    if not overrides:
        return applied
    scholar = config.data.setdefault("scholar", {})
    new_name = str(overrides.get("name") or "").strip()
    old_name = str(scholar.get("name") or "").strip()
    if new_name and new_name != old_name:
        # 换人时旧学者的署名词形、代表作白名单、合作者与 ORCID 全部作废，
        # 否则陈露的四篇代表作会给新学者的记录凭空加 5 分。
        scholar["name_variants"] = []
        scholar["whitelist_titles"] = []
        scholar["collaborators"] = []
        scholar["orcid"] = ""
        scholar["focus"] = ""
        applied.append("scholar.reset_for_new_name")
        # 报告标题里写死了旧学者姓名，不改就出现"陈露的报告 + 王小明的内容"；
        # 新学者的职称未知，标题只保留姓名，避免继承"副教授"。
        if str(config.get("report.title") or ""):
            config.data.setdefault("report", {})["title"] = f"{new_name}代表作引用影响力调研报告"
            applied.append("report.title")
    for key in SCHOLAR_OVERRIDE_FIELDS:
        value = overrides.get(key)
        if value in (None, ""):
            continue
        config.data.setdefault("scholar", {})[key] = value
        applied.append(f"scholar.{key}")
    variants = [v for v in (overrides.get("variants") or []) if v]
    if variants:
        scholar = config.data.setdefault("scholar", {})
        merged = list(scholar.get("name_variants") or [])
        merged.extend(v for v in variants if v not in merged)
        scholar["name_variants"] = merged
        applied.append("scholar.name_variants")
    titles = [t for t in (overrides.get("whitelist_titles") or []) if t]
    if titles:
        config.data.setdefault("scholar", {})["whitelist_titles"] = titles
        applied.append("scholar.whitelist_titles")
    for key in MANUAL_OVERRIDE_FIELDS:
        value = overrides.get(key)
        if value in (None, ""):
            continue
        config.data.setdefault("manual", {})[key] = value
        applied.append(f"manual.{key}")
    return applied


def load_config(path: str | Path | None = None, overrides: dict[str, Any] | None = None) -> Config:
    override: dict[str, Any] = {}
    if path:
        with open(path, encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle) or {}
        if not isinstance(loaded, dict):
            raise ValueError(f"配置文件必须是 YAML 对象: {path}")
        override = loaded
    data = _deep_merge(DEFAULT_CONFIG, override)
    # 学者档案中的预算覆盖全局默认值，采集、全文和判定共用一套限额。
    data["budget"] = _deep_merge(data["budget"], data.get("scholar", {}).get("budget", {}))
    config = Config(data=data, path=Path(path) if path else None)
    apply_overrides(config, overrides)
    return config
