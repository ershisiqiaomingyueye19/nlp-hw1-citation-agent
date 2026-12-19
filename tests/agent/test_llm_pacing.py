"""判定请求的客户端限速：只改调度，不改判定。

端点实测对并发敏感（3 路齐发即 429），所以提速靠"错开起跑 + 在飞上限"，
而不是把线程数拉满。这里锁住三件事：起跑间隔生效、在飞数不超上限、
遇 429 是"全体共享冷却并降档"而不是每个线程各睡各的。
"""

from __future__ import annotations

import threading
import time

from citation_agent.agent.llm import LLMClient


class _Resp:
    def __init__(self, status: int = 200, payload: str = '{"label": "positive"}', headers: dict | None = None):
        self.status_code = status
        self._payload = payload
        self.headers = headers or {}
        self.text = payload

    def json(self) -> dict:
        return {"choices": [{"message": {"content": self._payload}}]}


def _client(**kwargs) -> LLMClient:
    return LLMClient(
        base_url="https://llm.invalid/v1",
        api_key="k",
        model="m",
        max_retries=1,
        backoff_base=2.0,
        **kwargs,
    )


def test_starts_are_spaced_and_inflight_is_capped(monkeypatch):
    starts: list[float] = []
    inflight = {"now": 0, "peak": 0}
    lock = threading.Lock()

    def fake_post(url, **kwargs):
        with lock:
            starts.append(time.monotonic())
            inflight["now"] += 1
            inflight["peak"] = max(inflight["peak"], inflight["now"])
        time.sleep(0.15)
        with lock:
            inflight["now"] -= 1
        return _Resp()

    monkeypatch.setattr("citation_agent.agent.llm.requests.post", fake_post)
    client = _client(max_inflight=2, min_interval=0.2, inflight_ceiling=2)

    threads = [threading.Thread(target=client.chat_json, args=("s", f"u{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(starts) == 4
    gaps = [b - a for a, b in zip(sorted(starts), sorted(starts)[1:])]
    assert min(gaps) >= 0.15, f"起跑间隔没有生效：{gaps}"
    assert inflight["peak"] <= 2, f"在飞数超上限：{inflight['peak']}"
    assert client.live_calls == 4
    assert client.throttled == 0


def test_429_triggers_shared_cooldown_and_lowers_cap(monkeypatch):
    calls = {"n": 0}
    moments: list[float] = []

    def fake_post(url, **kwargs):
        calls["n"] += 1
        moments.append(time.monotonic())
        if calls["n"] == 1:
            return _Resp(status=429, payload="slow down", headers={"Retry-After": "2"})
        return _Resp()

    monkeypatch.setattr("citation_agent.agent.llm.requests.post", fake_post)
    client = _client(max_inflight=3, min_interval=0.1, inflight_ceiling=5)

    result = client.chat_json("s", "u")

    assert result["label"] == "positive"
    assert client.throttled == 1
    assert client._inflight_cap == 2, "429 之后并发应当降一档"
    assert client.min_interval >= 0.2, "429 之后起跑间隔应当放大"
    assert moments[1] - moments[0] >= 1.5, "重试前必须真的等过冷却窗口"


def test_429_never_paces_below_configured_rate(monkeypatch):
    """配置 11 次/分钟（5.45s）时，旧写法封顶 5s，反而把间隔提密了。"""

    monkeypatch.setattr(
        "citation_agent.agent.llm.requests.post", lambda url, **kwargs: _Resp()
    )
    client = _client(min_interval=0.5, max_requests_per_minute=11)
    base = client.min_interval
    client._on_throttled(1.0)
    assert client.min_interval >= base
    assert client.min_interval > 5.0, "撞 429 只能更慢，不能比配置的下限更快"
