"""下载硬闸：体积上限与总耗时上限。

`requests` 的 timeout 只管单次 socket 读写，遇到持续吐字节的大文件会一直读；
这里用本地 HTTP 服务复现，确保超限会被截断成 HttpError，而不是把整轮跑挂。
"""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from citation_agent.utils.http import HttpClient, HttpError


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - 标准库接口
        size = 16 * 1024 * 19  # 精确整除，避免 Content-Length 与实际写入不一致
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(size))
        self.end_headers()
        chunk = b"x" * 16 * 1024
        for _ in range(size // len(chunk)):
            self.wfile.write(chunk)

    def log_message(self, *args):  # noqa: ARG002 - 静默
        return


@pytest.fixture()
def server():
    httpd = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/paper.pdf"
    httpd.shutdown()


def test_get_bytes_aborts_over_size_limit(server):
    client = HttpClient(min_interval=0, max_retries=0, timeout=5)
    with pytest.raises(HttpError) as exc:
        client.get_bytes(server, max_bytes=64 * 1024, deadline=30)
    assert exc.value.status == 413


def test_get_bytes_allows_small_file(server):
    client = HttpClient(min_interval=0, max_retries=0, timeout=5)
    content, content_type = client.get_bytes(server, max_bytes=1024 * 1024, deadline=30)
    assert len(content) == 16 * 1024 * 19
    assert "pdf" in content_type


class _TrickleHandler(BaseHTTPRequestHandler):
    """慢速滴流：每 0.1s 发 1 字节，单次 read 永远不超时，但 64KB 一块永远读不满。"""

    stop = threading.Event()

    def do_GET(self):  # noqa: N802 - 标准库接口
        self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(8 * 1024 * 1024))
        self.end_headers()
        self.wfile.write(b"%PDF-1.7\n")
        self.wfile.flush()
        for _ in range(300):
            if self.stop.is_set():
                break
            time.sleep(0.1)
            self.wfile.write(b"x")
            self.wfile.flush()

    def log_message(self, *args):  # noqa: ARG002 - 静默
        return


@pytest.fixture()
def trickle_server():
    httpd = HTTPServer(("127.0.0.1", 0), _TrickleHandler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/slow.pdf"
    _TrickleHandler.stop.set()
    httpd.shutdown()


def test_get_bytes_gives_up_on_stalled_stream(trickle_server):
    """没有这条守护，滴流服务端能把整轮运行卡到墙钟预算之外。"""
    client = HttpClient(min_interval=0, max_retries=0, timeout=30)
    with pytest.raises(HttpError) as exc:
        client.get_bytes(trickle_server, max_bytes=8 * 1024 * 1024, deadline=2)
    assert exc.value.status == 408