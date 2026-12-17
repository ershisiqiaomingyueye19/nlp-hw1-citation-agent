"""缓存落盘策略与路径解析的回归测试。"""

from __future__ import annotations

from citation_agent.paths import PROJECT_ROOT, cache_dir, resolve, run_dir
from citation_agent.utils.cache import DiskCache


def test_relative_path_resolves_against_project_root():
    # 相对路径不能按 cwd 走，否则从别的目录启动会把 .cache / data 建到别处
    assert resolve(".cache/citation_agent") == PROJECT_ROOT / ".cache" / "citation_agent"
    assert resolve("data/fulltext").is_absolute()
    absolute = PROJECT_ROOT / "outputs" / "x"
    assert resolve(absolute) == absolute


def test_run_dir_creates_directory(tmp_path):
    target = run_dir(tmp_path / "run-a")
    assert target.is_dir() and target.name == "run-a"


def test_cache_writes_under_namespace_subdir(tmp_path):
    cache = DiskCache(tmp_path, ttl=60)
    key = DiskCache.make_key("http", url="https://example.org/a")
    cache.set(key, {"ok": 1})
    path = tmp_path / "http" / f"{key}.json"
    assert path.exists()
    assert cache.get(key) == {"ok": 1}
    # 同目录下不应残留临时文件
    assert not list(tmp_path.rglob(".tmp-*"))


def test_cache_stats_and_prune(tmp_path):
    cache = DiskCache(tmp_path, ttl=-1)
    for index in range(4):
        cache.set(DiskCache.make_key("llm", i=index), {"v": index})
    stats = cache.stats()
    assert stats["files"] == 4
    assert stats["namespaces"] == {"llm": 4}
    removed = cache.prune(0)
    assert removed == 4
    assert cache.stats()["files"] == 0


def test_cache_clear_removes_all_namespaces(tmp_path):
    cache = DiskCache(tmp_path, ttl=-1)
    cache.set(DiskCache.make_key("http", i=1), {})
    cache.set(DiskCache.make_key("llm", i=1), {})
    assert cache.clear() == 2


def test_default_cache_dir_is_project_local(monkeypatch):
    path = cache_dir()
    assert path.is_dir()
    assert str(path).endswith("citation_agent")