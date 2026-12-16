"""启动台：先出面板再抓取，不预设学者、不自动开跑。"""

from __future__ import annotations

import yaml

from citation_agent import dashboard_view
from citation_agent.report.launcher import render_launcher


def test_launcher_has_form_and_no_autostart():
    html = render_launcher(
        {"name": "陈露", "affiliation": "上海交通大学", "homepage": "https://x", "orcid": "", "focus_terms": []},
        [{"name": "live_x", "evidence": 3}],
        {"llm_configured": True},
    )
    assert 'id="start"' in html and 'id="name"' in html
    assert "/runs/live_x/dashboard.html" in html
    assert "const DEFAULT_SCHOLAR" in html
    # 页面脚本里不允许出现自动提交：start() 只挂在按钮点击上
    assert "addEventListener('click', start)" in html
    assert "start();" not in html.replace("addEventListener('click', start);", "")


def test_launcher_form_is_empty_and_example_link_follows_real_runs():
    """表单默认留空；示例看板入口只能指向真实存在的运行目录。"""
    html = render_launcher({"name": "陈露", "affiliation": "上海交通大学"}, [{"name": "live_a", "evidence": 1}], {})
    assert 'id="name" placeholder=' in html
    assert 'id="name" value=' not in html
    assert "/runs/live_a/dashboard.html" in html
    # 运行目录被清掉后不能留死链
    assert "test_yukai" not in html

    empty = render_launcher({"name": ""}, [], {})
    assert 'id="name"' in empty
    assert "查看最近一次看板" not in empty
    assert 'href="/runs/live' not in empty


def test_root_batch_opens_launcher_first():
    """双击入口必须先出启动台（可输入学者），而不是直接落进上一次运行。"""
    from citation_agent.paths import PROJECT_ROOT

    bat = PROJECT_ROOT / "open_dashboard.bat"
    if not bat.is_file():
        return
    text = bat.read_text(encoding="utf-8", errors="replace")
    assert "--new" in text
    assert 'if "%~1"==""' in text


def test_build_command_uses_default_config_for_chen_lu(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard_view, "OUTPUT_ROOT", tmp_path / "outputs")
    args, config, out = dashboard_view._build_command(
        {
            "name": "陈露",
            "affiliation": "上海交通大学",
            "homepage": "",
            "orcid": "",
            "year_from": 2018,
            "year_to": 2026,
            "focus_terms": [],
        }
    )
    assert config == dashboard_view.DEFAULT_CONFIG
    assert "--corpus" in args and "online" in args
    assert "--year-from" in args and "2018" in args
    assert out.name.startswith("live_chen_lu") or out.name.startswith("live_")


def test_build_command_writes_config_for_other_scholar(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard_view, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(dashboard_view, "GENERATED_DIR", tmp_path / "configs")
    args, config, out = dashboard_view._build_command(
        {
            "name": "测试学者",
            "affiliation": "某某大学",
            "homepage": "",
            "orcid": "0000-0002-1825-0097",
            "year_from": 2019,
            "year_to": 2025,
            "focus_terms": ["dialogue", "reasoning"],
        }
    )
    assert config.exists()
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert data["scholar"]["name"] == "测试学者"
    assert data["scholar"]["orcid"] == "0000-0002-1825-0097"
    assert data["scholar"]["year_from"] == 2019
    assert data["collection"]["focus_terms"] == ["dialogue", "reasoning"]
    assert "--orcid" in args
    assert out.name.startswith("live_scholar_")


def test_start_job_rejects_missing_anchor():
    assert "error" in dashboard_view.start_job({"name": ""})
    # 只给姓名、没有任何消歧线索：拒绝
    assert "error" in dashboard_view.start_job({"name": "张三"})
    assert "error" in dashboard_view.start_job(
        {"name": "张三", "homepage": "https://x", "year_from": 2026, "year_to": 2015}
    )
    # 姓名 + 机构是合理的最小信息范围：允许开跑（由 preflight 记降级告警）
    assert "error" not in dashboard_view._validate_payload({"name": "张三", "affiliation": "某大学"})


def test_other_scholar_config_does_not_inherit_template_identity(tmp_path, monkeypatch):
    """换学者时不得继承模板里陈露的主页/ORCID/署名词形/领域词，否则会张冠李戴。"""
    from citation_agent import dashboard_view

    monkeypatch.setattr(dashboard_view, "GENERATED_DIR", tmp_path / "configs")
    config = dashboard_view._write_scholar_config(
        {
            "name": "Jane Doe",
            "affiliation": "Some University",
            "homepage": "",
            "orcid": "",
            "year_from": 2000,
            "year_to": 2024,
            "focus_terms": [],
            "name_variants": ["J. Doe"],
        },
        "jane_doe",
    )
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    scholar = data["scholar"]
    assert scholar["name"] == "Jane Doe"
    assert scholar["affiliation"] == "Some University"
    assert scholar["homepage"] == ""
    assert scholar["orcid"] == ""
    assert "Lu Chen" not in scholar["name_variants"]
    assert "J. Doe" in scholar["name_variants"]
    assert data["collection"]["focus_terms"] == []
    assert data["collection"]["venue_terms"] == []
    assert data["collection"]["citation_year_from"] == 2000
    assert data["collection"]["citation_year_to"] == 2024
    assert data["fulltext"]["download_dir"] == "data/fulltext/jane_doe"


def test_other_scholar_config_keeps_user_focus_terms(tmp_path, monkeypatch):
    from citation_agent import dashboard_view

    monkeypatch.setattr(dashboard_view, "GENERATED_DIR", tmp_path / "configs")
    config = dashboard_view._write_scholar_config(
        {
            "name": "某经济学者",
            "affiliation": "某大学",
            "year_from": 2010,
            "year_to": 2024,
            "focus_terms": ["macroeconomics", "labor"],
            "highly_cited_h_index": 25,
        },
        "econ",
    )
    data = yaml.safe_load(config.read_text(encoding="utf-8"))
    assert data["collection"]["focus_terms"] == ["macroeconomics", "labor"]
    assert data["identity"]["highly_cited_h_index"] == 25


def test_republish_rerenders_dashboard_from_run_artifacts(tmp_path):
    """模板改动后可从同一次运行的产物重渲染看板，数字不重新计算、不引入新结论。"""
    import json

    from citation_agent import cli

    run = tmp_path / "live_demo"
    run.mkdir()
    paper = {
        "paper_id": "W1",
        "title": "Demo Paper: Testing",
        "year": 2020,
        "citation_count": 12,
    }
    (run / "run_meta.json").write_text(
        json.dumps({"profile": {"name": "测试学者", "affiliation": "某大学"}}), encoding="utf-8"
    )
    (run / "representatives.json").write_text(
        json.dumps(
            [{"paper": paper, "score": 1.5, "components": {"citations": 1.5},
              "stability": 1.0, "selected": True}]
        ),
        encoding="utf-8",
    )
    (run / "evidence.json").write_text(
        json.dumps(
            [{"evidence_id": "E01", "source_id": "src-1", "target_paper_id": "W1",
              "read_version": "v1", "location": {"section": "Intro"}, "quote": "we use Demo Paper",
              "labels": {}, "category": "method_adopt", "identity": {}, "verification_source": "pdf",
              "link": "https://example.org/p.pdf", "status": "verified", "context": "we use Demo Paper here"}]
        ),
        encoding="utf-8",
    )
    (run / "citing_papers.json").write_text(
        json.dumps([{"target": paper, "sources": [{"source_id": "src-1", "title": "Citing Work", "year": 2021}]}]),
        encoding="utf-8",
    )
    (run / "coverage.json").write_text(json.dumps({"unique_sources": 1, "in_text_evidence": 1}), encoding="utf-8")

    assert cli.main(["republish", "--run", str(run)]) == 0
    html = (run / "dashboard.html").read_text(encoding="utf-8")
    assert "测试学者 代表作影响力看板" in html
    assert "Citing Work" in html
    assert "<mark>we use Demo Paper</mark>" in html