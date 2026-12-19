"""按域名限速：各家的公开配额差两个数量级，统一 1.1s 等于拿最严的那家卡最松的那家。

这里钉住三件事：
1. 配了的域名按配置走，没配的回落到全局值，子域也能被父域规则覆盖；
2. 撞 429/503 只把撞墙的那个域名翻倍，封顶 slowdown_cap；
3. 全局值与配置一致时行为与改造前一模一样（S2 仍是 1.1s）。
"""

from __future__ import annotations

from citation_agent.utils.http import HttpClient


def _client() -> HttpClient:
    return HttpClient(
        min_interval=1.1,
        min_interval_by_host={
            "api.openalex.org": 0.15,
            "api.crossref.org": 0.2,
            "api.semanticscholar.org": 1.1,
        },
        slowdown_cap=5.0,
    )


def test_interval_falls_back_and_matches_subdomain() -> None:
    client = _client()
    assert client.interval_for("https://api.openalex.org/works?filter=doi:1") == 0.15
    assert client.interval_for("https://api.crossref.org/works/10.1/x") == 0.2
    # 没配的域名仍按全局 1.1s：原来"没配置就不放开"的口径不变
    assert client.interval_for("https://example.org/a") == 1.1
    # 子域继承父域规则
    assert client.interval_for("https://api.pub.orcid.org/x") == 1.1
    client_2 = HttpClient(min_interval=1.1, min_interval_by_host={"orcid.org": 0.2})
    assert client_2.interval_for("https://pub.orcid.org/v3.0/x/person") == 0.2


def test_slowdown_doubles_only_the_offending_host() -> None:
    client = _client()
    client._throttle("https://api.openalex.org/works")
    client._throttle("https://api.crossref.org/works")
    client._slow_down("https://api.openalex.org/works")

    report = client.interval_report()
    assert report["api.openalex.org"]["interval"] == 0.3
    assert report["api.openalex.org"]["slowdowns"] == 1
    # 别的站点不受牵连：Crossref 仍是配置值
    assert report["api.crossref.org"]["interval"] == 0.2


def test_slowdown_is_capped() -> None:
    client = _client()
    client._throttle("https://api.openalex.org/works")
    for _ in range(10):
        client._slow_down("https://api.openalex.org/works")
    # 封顶 5s：连续撞墙也不会退到"等几十秒"的地步
    assert client.interval_report()["api.openalex.org"]["interval"] == 5.0


def test_unlisted_host_keeps_global_interval() -> None:
    client = _client()
    client._throttle("https://example.org/a")
    client._slow_down("https://example.org/a")
    assert client.interval_report()["example.org"]["interval"] == 2.2
