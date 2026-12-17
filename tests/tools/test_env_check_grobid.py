"""env-check 报的必须是"真正生效"的 GROBID 地址。

踩过的坑：`.env` 里有 `GROBID_URL`，但 `configs/*.yaml` 的 `fulltext.grobid_url` 留空，
按配置优先级 yaml 覆盖环境变量，实际并没有启用 GROBID；而 env-check 只读
`os.environ`，于是打出"可用"的假绿灯。这两条用例把这个口径钉住。
"""

from __future__ import annotations

import argparse

from citation_agent import cli


def _run(monkeypatch, tmp_path, yaml_url: str, env_url: str, capsys) -> str:
    config = tmp_path / "cfg.yaml"
    config.write_text(f"fulltext:\n  grobid_url: '{yaml_url}'\n", encoding="utf-8")
    monkeypatch.setenv("GROBID_URL", env_url)
    monkeypatch.setattr(cli, "_probe_sources", lambda quiet=True: {})

    class _LLM:
        def __init__(self, **_kwargs):
            self.available = False

    monkeypatch.setattr(cli, "LLMClient", _LLM)
    cli._cmd_env_check(argparse.Namespace(config=str(config)))
    return capsys.readouterr().out


def test_env_check_follows_yaml_not_env(monkeypatch, tmp_path, capsys):
    out = _run(monkeypatch, tmp_path, "http://127.0.0.1:9", "http://env-only:8070", capsys)
    assert "来自 yaml" in out
    assert "127.0.0.1:9" in out
    assert "env-only" not in out.split("GROBID:")[1]


def test_env_check_warns_when_yaml_overrides_env(monkeypatch, tmp_path, capsys):
    out = _run(monkeypatch, tmp_path, "", "http://env-only:8070", capsys)
    assert "GROBID: 未配置" in out
    assert "以 yaml 为准" in out
