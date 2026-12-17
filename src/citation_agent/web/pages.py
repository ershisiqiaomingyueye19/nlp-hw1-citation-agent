"""页面装配：启动台 HTML（数据来自运行列表、默认配置与环境自检）。"""

from __future__ import annotations

from .cache import _env_status
from .forms import _yaml_defaults
from .launcher import render_launcher
from .runs import find_runs


def render_launcher_page() -> str:
    runs = [
        {"name": r["path"].name, "evidence": r["evidence"], "mtime": r["mtime"]}
        for r in find_runs()
    ]
    return render_launcher(_yaml_defaults(), runs, _env_status())
