"""每篇代表作读全文上限：按"取到正文"记账、决策留痕、设置页与命令行口径。

为什么要测：这个上限早期按"候选标题数"截断，于是设 20 篇时常常只读到 3 篇正文
（其余候选卡在付费墙、只有摘要片段、PDF 与标题不符），额度形同虚设。现在改成
按 `document` 非空计数：拿不到正文的候选不占额度，满额后才跳过后续候选。
这里把记账口径、跨代表作互不干扰、以及"0 = 不限"都钉住。
"""

from __future__ import annotations

import json

import pytest

from citation_agent.agent.orchestrator import _PerTargetReadCap


def test_cap_counts_fulltext_not_candidates():
    cap = _PerTargetReadCap(2)
    # 前三篇候选只有标题、拿不到正文：不占额度
    cap.note_skipped("A")
    assert cap.allows("A") is True
    assert cap.reads == {}
    # 拿到第一篇正文，还没满额
    assert cap.note_fulltext("A") is False
    assert cap.allows("A") is True
    # 第二篇正文档满，满额只报一次
    assert cap.note_fulltext("A") is True
    assert cap.note_fulltext("A") is False
    assert cap.allows("A") is False
    summary = cap.summary()
    assert summary["per_target_reads"] == 3  # 记的是真读到的篇数（这里喂了 3 次）
    assert summary["per_target_capped_targets"] == 1


def test_cap_is_per_target_not_global():
    cap = _PerTargetReadCap(1)
    cap.note_fulltext("A")
    assert cap.allows("A") is False  # A 满额
    assert cap.allows("B") is True   # B 完全不受影响
    cap.note_fulltext("B")
    assert cap.summary()["per_target_reads"] == 2
    assert cap.summary()["per_target_reads_max"] == 1


def test_cap_zero_means_unlimited():
    cap = _PerTargetReadCap(0)
    for _ in range(50):
        assert cap.note_fulltext("A") is False
    assert cap.allows("A") is True
    assert cap.summary()["per_target_read_cap"] == 0


def test_cap_counts_cache_and_network_alike():
    """额度与取全文的来源无关：本地全文库与联网下载都算一篇。"""
    cap = _PerTargetReadCap(2)
    cap.note_fulltext("A")  # 本地缓存的正文
    assert cap.note_fulltext("A") is True  # 联网下载的正文
    assert cap.allows("A") is False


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
    from citation_agent.web import forms, state
    from citation_agent.web import settings as ui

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
