"""启动台：先出面板再抓取，不预设学者、不自动开跑。"""

from __future__ import annotations

import yaml

from citation_agent import web
from citation_agent.web.launcher import render_launcher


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


def test_filled_defaults_still_count_as_the_default_scholar(tmp_path, monkeypatch):
    """点「填入默认学者」再开跑，不能当成换人：否则每次另起目录、复用不到已下载全文。"""
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    base = web._yaml_defaults()
    payload = {
        "name": base["name"],
        "affiliation": base["affiliation"],
        "homepage": base["homepage"],
        "orcid": base["orcid"],
        "year_from": base["year_from"],
        "year_to": base["year_to"],
    }
    args, config, out = web._build_command(payload)
    assert config == web.state.DEFAULT_CONFIG
    assert out.parent == tmp_path / "outputs"
    assert out.name.startswith("live_chenlu")


def test_job_status_accepts_full_path(tmp_path):
    """面板轮询传的是绝对路径，任务表用目录名做键；两种写法都要能查到。"""

    class _Running:
        def poll(self):
            return None

    out = tmp_path / "live_demo_1217"
    out.mkdir()
    key = out.name
    web.state.JOBS[key] = {
        "kind": "run",
        "dir": out,
        "proc": _Running(),
        "started": "2026-12-17 01:00",
        "log": out / "run.log",
        "mode": "online",
        "config": "configs/chenlu.yaml",
        "scholar": "陈露",
    }
    try:
        assert web.job_status(str(out))["id"] == key
        assert web.job_status(key)["id"] == key
        assert web.job_status("不存在")["error"]
    finally:
        web.state.JOBS.clear()


def test_representative_picker_sits_on_the_first_screen():
    """代表作怎么选必须在首屏可见，不能藏进"高级选项"折叠区。"""
    html = render_launcher({"name": "陈露"}, [{"name": "live_a", "evidence": 1}], {})
    assert 'id="rmode"' in html and 'id="rcut"' in html and 'id="stab"' in html
    advanced = html.index('<details class="advanced"')
    assert html.index('id="rmode"') < advanced
    assert html.index('id="rcut"') < advanced
    assert html.index('id="stab"') < advanced
    # 三个口径都要在下来框里，默认项写清留空即 6.0
    assert "分数门槛以上" in html and "分数前 N 名" in html and "分数自然断点" in html
    assert "留空=6.0" in html
    # 切换口径时占位符与提示要跟着变，否则同一格是分数还是篇数没人说得清
    assert "function syncCut()" in html
    assert "addEventListener('change', syncCut)" in html


def test_representative_mode_and_cut_reach_the_cli(tmp_path, monkeypatch):
    """界面选"分数门槛/前 N 名"要真的传到 CLI，而不是只改界面。"""
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    base = web._yaml_defaults()
    payload = {
        "name": base["name"],
        "affiliation": base["affiliation"],
        "homepage": base["homepage"],
        "orcid": base["orcid"],
    }
    args, _c, _o = web._build_command({**payload, "repr_mode": "score", "repr_cut": 6.2})
    assert args[args.index("--repr-mode") + 1] == "score"
    assert args[args.index("--repr-cut") + 1] == "6.2"
    args, _c, _o = web._build_command({**payload, "repr_mode": "rank", "repr_cut": 4})
    assert args[args.index("--repr-cut") + 1] == "4"  # 名次传整数，命令行更干净
    # 默认（只选自然断点）不传任何篇数/门槛
    args, _c, _o = web._build_command({**payload, "repr_mode": "band"})
    assert "--repr-cut" not in args


def test_representative_cut_is_validated():
    base = web._yaml_defaults()
    payload = {
        "name": base["name"],
        "affiliation": base["affiliation"],
        "homepage": base["homepage"],
        "orcid": base["orcid"],
    }
    assert web._validate_payload({**payload, "repr_mode": "top"}) == (
        "代表作选法只有三种：自然断点、分数门槛、前 N 名"
    )
    assert web._validate_payload({**payload, "repr_mode": "score", "repr_cut": 40}) == (
        "分数门槛需在 0 到 30 之间"
    )
    assert web._validate_payload({**payload, "repr_mode": "rank", "repr_cut": 2.5}) == (
        "前 N 名需是 1 到 20 的整数"
    )
    assert web._validate_payload({**payload, "repr_mode": "rank", "repr_cut": 4}) == ""
    assert web._validate_payload({**payload, "repr_mode": "band"}) == ""


def test_stability_threshold_from_panel_becomes_a_cli_flag(tmp_path, monkeypatch):
    """代表作入选靠打分标准：面板只给稳定率门槛，不再给"篇数"。"""
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    base = web._yaml_defaults()
    args, _config, _out = web._build_command(
        {
            "name": base["name"],
            "affiliation": base["affiliation"],
            "homepage": base["homepage"],
            "orcid": base["orcid"],
            "year_from": 2015,
            "year_to": 2026,
            "stability_threshold": 0.8,
        }
    )
    assert "--stability-threshold" in args
    assert args[args.index("--stability-threshold") + 1] == "0.8"
    assert "--top-k" not in args  # 篇数不再从面板传，由分数断点决定


def test_stability_threshold_is_validated():
    base = web._yaml_defaults()
    payload = {
        "name": base["name"],
        "affiliation": base["affiliation"],
        "homepage": base["homepage"],
        "orcid": base["orcid"],
    }
    assert web._validate_payload({**payload, "stability_threshold": -0.1}) == (
        "代表作稳定率门槛需在 0 到 1 之间"
    )
    assert web._validate_payload({**payload, "stability_threshold": 1.2}) == (
        "代表作稳定率门槛需在 0 到 1 之间"
    )
    assert web._validate_payload({**payload, "stability_threshold": 0.66}) == ""


def test_start_job_reuses_running_job(tmp_path, monkeypatch):
    """同一学者已在跑时再点开始分析：接到原任务上，不再起第二个进程。"""
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(web.state, "GENERATED_DIR", tmp_path / "configs")
    payload = {
        "name": "测试学者甲",
        "affiliation": "某某大学",
        "homepage": "https://example.org/a",
        "orcid": "",
        "year_from": 2019,
        "year_to": 2026,
    }
    _args, config, out = web._build_command(payload)

    class _Running:
        def poll(self):
            return None

        pid = 4321

    web.state.JOBS["live_running"] = {
        "kind": "run",
        "dir": tmp_path / "outputs" / "live_running",
        "proc": _Running(),
        "started": "2026-12-17 01:00",
        "log": tmp_path / "outputs" / "live_running" / "run.log",
        "mode": "online",
        "config": str(config),
        "scholar": payload["name"],
    }
    try:
        result = web.start_job(payload)
        assert result.get("reused") is True
        assert result["job_id"] == "live_running"
        assert result["pid"] == 4321
        assert not out.exists()
    finally:
        web.state.JOBS.clear()


def test_only_one_launcher_bat():
    """根目录只留一个一键入口：两个用途相同的 bat 最后一定各改各的。"""
    from citation_agent.paths import PROJECT_ROOT

    bats = sorted(p.name for p in PROJECT_ROOT.glob("*.bat"))
    assert bats == ["open_dashboard.bat"], bats


def test_build_command_uses_default_config_for_chen_lu(tmp_path, monkeypatch):
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    args, config, out = web._build_command(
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
    assert config == web.state.DEFAULT_CONFIG
    assert "--corpus" in args and "online" in args
    assert "--year-from" in args and "2018" in args
    assert out.name.startswith("live_chen_lu") or out.name.startswith("live_")


def test_build_command_writes_config_for_other_scholar(tmp_path, monkeypatch):
    monkeypatch.setattr(web.state, "OUTPUT_ROOT", tmp_path / "outputs")
    monkeypatch.setattr(web.state, "GENERATED_DIR", tmp_path / "configs")
    args, config, out = web._build_command(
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
    assert "error" in web.start_job({"name": ""})
    # 只给姓名、没有任何消歧线索：拒绝
    assert "error" in web.start_job({"name": "张三"})
    assert "error" in web.start_job(
        {"name": "张三", "homepage": "https://x", "year_from": 2026, "year_to": 2015}
    )
    # 姓名 + 机构是合理的最小信息范围：允许开跑（由 preflight 记降级告警）
    assert "error" not in web._validate_payload({"name": "张三", "affiliation": "某大学"})


def test_other_scholar_config_does_not_inherit_template_identity(tmp_path, monkeypatch):
    """换学者时不得继承模板里陈露的主页/ORCID/署名词形/领域词，否则会张冠李戴。"""
    from citation_agent import web

    monkeypatch.setattr(web.state, "GENERATED_DIR", tmp_path / "configs")
    config = web._write_scholar_config(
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
    from citation_agent import web

    monkeypatch.setattr(web.state, "GENERATED_DIR", tmp_path / "configs")
    config = web._write_scholar_config(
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

def test_log_tail_reads_both_encodings(tmp_path):
    """日志面板不能因为编码猜错就变乱码。

    子进程写 stdout 的编码由它自己的环境决定：带 PYTHONUTF8 是 UTF-8，
    不带就是 Windows 的 cp936。历史上正是这两者不一致，页面才显示成一片"���"。
    """
    from citation_agent.web.jobs import _log_tail

    text = "抓取与判定中：OpenAlex=200 SemanticScholar=429\n"
    gbk = tmp_path / "gbk.log"
    gbk.write_bytes(text.encode("cp936"))
    utf8 = tmp_path / "utf8.log"
    utf8.write_bytes(text.encode("utf-8"))

    assert _log_tail(gbk) == text
    assert _log_tail(utf8) == text
    assert _log_tail(tmp_path / "missing.log") == ""


def test_launcher_spawns_child_with_utf8_stdout():
    """起子进程时必须显式钉住 UTF-8，否则 Windows 上按 cp936 落盘。"""
    import inspect

    from citation_agent.web import jobs

    source = inspect.getsource(jobs)
    assert source.count('env["PYTHONUTF8"] = "1"') == 2
    assert source.count('env["PYTHONIOENCODING"] = "utf-8"') == 2
