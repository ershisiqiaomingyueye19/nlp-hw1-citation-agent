"""每篇代表作读全文上限：裁剪顺序、决策留痕、设置页与命令行口径。

为什么要测：这个上限如果只截"读取队列"却把候选池也截了，报告里
"施引候选 825 篇"就会跟着变小，两个数字对不上；如果只截数不记决策，
事后无法解释"为什么只读了 20 篇"。这里把两件事都钉住。
"""

from __future__ import annotations

import json

import pytest

from citation_agent.agent.orchestrator import _cap_per_target


class _Target:
    def __init__(self, title: str) -> None:
        self.title = title


def test_cap_keeps_value_order_and_reports_dropped():
    pairs = [
        (_Target("A"), ["a1", "a2", "a3"]),
        (_Target("B"), ["b1"]),
    ]
    trimmed, capped = _cap_per_target(pairs, 2)
    assert [s for _t, srcs in trimmed for s in srcs] == ["a1", "a2", "b1"]
    assert capped == [("A", 3, 2)]


def test_cap_zero_means_unlimited():
    pairs = [(_Target("A"), ["a1", "a2", "a3"])]
    trimmed, capped = _cap_per_target(pairs, 0)
    assert trimmed is pairs
    assert capped == []


def test_settings_roundtrip_read_cap(tmp_path, monkeypatch):
    from citation_agent.web import settings as ui

    monkeypatch.setattr(ui.state, "DATA_ROOT", tmp_path)
    assert ui.load_settings()["read_max_per_target"] == 0
    saved = ui.save_settings({"read_max_per_target": 25})
    assert saved["read_max_per_target"] == 25
    assert json.loads((tmp_path / "ui_settings.json").read_text(encoding="utf-8"))["read_max_per_target"] == 25


def test_settings_rejects_out_of_range_cap(tmp_path, monkeypatch):
    from citation_agent.web import settings as ui

    monkeypatch.setattr(ui.state, "DATA_ROOT", tmp_path)
    with pytest.raises(ValueError):
        ui.save_settings({"read_max_per_target": 999})


def test_command_carries_cap_when_positive(tmp_path, monkeypatch):
    from citation_agent.web import forms, settings as ui, state

    monkeypatch.setattr(ui.state, "DATA_ROOT", tmp_path)
    monkeypatch.setattr(state, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(state, "GENERATED_DIR", tmp_path / "generated")
    monkeypatch.setattr(forms, "_yaml_defaults", lambda: {"name": "陈露"})
    monkeypatch.setattr(forms, "_is_default_scholar", lambda payload: True)
    monkeypatch.setattr(ui, "load_settings", lambda: {**ui.default_settings(), "read_max_per_target": 0})
    args, _config, _out = forms._build_command(
        {"name": "陈露", "read_max_per_target": 30, "cache_mode": "cache-only"}
    )
    assert args[args.index("--read-per-target") + 1] == "30"
    # 0 表示不限：不要往命令行塞一个"看起来设了但其实没设"的参数
    args, _config, _out = forms._build_command(
        {"name": "陈露", "read_max_per_target": 0, "cache_mode": "cache-only"}
    )
    assert "--read-per-target" not in args
