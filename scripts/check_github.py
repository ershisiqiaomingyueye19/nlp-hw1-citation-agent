"""单独体检 GitHub Token 连通性。

读项目根 .env 里的 GITHUB_TOKEN，依次打三个端点：
  1) GET /user              —— 验身份，确认 token 有效、可读自己账号
  2) GET /rate_limit        —— 看配额是否从匿名 60/h 升到 5000/h
  3) GET /search/repositories —— 真跑一次检索，确认 search 配额可用

用法：
    python scripts/check_github.py
退出码：0 全通；1 有失败项。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from citation_agent.utils.env import load_env  # noqa: E402

API = "https://api.github.com"


def _headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "citation-agent-token-check",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def main() -> int:
    load_env()
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
    if not token:
        print("[FAIL] .env 里没有 GITHUB_TOKEN")
        return 1
    print(f"token: {token[:4]}…{token[-4:]}（{len(token)} 字符）")
    headers = _headers(token)
    failures = 0

    # 1) 身份
    try:
        r = requests.get(f"{API}/user", headers=headers, timeout=20)
        if r.status_code == 200:
            data = r.json()
            print(f"[OK]   /user → {data.get('login')}（scope 见响应头 x-oauth-scopes: "
                  f"{r.headers.get('x-oauth-scopes', '') or '无'}）")
        else:
            print(f"[FAIL] /user → HTTP {r.status_code} {r.text[:120]}")
            failures += 1
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] /user → {type(exc).__name__}: {exc}")
        failures += 1

    # 2) 配额
    try:
        r = requests.get(f"{API}/rate_limit", headers=headers, timeout=20)
        res = (r.json() or {}).get("resources", {}) if r.status_code == 200 else {}
        core, search = res.get("core", {}), res.get("search", {})
        print(f"[OK]   /rate_limit → core {core.get('remaining')}/{core.get('limit')}，"
              f"search {search.get('remaining')}/{search.get('limit')}（每分钟）")
        if core.get("limit", 0) < 1000:
            print("[WARN] core 配额仍是匿名档（60/h），说明 token 没被带上")
            failures += 1
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] /rate_limit → {type(exc).__name__}: {exc}")
        failures += 1

    # 3) 检索
    try:
        r = requests.get(
            f"{API}/search/repositories",
            headers=headers,
            params={"q": "LGESQL in:name,description", "per_page": 3},
            timeout=20,
        )
        if r.status_code == 200:
            data = r.json()
            names = [i.get("full_name") for i in data.get("items", [])]
            print(f"[OK]   /search/repositories → total {data.get('total_count')}，样本 {names}")
        else:
            print(f"[FAIL] /search/repositories → HTTP {r.status_code} {r.text[:120]}")
            failures += 1
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] /search/repositories → {type(exc).__name__}: {exc}")
        failures += 1

    # 4) 同一条请求走项目自己的封装，确认代码路径吃到了 token
    try:
        from citation_agent.impact import ecosystem as eco
        from citation_agent.utils.http import HttpClient

        gh = eco._github(HttpClient(), "LGESQL", limit=3)
        print(f"[OK]   ecosystem._github → total {gh.get('total_count')}，累计星 {gh.get('stars')}")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] ecosystem._github → {type(exc).__name__}: {exc}")
        failures += 1

    print("总结:", "全部通过" if failures == 0 else f"{failures} 项失败")
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())