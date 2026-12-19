"""设置页：勾选数据源、选取数口径，落到 data/ui_settings.json，并真的进命令行。"""

from __future__ import annotations

import json

import pytest

from citation_agent import web
from citation_agent.web import settings as ui
from citation_agent.web.settings_page import render_settings_page


@pytest.fixture(autouse=True)
def _isolated_data_root(tmp_path, monkeypatch):
    """设置写到临时 data 目录：别动仓库里真实的 data/ui_settings.json。"""
    monkeypatch.setattr(web.state, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    yield


def test_settings_default_when_file_absent():
    data = ui.load_settings()
    assert data["cache_mode"] == "network"
    assert data["llm_mode"] == "live"
    assert data["sources"]["clarivate"] is False
    assert data["sources"]["openalex"] is True
    assert not ui.settings_path().exists()


def test_settings_roundtrip_writes_plain_json():
    saved = ui.save_settings(
        {"sources": {"semantic_scholar": False, "clarivate": True}, "cache_mode": "prefer-cache",
         "llm_mode": "cache-only"}
    )
    assert saved["sources"]["semantic_scholar"] is False
    assert saved["sources"]["clarivate"] is True
    raw = json.loads(ui.settings_path().read_text(encoding="utf-8"))
    assert raw["cache_mode"] == "prefer-cache"
    assert ui.load_settings()["llm_mode"] == "cache-only"


def test_settings_rejects_unknown_source_and_all_off():
    with pytest.raises(ValueError):
        ui.save_settings({"sources": {"not_a_source": True}})
    with pytest.raises(ValueError):
        ui.save_settings({"sources": {k: False for k in ui.SOURCE_KEYS}})
    with pytest.raises(ValueError):
        ui.save_settings({"cache_mode": "offline"})


def test_settings_turn_into_command_line_flags(tmp_path, monkeypatch):
    """偏离默认的源才写参数：默认全开时命令行里不该出现一堆 --enable-source。"""
    assert ui.command_overrides(ui.load_settings()) == []
    ui.save_settings({"sources": {"semantic_scholar": False}, "cache_mode": "prefer-cache"})
    args = ui.command_overrides()
    assert args == ["--disable-source", "semantic_scholar"]

    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    base = web._yaml_defaults()
    full, _c, _o = web._build_command(
        {"name": base["name"], "affiliation": base["affiliation"], "homepage": base["homepage"],
         "orcid": base["orcid"]}
    )
    assert "--disable-source" in full
    assert full[full.index("--disable-source") + 1] == "semantic_scholar"
    # 表单没给 cache_mode 时用设置页的口径
    assert full[full.index("--cache-mode") + 1] == "prefer-cache"


def test_settings_page_lists_every_source_with_a_toggle():
    html = render_settings_page()
    for key in ui.SOURCE_KEYS:
        assert f'data-key="{key}"' in html
    assert "Clarivate" in html
    assert 'name="cache_mode"' in html and 'name="llm_mode"' in html
    assert "/api/settings" in html
    # 未授权时不冒充成功：页面要写清"缺密钥只会跳过"
    assert "CLARIVATE_API_KEY" in html


def test_settings_split_scopes_default_to_inherit_and_override_independently():
    """两段细口径：默认留空跟随总口径；单独写就只影响自己那一段。"""
    data = ui.load_settings()
    assert data["cache_mode_profile"] == "" and data["cache_mode_fulltext"] == ""

    saved = ui.save_settings(
        {"cache_mode": "network", "cache_mode_fulltext": "cache-only", "cache_mode_profile": "prefer-cache"}
    )
    assert saved["cache_mode"] == "network"
    assert saved["cache_mode_fulltext"] == "cache-only"
    assert saved["cache_mode_profile"] == "prefer-cache"
    assert ui.load_settings()["cache_mode_fulltext"] == "cache-only"

    with pytest.raises(ValueError):
        ui.save_settings({"cache_mode_fulltext": "offline"})


def test_split_scopes_reach_the_command_line():
    """设置页选的两段口径要真的落到这一轮命令行；留空就一个参数都不写。"""
    base = web._yaml_defaults()
    form = {"name": base["name"], "affiliation": base["affiliation"],
            "homepage": base["homepage"], "orcid": base["orcid"]}
    ui.save_settings({"cache_mode": "cache-only"})
    args, _c, _o = web._build_command(dict(form))
    assert args[args.index("--cache-mode") + 1] == "cache-only"
    assert "--cache-mode-profile" not in args and "--cache-mode-fulltext" not in args

    ui.save_settings({"cache_mode_profile": "network"})
    args, _c, _o = web._build_command(dict(form))
    assert args[args.index("--cache-mode-profile") + 1] == "network"
    assert "--cache-mode-fulltext" not in args


def test_settings_page_has_three_cache_groups():
    html = render_settings_page()
    for name in ("cache_mode", "cache_mode_fulltext", "cache_mode_profile"):
        assert f'name="{name}"' in html
    # 两段细口径都要有"跟随总口径"这个选项，不能逼人二选一
    assert html.count('value=""') >= 2
    assert "个人信息获取" in html and "相关论文全文下载" in html


def test_launcher_only_summarises_settings_and_has_no_duplicate_controls():
    """取数口径只能在一处改：启动台留一行摘要，不再放 cmode/lmode 下拉框。"""
    from citation_agent.web.launcher import render_launcher

    page = render_launcher({"name": "陈露"}, [], {})
    assert "数据源 6/7" in page  # 默认 7 个里 Clarivate 关
    ui.save_settings({"sources": {"openalex": False}, "cache_mode": "prefer-cache"})
    page = render_launcher({"name": "陈露"}, [], {})
    assert 'href="/settings.html"' in page
    assert "本机取数设置" in page
    assert "缓存优先" in page
    assert "数据源 5/7" in page
    for gone in ('id="cmode"', 'id="lmode"', "数据抓取方式", "判定调用</label>"):
        assert gone not in page


def test_api_settings_get_and_post(tmp_path):
    """走真正的 HTTP 接口：读→写→再读，确认页面与接口是同一份设置。"""
    import urllib.request

    base = web.serve(None, 8901)
    with urllib.request.urlopen(base + "/api/settings", timeout=5) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    assert payload["settings"]["cache_mode"] == "network"
    assert {row["key"] for row in payload["sources"]} == set(ui.SOURCE_KEYS)

    body = json.dumps({"sources": {"dblp": False}, "cache_mode": "off"}).encode("utf-8")
    req = urllib.request.Request(
        base + "/api/settings", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        saved = json.loads(resp.read().decode("utf-8"))
    assert saved["saved"]["sources"]["dblp"] is False
    assert ui.load_settings()["cache_mode"] == "off"

    with urllib.request.urlopen(base + "/settings.html", timeout=5) as resp:
        assert "运行设置" in resp.read().decode("utf-8")

    # 恢复默认：整份回到内置默认，不用逐项点回去
    body = json.dumps({"reset": True}).encode("utf-8")
    req = urllib.request.Request(
        base + "/api/settings", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        restored = json.loads(resp.read().decode("utf-8"))
    assert restored["saved"]["cache_mode"] == "network"
    assert restored["saved"]["sources"]["dblp"] is True
