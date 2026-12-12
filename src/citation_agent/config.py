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


def load_config(path: str | Path | None = None) -> Config:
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
    return Config(data=data, path=Path(path) if path else None)
