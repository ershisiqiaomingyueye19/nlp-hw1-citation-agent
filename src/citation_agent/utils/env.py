"""极简 ``.env`` 读取：让仓库里的 ``.env`` 真正生效，且不引入额外依赖。

`.env.example` 早就写了 `LLM_API_KEY` / `S2_API_KEY` / `OPENALEX_MAILTO`，但代码里一直
没有任何地方读取 `.env`——复制成 `.env` 之后密钥不会被加载，只能靠 shell 里手动 export。
这里补上这个缺口：

* 只认 `KEY=VALUE` 与 `#` 注释，容忍空行、行尾注释、值两侧引号；
* **不覆盖**已存在的环境变量，shell 里显式设置的值永远优先；
* 找不到 `.env` 就静默返回，不影响离线/demo 运行。
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# 从调用方所在目录向上找，最多 5 层；项目根与 src 布局都能命中
_SEARCH_DEPTH = 5


def _iter_candidates(start: Path) -> list[Path]:
    candidates: list[Path] = []
    current = start.resolve()
    for _ in range(_SEARCH_DEPTH):
        candidates.append(current / ".env")
        if current.parent == current:
            break
        current = current.parent
    return candidates


def parse_env_text(text: str) -> dict[str, str]:
    """把 `.env` 文本解析成键值表；不合法行直接跳过。"""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        # 先砍未加引号时的行尾注释（" #" 之后），再去成对引号——
        # 顺序颠倒的话 `KEY="v"  # 说明` 会把引号留在值里
        if not (len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}):
            hash_at = value.find(" #")
            if hash_at != -1:
                value = value[:hash_at].rstrip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key] = value
    return values


def load_env(start: str | Path | None = None, *, override: bool = False) -> dict[str, str]:
    """读取最近的 `.env` 并写入 ``os.environ``，返回本次真正生效的键值。"""
    base = Path(start) if start else Path.cwd()
    for candidate in _iter_candidates(base):
        if not candidate.is_file():
            continue
        try:
            parsed = parse_env_text(candidate.read_text(encoding="utf-8"))
        except OSError as exc:  # 读不了就当没有，绝不因为缺少 .env 让主流程挂掉
            logger.warning("读取 %s 失败: %s", candidate, exc)
            return {}
        applied: dict[str, str] = {}
        for key, value in parsed.items():
            if not value:
                continue
            if key in os.environ and not override:
                continue
            os.environ[key] = value
            applied[key] = value
        if applied:
            logger.info("已从 %s 加载 %d 个环境变量", candidate, len(applied))
        return applied
    return {}