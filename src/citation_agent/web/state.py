"""看板服务的可变状态与路径常量。

所有模块都通过 ``state.X`` 读取，不在各自模块里拷贝一份：否则测试里
``monkeypatch.setattr(state, "OUTPUT_ROOT", tmp)`` 对已经 import 的常量无效。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from ..paths import CACHE_ROOT, DATA_ROOT, OUTPUT_ROOT, PROJECT_ROOT

# 这些常量被其它模块以 state.X 读取；在此集中导出，别处不再各自 import。
__all__ = ["CACHE_ROOT", "DATA_ROOT", "DEFAULT_CONFIG", "EMPTY_DIR", "FULLTEXT_DIR", "GENERATED_DIR", "JOBS", "OUTPUT_ROOT", "PROJECT_ROOT"]

FULLTEXT_DIR: Path = DATA_ROOT / "fulltext"
DEFAULT_CONFIG: Path = PROJECT_ROOT / "configs" / "chenlu.yaml"
GENERATED_DIR: Path = PROJECT_ROOT / "configs" / "generated"
# 任务表：输出目录名 → 任务信息（进程、日志、模式）
JOBS: dict[str, dict] = {}
# 没选运行目录时静态服务的空目录（避免把项目根当站点根）
EMPTY_DIR: Path = Path(tempfile.mkdtemp(prefix="citation-launcher-"))
