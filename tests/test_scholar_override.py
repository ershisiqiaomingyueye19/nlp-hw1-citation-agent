"""换学者：命令行覆盖字段、配置生成、preflight 口径。"""

from __future__ import annotations

import argparse
from pathlib import Path

import pytest
import yaml

from citation_agent.cli import _add_scholar_arguments, _cmd_new_scholar, _scholar_overrides
from citation_agent.config import Config, apply_overrides, load_config


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="")
    parser.add_argument("--force", action="store_true")
    _add_scholar_arguments(parser)
    return parser


def test_default_config_keeps_chenlu():
    config = load_config("configs/chenlu.yaml")
    assert config.get("scholar.name") == "陈露"
    # 代表作不在配置里预先指定，运行期由程序从发表记录筛出
    assert not config.get("manual.representatives")
    assert not config.get("scholar.whitelist_titles")


def test_overrides_replace_scholar_fields():
    config = load_config("configs/chenlu.yaml")
    applied = apply_overrides(
        config,
        {
            "name": "张伟",
            "homepage": "https://example.edu/zhangwei",
            "affiliation": "清华大学",
            "orcid": "0000-0002-1825-0097",
            "year_from": 2018,
            "variants": ["Wei Zhang"],
            "whitelist_titles": ["A Paper"],
        },
    )
    assert config.get("scholar.name") == "张伟"
    assert config.get("scholar.affiliation") == "清华大学"
    assert config.get("scholar.year_from") == 2018
    assert config.get("scholar.name_variants") == ["Wei Zhang"]
    assert config.get("scholar.whitelist_titles") == ["A Paper"]
    assert "scholar.name" in applied


def test_renaming_drops_previous_scholar_identity_fields():
    """换人时不能留着陈露的主页/机构，否则会拿她的教师页去解析别人的论文。"""
    config = load_config("configs/chenlu.yaml")
    apply_overrides(config, {"name": "俞凯", "affiliation": "上海交通大学"})
    assert config.get("scholar.homepage") == ""
    assert config.get("scholar.affiliation") == "上海交通大学"
    assert config.get("scholar.orcid") == ""
    assert config.get("scholar.name_variants") == []


def test_overrides_ignore_blank_values():
    config = Config(data={"scholar": {"name": "陈露"}})
    applied = apply_overrides(config, {"name": "", "homepage": None, "variants": []})
    assert applied == []
    assert config.get("scholar.name") == "陈露"


def test_overrides_ignore_manual_corpus_fields():
    """本地语料入口已移除：这类字段不再被写进配置。"""
    config = Config(data={"scholar": {"name": "陈露"}})
    apply_overrides(config, {"citlist": "x.csv", "fulltext_dir": "pdfs"})
    assert config.get("manual.citlist") is None
    assert config.data.get("manual") is None


def test_cli_args_become_overrides(tmp_path: Path):
    titles = tmp_path / "titles.txt"
    titles.write_text("# 注释\nPaper One\n\nPaper Two\n", encoding="utf-8")
    args = _parser().parse_args(
        ["--scholar", "张伟", "--variant", "Wei Zhang", "--variant", "W. Zhang", "--whitelist-file", str(titles)]
    )
    overrides = _scholar_overrides(args)
    assert overrides["name"] == "张伟"
    assert overrides["variants"] == ["Wei Zhang", "W. Zhang"]
    assert overrides["whitelist_titles"] == ["Paper One", "Paper Two"]


def test_new_scholar_writes_config(tmp_path: Path, capsys):
    out = tmp_path / "zhangwei.yaml"
    args = _parser().parse_args(
        [
            "--scholar",
            "张伟",
            "--homepage",
            "https://example.edu/zhangwei",
            "--affiliation",
            "清华大学",
            "--out",
            str(out),
        ]
    )
    assert _cmd_new_scholar(args) == 0
    data = yaml.safe_load(out.read_text(encoding="utf-8"))
    assert data["scholar"]["name"] == "张伟"
    assert data["scholar"]["year_to"] >= data["scholar"]["year_from"]
    # 生成的文件必须是可加载的合法配置，且默认学者档案不受影响
    loaded = load_config(out)
    assert loaded.get("scholar.affiliation") == "清华大学"
    assert load_config("configs/chenlu.yaml").get("scholar.name") == "陈露"


def test_new_scholar_requires_name(tmp_path: Path):
    args = _parser().parse_args(["--homepage", "https://example.edu/x", "--out", str(tmp_path / "x.yaml")])
    with pytest.raises(SystemExit):
        _cmd_new_scholar(args)


def test_new_scholar_requires_homepage(tmp_path: Path):
    args = _parser().parse_args(["--scholar", "张伟", "--out", str(tmp_path / "x.yaml")])
    with pytest.raises(SystemExit):
        _cmd_new_scholar(args)


def test_new_scholar_refuses_overwrite(tmp_path: Path):
    out = tmp_path / "x.yaml"
    out.write_text("scholar: {}\n", encoding="utf-8")
    args = _parser().parse_args(["--scholar", "张伟", "--homepage", "https://e.edu/x", "--out", str(out)])
    with pytest.raises(SystemExit):
        _cmd_new_scholar(args)
    assert _cmd_new_scholar(_parser().parse_args(
        ["--scholar", "张伟", "--homepage", "https://e.edu/x", "--out", str(out), "--force"]
    )) == 0