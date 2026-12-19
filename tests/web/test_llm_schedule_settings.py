"""判定调度两个选项：本地预筛选与批量条数，从设置页一路落到命令行。

钉住的是"默认不动"：不勾、不填时命令行里不会多出参数，跑出来的结果与改造前一致。
"""

from __future__ import annotations

import pytest

from citation_agent import web
from citation_agent.web import forms
from citation_agent.web import settings as ui

DEFAULT_SCHOLAR = {"name": "陈露", "affiliation": "上海交通大学"}


@pytest.fixture(autouse=True)
def _isolated_data_root(tmp_path, monkeypatch):
    """设置与输出都落在临时目录：别动仓库里的 data/ui_settings.json 与 outputs。"""
    monkeypatch.setattr(web.state, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    yield


def test_defaults_keep_previous_behaviour():
    data = ui.load_settings()
    assert data["llm_prefilter"] is False
    assert data["llm_batch_size"] == 1


def test_roundtrip_and_rejection():
    saved = ui.save_settings({"llm_prefilter": True, "llm_batch_size": 4})
    assert saved["llm_prefilter"] is True
    assert ui.load_settings()["llm_batch_size"] == 4

    for bad in (0, 11, "abc"):
        with pytest.raises(ValueError):
            ui.save_settings({"llm_batch_size": bad})


def test_default_settings_add_no_flags():
    ui.save_settings({"llm_prefilter": False, "llm_batch_size": 1})
    args, _config, _out = forms._build_command(dict(DEFAULT_SCHOLAR))
    assert "--llm-prefilter" not in args
    assert "--llm-batch-size" not in args


def test_selected_options_reach_command_line():
    ui.save_settings({"llm_prefilter": True, "llm_batch_size": 3})
    args, _config, _out = forms._build_command(dict(DEFAULT_SCHOLAR))
    assert "--llm-prefilter" in args
    assert args[args.index("--llm-batch-size") + 1] == "3"


def test_payload_validation_catches_bad_batch_size():
    assert forms._validate_payload({**DEFAULT_SCHOLAR, "llm_batch_size": 0})
    assert forms._validate_payload({**DEFAULT_SCHOLAR, "llm_batch_size": 11})
    assert forms._validate_payload({**DEFAULT_SCHOLAR, "llm_batch_size": 3}) == ""
