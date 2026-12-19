"""进度快照：写盘、按阶段权重推进、失败状态，页面读到的必须是能自洽的数字。"""

from __future__ import annotations

import json

from citation_agent.utils.progress import STAGES, Progress


def _read(out):
    return json.loads((out / "progress.json").read_text(encoding="utf-8"))


def test_stage_change_is_flushed_immediately(tmp_path):
    p = Progress(tmp_path, echo=False)
    p.stage("prepare", "召回作者档案", total=10)
    data = _read(tmp_path)
    assert data["stage_key"] == "prepare"
    assert data["stage_index"] == 1 and data["stage_total"] == len(STAGES)
    assert data["status"] == "running"
    assert data["percent"] == 0.0


def test_percent_follows_stage_weight_and_never_exceeds_100(tmp_path):
    p = Progress(tmp_path, echo=False, interval=0)
    p.stage("read", total=4)
    p.advance(2)
    half = _read(tmp_path)["percent"]
    p.advance(2)
    full = _read(tmp_path)["percent"]
    assert 0 < half < full < 100  # read 不是最后一阶段，跑满也到不了 100
    p.stage("publish")
    p.finish()
    assert _read(tmp_path)["percent"] == 100.0


def test_done_never_exceeds_total_even_if_caller_over_advances(tmp_path):
    p = Progress(tmp_path, echo=False, interval=0)
    p.stage("collect", total=2)
    for _ in range(5):
        p.advance(1)
    data = _read(tmp_path)
    assert data["done"] == 2 and data["total"] == 2


def test_finish_and_fail_are_terminal_states(tmp_path):
    p = Progress(tmp_path, echo=False, interval=0)
    p.stage("publish")
    p.finish("完成：3 条证据")
    assert _read(tmp_path)["status"] == "done"
    q = Progress(tmp_path, echo=False)
    q.fail("RuntimeError: boom")
    data = _read(tmp_path)
    assert data["status"] == "failed" and "boom" in data["message"]


def test_counters_and_stage_records_survive(tmp_path):
    p = Progress(tmp_path, echo=False, interval=0)
    p.stage("collect", total=3)
    p.advance(1, counters={"代表作": 1, "累计候选被引": 120})
    p.stage("read", total=10)
    data = _read(tmp_path)
    assert data["counters"]["累计候选被引"] == 120
    assert data["records"][0]["stage"] == "collect" and data["records"][0]["seconds"] >= 0


def test_unknown_stage_is_a_programming_error(tmp_path):
    p = Progress(tmp_path, echo=False)
    try:
        p.stage("nope")
    except KeyError as exc:
        assert "nope" in str(exc)
    else:  # pragma: no cover - 明确失败比静默写入未知名更好
        raise AssertionError("未登记的阶段必须报错")
