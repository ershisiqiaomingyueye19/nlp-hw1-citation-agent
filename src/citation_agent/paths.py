"""文件位置策略：缓存、数据、产物的唯一出口。

三类东西分开放，互不覆盖：

| 类别 | 位置 | 生命周期 | 是否入库 |
|---|---|---|---|
| 跨运行缓存（HTTP 响应、LLM 回复） | `.cache/citation_agent/` | 有 TTL，可 `cache clear` | 否（.gitignore） |
| 运行快照（A 线原始响应，供 `--replay`） | `outputs/<run>/cache/` | 跟运行目录共存亡 | 否 |
| 下载的 PDF / 解析中间件 | `data/fulltext/` | 长期保留，可重复使用 | 否（.gitignore） |
| 运行产物（报告、证据、看板） | `outputs/<run>/` | 每次运行独立目录 | 否 |

相对路径一律相对项目根解析，不依赖当前工作目录——否则从别的目录运行会把
`.cache` 和 `data` 建到别处。需要迁移时用环境变量：
`CITATION_AGENT_CACHE` / `CITATION_AGENT_DATA` / `CITATION_AGENT_OUTPUTS`。
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _env_path(name: str, default: Path) -> Path:
    raw = os.environ.get(name)
    if not raw:
        return default
    candidate = Path(raw).expanduser()
    return candidate if candidate.is_absolute() else (PROJECT_ROOT / candidate)


CACHE_ROOT = _env_path("CITATION_AGENT_CACHE", PROJECT_ROOT / ".cache" / "citation_agent")
DATA_ROOT = _env_path("CITATION_AGENT_DATA", PROJECT_ROOT / "data")
OUTPUT_ROOT = _env_path("CITATION_AGENT_OUTPUTS", PROJECT_ROOT / "outputs")


def resolve(path: str | Path, *, base: Path | None = None) -> Path:
    """把配置里的相对路径解析成绝对路径；绝对路径原样返回。"""
    candidate = Path(str(path)).expanduser()
    if candidate.is_absolute():
        return candidate
    return (base or PROJECT_ROOT) / candidate


def ensure_dir(path: str | Path, *, base: Path | None = None) -> Path:
    target = resolve(path, base=base)
    target.mkdir(parents=True, exist_ok=True)
    return target


def run_dir(path: str | Path) -> Path:
    """运行产物目录：相对路径按项目根解析（不按 outputs 再拼一层）。"""
    return ensure_dir(path, base=PROJECT_ROOT)


def cache_dir(path: str | Path | None = None) -> Path:
    """跨运行缓存目录；不传就用默认位置（可被 CITATION_AGENT_CACHE 覆盖）。"""
    return ensure_dir(path) if path else ensure_dir(CACHE_ROOT)


def data_dir(path: str | Path | None = None) -> Path:
    return ensure_dir(path) if path else ensure_dir(DATA_ROOT)