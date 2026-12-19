"""口径文案的底线：复用既有论文数据不等于"不算真实运行"。

这一条是给文案定的：程序、文档与产物里都不许出现"不能当真实运行提交"这类判断。
缓存里放的是此前真实抓下来的原文与接口响应，跑一轮就是跑一轮，区别只在有没有
新打接口；要写就写清来源与时间（`cache_usage.json`），不替读者下"算不算数"的结论。
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
# 只扫会被人读到的文本；二进制与抓取产物不在此列（产物由各轮 republish 保证）。
SCAN_DIRS = ("src", "docs", "configs")
SUFFIXES = {".py", ".md", ".yaml", ".yml", ".html", ".js", ".json"}
BANNED = (
    "不能当真实运行",
    "不能当作一次真实运行",
    "不能当作真实运行",
    "不算真实运行",
    "断网演示用",
)


def _texts():
    for name in SCAN_DIRS:
        for path in (ROOT / name).rglob("*"):
            if not path.is_file() or path.suffix not in SUFFIXES:
                continue
            try:
                yield path, path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue


@pytest.mark.parametrize("phrase", BANNED)
def test_no_copy_claims_cache_runs_are_not_real(phrase: str):
    offenders = [str(path.relative_to(ROOT)) for path, text in _texts() if phrase in text]
    assert not offenders, f"{phrase} 出现在：{offenders}"


def test_cache_only_copy_states_where_the_material_came_from():
    """说明口径时要说清材料来源与时间，而不是评价它"算不算一次真实运行"。"""
    from citation_agent.report.render.markdown import _cache_limitation_lines

    lines = _cache_limitation_lines(
        {"mode": "cache-only", "http_live_requests": 0, "http_cache_hits": 237}
    )
    joined = "\n".join(lines)
    assert "按既有论文数据运行" in joined
    assert "cache_usage.json" in joined
