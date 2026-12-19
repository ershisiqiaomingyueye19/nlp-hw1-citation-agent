"""缓存口径：联网优先 / 缓存优先 / 仅用缓存 / 完全不用。

这个文件盯的是一件事——**默认情况下到底有没有真的发请求**。
作业原文允许「数据抓取、版本去重、缓存与失败重试等常规操作可采用固定代码流程」，
也允许「演示可使用真实运行录像或本地缓存应对网络波动」；但四项最低标准要求
「以授课老师信息为输入端到端跑通并产出至少一次真实运行结果」。所以缓存只能
省掉重复请求、只能在失败时兜底，且每一次兜底都要留痕。用本地 HTTP 服务数一下
请求次数，比读代码可靠。
"""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import requests

from citation_agent.utils.cache import CACHE_MODES, DiskCache, normalize_mode
from citation_agent.utils.http import HttpClient, HttpError


class _JsonHandler(BaseHTTPRequestHandler):
    calls = 0

    def do_GET(self):  # noqa: N802 - 标准库接口
        type(self).calls += 1
        body = json.dumps({"n": type(self).calls}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # noqa: ARG002 - 静默
        return


@pytest.fixture()
def server():
    _JsonHandler.calls = 0
    httpd = HTTPServer(("127.0.0.1", 0), _JsonHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/api"
    httpd.shutdown()


def _client(tmp_path, mode: str = "network") -> HttpClient:
    return HttpClient(
        cache=DiskCache(tmp_path, ttl=3600),
        timeout=5,
        max_retries=0,
        min_interval=0,
        backoff_base=0.01,
        cache_mode=mode,
    )


def _seed(cache: DiskCache, url: str, value, age_seconds: float) -> None:
    """写一条"上次抓到的"缓存，并把时间戳改到指定年龄。"""
    key = DiskCache.make_key("http", url=url, params={})
    cache.set(key, value)
    path = cache.root / "http" / f"{key}.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["_cached_at"] = time.time() - age_seconds
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _no_network(monkeypatch):
    def _boom(*args, **kwargs):  # noqa: ARG001
        raise AssertionError("这个模式不允许发请求")

    monkeypatch.setattr(requests.Session, "request", _boom)


def _break_network(monkeypatch):
    """模拟"真的发了请求但连不上"，让走重试与兜底分支。"""

    def _down(*args, **kwargs):  # noqa: ARG001
        raise requests.ConnectionError("模拟断网")

    monkeypatch.setattr(requests.Session, "request", _down)


# ---------------------------------------------------------------- 模式解析


def test_normalize_mode_accepts_aliases_and_rejects_unknown():
    assert normalize_mode(None) == "network"
    assert normalize_mode("online") == "network"
    assert normalize_mode("CACHE-ONLY") == "cache-only"
    assert normalize_mode("no-cache") == "off"
    assert set(CACHE_MODES) == {"network", "fresh", "prefer-cache", "cache-only", "off"}
    with pytest.raises(ValueError):
        normalize_mode("whatever")


# ---------------------------------------------------------------- 默认：联网优先


def test_network_mode_requests_every_time_and_caches_result(server, tmp_path):
    client = _client(tmp_path, "network")
    assert client.get_json(server)["n"] == 1
    assert client.get_json(server)["n"] == 2
    assert _JsonHandler.calls == 2, "默认模式必须每次真联网，不能拿缓存顶"
    assert client.live_requests == 2
    assert client.cache_hits == 0
    assert len(list((tmp_path / "http").glob("*.json"))) == 1, "抓到的结果要回写一份"


def test_network_mode_falls_back_to_stale_cache_when_network_fails(server, tmp_path, monkeypatch):
    cache = DiskCache(tmp_path, ttl=60)
    _seed(cache, server, {"n": 99}, age_seconds=7200)  # 两小时前，已过期
    client = HttpClient(cache=cache, timeout=5, max_retries=0, min_interval=0, cache_mode="network")
    _break_network(monkeypatch)
    assert client.get_json(server)["n"] == 99
    assert client.stale_hits == 1
    assert client.live_requests == 0
    assert client.fallbacks and client.fallbacks[0]["age_hours"] == pytest.approx(2.0, abs=0.1)
    assert "网络失败" in client.fallbacks[0]["reason"]


def test_network_mode_reraises_when_no_cache_to_fall_back_on(server, tmp_path, monkeypatch):
    client = _client(tmp_path, "network")
    _break_network(monkeypatch)
    with pytest.raises(HttpError):
        client.get_json(server)


# ---------------------------------------------------------------- 缓存优先


def test_prefer_cache_skips_network_within_ttl(server, tmp_path):
    client = _client(tmp_path, "prefer-cache")
    client.get_json(server)
    assert client.get_json(server)["n"] == 1
    assert _JsonHandler.calls == 1, "TTL 内命中就不该再发请求"
    assert client.cache_hits == 1


def test_prefer_cache_refetches_after_ttl(server, tmp_path):
    cache = DiskCache(tmp_path, ttl=60)
    _seed(cache, server, {"n": 7}, age_seconds=7200)
    client = HttpClient(cache=cache, timeout=5, max_retries=0, min_interval=0, cache_mode="prefer-cache")
    assert client.get_json(server)["n"] == 1
    assert _JsonHandler.calls == 1


# ---------------------------------------------------------------- 仅用缓存


def test_cache_only_never_touches_network_and_accepts_expired_entry(server, tmp_path, monkeypatch):
    cache = DiskCache(tmp_path, ttl=60)
    _seed(cache, server, {"n": 42}, age_seconds=86400 * 30)
    client = HttpClient(cache=cache, timeout=5, max_retries=0, min_interval=0, cache_mode="cache-only")
    _no_network(monkeypatch)
    assert client.get_json(server)["n"] == 42
    assert client.stale_hits == 1
    assert client.cache_report()["mode"] == "cache-only"


def test_cache_only_raises_instead_of_inventing_data(server, tmp_path, monkeypatch):
    client = _client(tmp_path, "cache-only")
    _no_network(monkeypatch)
    with pytest.raises(HttpError) as exc:
        client.get_json(server)
    assert "cache-only" in str(exc.value)
    assert client.cache_misses == 1


# ---------------------------------------------------------------- 不用缓存


def test_off_mode_ignores_existing_cache_and_writes_nothing(server, tmp_path):
    cache = DiskCache(tmp_path, ttl=-1)
    _seed(cache, server, {"n": 5}, age_seconds=1)
    before = len(list(tmp_path.rglob("*.json")))
    client = HttpClient(cache=cache, timeout=5, max_retries=0, min_interval=0, cache_mode="off")
    assert client.get_json(server)["n"] == 1, "off 模式必须拿本次联网结果，不能用旧值"
    assert _JsonHandler.calls == 1
    assert len(list(tmp_path.rglob("*.json"))) == before, "off 模式不写缓存"


# ---------------------------------------------------------------- HTML 名单页


def test_get_text_shares_the_same_policy(server, tmp_path):
    client = _client(tmp_path, "prefer-cache")
    first = client.get_text(server)
    second = client.get_text(server)
    assert first == second
    assert _JsonHandler.calls == 1
    assert len(list((tmp_path / "text").glob("*.json"))) == 1, "名单页缓存在 text/ 命名空间"


# ---------------------------------------------------------------- PDF 字节
# 2026-12-17 的 cache-only 复跑里，get_bytes 一个字节都不读缓存：标着"不联网"
# 却把 160 篇 PDF 全下了一遍。下面三条盯住"PDF 也走同一套四模式"和
# "下载预算只在真联网时扣"。


class _PdfHandler(BaseHTTPRequestHandler):
    calls = 0
    payload = b"%PDF-1.4 fake body for cache test"

    def do_GET(self):  # noqa: N802 - 标准库接口
        type(self).calls += 1
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(len(type(self).payload)))
        self.end_headers()
        self.wfile.write(type(self).payload)

    def log_message(self, *args):  # noqa: ARG002 - 静默
        return


@pytest.fixture()
def pdf_server():
    _PdfHandler.calls = 0
    httpd = HTTPServer(("127.0.0.1", 0), _PdfHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/paper.pdf"
    httpd.shutdown()


def test_pdf_bytes_are_cached_and_reused_offline(pdf_server, tmp_path, monkeypatch):
    live = _client(tmp_path, "network")
    spent: list[int] = []
    got, ctype = live.get_bytes(pdf_server, on_live=lambda: spent.append(1))
    assert got.startswith(b"%PDF-") and "pdf" in ctype
    assert spent == [1], "真下载才扣下载预算"

    _no_network(monkeypatch)
    offline = _client(tmp_path, "cache-only")
    cached, ctype2 = offline.get_bytes(pdf_server, on_live=lambda: spent.append(1))
    assert cached == got and "pdf" in ctype2
    assert offline.last_was_cached is True
    assert offline.cache_hits == 1
    assert spent == [1], "命中缓存不能再扣下载预算"
    assert _PdfHandler.calls == 1


def test_cache_only_pdf_miss_raises_instead_of_downloading(pdf_server, tmp_path, monkeypatch):
    client = _client(tmp_path, "cache-only")
    _no_network(monkeypatch)
    with pytest.raises(HttpError) as exc:
        client.get_bytes(pdf_server)
    assert "PDF" in str(exc.value)
    assert client.cache_misses == 1


def test_off_mode_never_writes_pdf_cache(pdf_server, tmp_path):
    client = _client(tmp_path, "off")
    client.get_bytes(pdf_server)
    pdf_dir = tmp_path / "pdf"
    assert not (pdf_dir.exists() and any(pdf_dir.glob("*.bin"))), "off 模式不写 PDF 缓存"
    client.get_bytes(pdf_server)
    assert _PdfHandler.calls == 2, "off 模式每次都真下载"


# ---------------------------------------------------------------- 文件化治理


def test_entries_and_export_zip_are_plain_files(tmp_path):
    cache = DiskCache(tmp_path, ttl=60)
    cache.set(DiskCache.make_key("http", url="https://a.example/1"), {"v": 1})
    cache.set(DiskCache.make_key("text", url="https://a.example/2"), {"text": "x"})
    rows = cache.entries()
    assert {row["namespace"] for row in rows} == {"http", "text"}
    assert all(row["bytes"] > 0 for row in rows)
    bundle = cache.export_zip(tmp_path / "out" / "cache.zip")
    assert bundle.is_file() and bundle.stat().st_size > 0
    assert len(cache.entries(limit=1)) == 1


# ------------------------------------------------- 两段细口径（个人信息 / 全文）
def test_scope_modes_route_each_path_independently(tmp_path, server, monkeypatch):
    """同一轮里：全文只读缓存，个人信息仍可联网。

    以前只有一个 cache_mode，全文与作者档案被绑在一起：想省全文流量就得连
    「引用者是谁」一起断网，身份核验覆盖率跟着塌。这里直接数请求次数：
    全文那一路一次都不该发出去，个人信息那一路照发。
    """
    client = HttpClient(
        cache=DiskCache(tmp_path, ttl=3600),
        timeout=5,
        max_retries=0,
        min_interval=0,
        backoff_base=0.01,
        cache_mode="cache-only",
        scope_modes={"profile": "network", "fulltext": "cache-only"},
    )
    assert client.mode_for(None) == "cache-only"
    assert client.mode_for("profile") == "network"
    assert client.mode_for("fulltext") == "cache-only"
    assert client.mode_for("nonsense") == "cache-only"

    with pytest.raises(HttpError):
        client.get_json(server + "/fulltext", scope="fulltext")
    assert _JsonHandler.calls == 0, "全文这一路在 cache-only 下不许联网"

    got = client.get_json(server + "/profile", scope="profile")
    assert got == {"n": 1}
    assert _JsonHandler.calls == 1
    report = client.cache_report()
    assert report["scope_modes"] == {"profile": "network", "fulltext": "cache-only"}


def test_unset_scope_falls_back_to_global_mode(tmp_path):
    client = HttpClient(
        cache=DiskCache(tmp_path, ttl=3600),
        timeout=5,
        max_retries=0,
        min_interval=0,
        backoff_base=0.01,
        cache_mode="prefer-cache",
        scope_modes={"profile": "", "fulltext": ""},
    )
    assert client.mode_for("profile") == "prefer-cache"
    assert client.mode_for("fulltext") == "prefer-cache"
