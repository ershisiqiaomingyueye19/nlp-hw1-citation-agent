"""本地看板与启动台（HTTP 服务、任务调度、缓存运维、页面装配）。

对外只暴露这一层：``from citation_agent import web`` 之后用
``web.start_job`` / ``web.state.OUTPUT_ROOT`` / ``web.main``。
"""

from __future__ import annotations

from . import cache, forms, jobs, runs, state
from .app import main, serve
from .cache import _clear_namespace, _env_status, _prune_cache, cache_status
from .forms import _build_command, _validate_payload, _write_scholar_config, _yaml_defaults
from .jobs import _analyse_with_cache, job_list, job_status, start_job
from .pages import render_launcher_page
from .runs import _time_text, find_runs, pick_default, resolve_run

__all__ = [
    "_analyse_with_cache",
    "_clear_namespace",
    "_env_status",
    "_prune_cache",
    "_time_text",
    "_build_command",
    "_validate_payload",
    "_write_scholar_config",
    "_yaml_defaults",
    "cache",
    "cache_status",
    "find_runs",
    "forms",
    "job_list",
    "job_status",
    "jobs",
    "main",
    "pick_default",
    "render_launcher_page",
    "resolve_run",
    "runs",
    "serve",
    "start_job",
    "state",
]
