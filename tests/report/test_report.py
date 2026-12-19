from citation_agent.report.render.dashboard import render_dashboard
from citation_agent.report.render.markdown import (
    _conflict_refs,
    _high_impact_citers,
    coverage_table,
    evaluation_section,
    runtime_limitations,
)
from citation_agent.report.validate import validate_report
from citation_agent.schemas import EvidenceItem


def _item(**overrides) -> EvidenceItem:
    base = dict(
        evidence_id="E01",
        source_id="s1",
        target_paper_id="p1",
        read_version="published",
        location={"page": 1, "paragraph": 1},
        quote="We adopt the method.",
        labels={"object": "method", "function": "use", "stance": "positive"},
        category="method_adopt",
        identity={},
        verification_source="",
        link="https://example.org",
        status="judged",
        quote_verified=True,
    )
    base.update(overrides)
    return EvidenceItem(**base)


def test_valid_report_has_no_issues():
    assert validate_report("结论见 [E01]。", [_item()]) == []


def test_missing_evidence_id_is_reported():
    issues = validate_report("结论见 [E99]。", [_item()])
    assert any("E99" in issue for issue in issues)


def test_unverified_quote_is_reported():
    issues = validate_report("[E01]", [_item(quote_verified=False)])
    assert any("短引未通过" in issue for issue in issues)


def test_body_appendix_mismatch_is_reported():
    report = "正文见 [E01]。\n\n## 七、证据总表（附录）\n\n| E02 |"
    issues = validate_report(report, [_item()])
    assert any("正文" in issue and "附录" in issue for issue in issues)


def test_positive_evidence_requires_method_use():
    item = _item(labels={"object": "data", "function": "use", "stance": "positive"})
    issues = validate_report("[E01]", [item])
    assert any("对象不是 method" in issue for issue in issues)


def test_coverage_marker_mismatch_is_reported():
    coverage = {
        "judged": 1, "positive": 1, "data_reuse": 0,
        "background_negative": 0, "unclear": 0, "no_fulltext": 0,
    }
    report = (
        "[E01]\n<!-- coverage: judged=2; positive=1; data_reuse=0; "
        "background_negative=0; unclear=0; no_fulltext=0 -->"
    )
    issues = validate_report(report, [_item()], coverage=coverage)
    assert any("不一致" in issue for issue in issues)


def test_coverage_marker_matching_has_no_issue():
    coverage = {
        "judged": 1, "positive": 1, "data_reuse": 0,
        "background_negative": 0, "unclear": 0, "no_fulltext": 0,
    }
    report = (
        "[E01]\n<!-- coverage: judged=1; positive=1; data_reuse=0; "
        "background_negative=0; unclear=0; no_fulltext=0 -->"
    )
    assert validate_report(report, [_item()], coverage=coverage) == []


def test_evidence_id_gap_is_reported():
    items = [_item(evidence_id="E01"), _item(evidence_id="E03")]
    issues = validate_report("[E01] [E03]", items)
    assert any("不连续" in issue for issue in issues)


def test_conflict_refs_cross_reference():
    positive = _item(category="method_adopt", support_unit="s1::p1")
    negative = _item(evidence_id="E02", category="negative", support_unit="s1::p1")
    refs = _conflict_refs([positive, negative])
    assert refs["E01"] == ["E02"]
    assert refs["E02"] == ["E01"]


def test_coauthor_only_is_excluded_from_high_impact():
    coauthor = _item(
        identity={
            "name": "Demo Author",
            "relation": "coauthor_only",
            "anchor": "coauthor",
            "confidence": "high",
            "titles": [],
        }
    )
    text = _high_impact_citers([coauthor])
    # 仅共同署名不能进"已核验的正面引用者"一组
    assert "Demo Author" in text
    assert "仅共同署名" in text
    assert "已核验的正面引用者" in text
    assert "- Demo Author（锚点" not in text


def test_high_impact_lists_verified_positive_citation():
    verified = _item(
        category="method_adopt",
        judge_method="llm",
        identity={
            "name": "Alice Fellow",
            "relation": "individual_positive",
            "anchor": "orcid:s2",
            "confidence": "high",
            "titles": ["ACL Fellow 2025"],
            "titles_match": "confirmed",
            "h_index": 12,
        },
    )
    text = _high_impact_citers([verified])
    assert "已核验的正面引用者" in text
    assert "- Alice Fellow（锚点" in text
    assert "ACL Fellow 2025" in text


def test_background_only_citer_is_not_high_impact():
    background = _item(
        category="background",
        judge_method="llm",
        identity={
            "name": "Bob Reader",
            "relation": "individual_positive",
            "anchor": "orcid:s2",
            "confidence": "high",
            "titles": ["IEEE Fellow 2020"],
            "titles_match": "confirmed",
            "h_index": 60,
        },
    )
    text = _high_impact_citers([background])
    assert "- Bob Reader（锚点" not in text
    assert "仅有背景/对比/负向引用" in text


def test_positive_without_identity_gate_stays_out():
    weak = _item(
        category="method_extend",
        judge_method="llm",
        identity={
            "name": "Carol Junior",
            "relation": "individual_positive",
            "anchor": "orcid:s2",
            "confidence": "high",
            "titles": [],
            "h_index": 9,
        },
    )
    text = _high_impact_citers([weak], h_index_cutoff=40)
    assert "- Carol Junior（锚点" not in text
    assert "有正向引用但学术身份未能核验" in text
    assert "h-index=9" in text


def test_heuristic_positive_is_not_high_impact():
    heuristic = _item(
        category="method_adopt",
        judge_method="heuristic",
        identity={
            "name": "Dana Baseline",
            "relation": "individual_positive",
            "anchor": "orcid:s2",
            "confidence": "high",
            "titles": ["AAAI Fellow 2021"],
            "titles_match": "confirmed",
            "h_index": 55,
        },
    )
    text = _high_impact_citers([heuristic])
    assert "- Dana Baseline（锚点" not in text


def test_evaluation_section_shows_all_sets():
    text = evaluation_section(
        [
            {"_source": "eval_pdf_gold/eval_report.json", "n": 34, "mode": "heuristic",
             "macro_f1": 0.1333, "macro_f1_ci95": [0.0571, 0.225], "quote_fidelity": None,
             "per_class": []},
            {"_source": "eval/eval_report.json", "n": 100, "mode": "heuristic",
             "macro_f1": 0.7454, "macro_f1_ci95": [0.647, 0.821], "quote_fidelity": None,
             "per_class": []},
        ]
    )
    assert "eval_pdf_gold/eval_report.json" in text
    assert "eval/eval_report.json" in text
    assert "0.1333" in text and "0.7454" in text
    assert "不适用" in text
    assert "关键词基线" in text


def test_evidence_ids_stay_ordered_past_ninety_nine():
    """102 条证据时编号必须仍按数值顺序：E01…E99,E100 的字典序会乱。"""
    from citation_agent.schemas import new_evidence_id

    ids = [new_evidence_id(i) for i in range(1, 103)]
    assert ids[:2] == ["E001", "E002"]
    assert ids[-1] == "E102"
    assert sorted(ids) == ids  # 字典序 == 数值序，校验器不会报"编号不连续"


def test_selection_rule_renders_from_coverage_and_never_crashes():
    """规则文案随口径变：dict 形式的口径也要能渲染，旧产物缺字段时给兜底而不是抛。"""
    from citation_agent.report.render.markdown import selection_rule

    cov = {
        "selection_label": "分数 ≥ 6.0",
        "selection_cutoff": {"cutoff": "score", "score_floor": 6.0},
        "selection_band_diag": {"OA": {"cutoff": "score", "score_floor": 6.0, "size": 4}},
        "selection_stability_threshold": 0.66,
        "representative_count": 4,
    }
    text = selection_rule(cov)
    assert "分数 ≥ 6.0" in text and "**4 篇**" in text and "0.66" in text
    assert "篇数是结果而不是输入" in text
    assert "未记录口径" in selection_rule({})


def test_publish_writes_the_documented_deliverable_names(tmp_path):
    """产物文件名是交付契约：report.md / report.html / dashboard.html。

    重构时曾把 report.html 误改成 report.render.html，渲染照常成功、单测全绿，
    只有打开目录才发现名字变了；这里把名字钉死。
    """
    from pathlib import Path

    from citation_agent.report.publish import write_publications
    from citation_agent.report.render import markdown as markdown_mod
    from citation_agent.schemas import ScholarProfile

    template = Path(markdown_mod.__file__).with_name("template.md")

    class _Config(dict):
        def get(self, key, default=None):
            node = self
            for part in key.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return node

    write_publications(
        profile=ScholarProfile(name="测试学者", affiliation="测试机构", year_from=2015, year_to=2026),
        representatives=[],
        evidence=[],
        sources=[],
        coverage={},
        decisions=[],
        config=_Config(),
        template=template,
        output_dir=tmp_path,
        project_root=tmp_path,
    )

    names = {p.name for p in tmp_path.iterdir()}
    assert {"report.md", "report.html", "dashboard.html"} <= names
    assert "report.render.html" not in names


def test_publish_reads_cache_usage_written_before_the_report(tmp_path):
    """「运行时局限」里的缓存数字必须真的是本轮的。

    2026-12-17 发现：cache_usage.json 在报告之后才落盘，publish 读不到，
    于是报告里只剩一句静态的模板说明，一次数字都没有——等于没有交代。
    这里锁住"文件在 → 报告里就有数字"这条链路。
    """
    import json
    from pathlib import Path

    from citation_agent.report.publish import write_publications
    from citation_agent.report.render import markdown as markdown_mod
    from citation_agent.schemas import ScholarProfile

    template = Path(markdown_mod.__file__).with_name("template.md")

    class _Cfg(dict):
        def get(self, key, default=None):
            node = self
            for part in key.split("."):
                if not isinstance(node, dict) or part not in node:
                    return default
                node = node[part]
            return node

    (tmp_path / "cache_usage.json").write_text(
        json.dumps(
            {
                "mode": "cache-only",
                "mode_label": "仅用缓存（不联网）",
                "llm_mode": "auto",
                "llm_live_calls": 254,
                "llm_cache_hits": 22,
                "http_live_requests": 0,
                "http_cache_hits": 401,
                "http_stale_fallbacks": 190,
                "http_cache_misses": 103,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    write_publications(
        profile=ScholarProfile(name="测试学者", affiliation="测试机构", year_from=2015, year_to=2026),
        representatives=[],
        evidence=[],
        sources=[],
        coverage={},
        decisions=[],
        config=_Cfg(),
        template=template,
        output_dir=tmp_path,
        project_root=tmp_path,
    )

    text = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "本次联网成功 0 次请求" in text
    assert "判定调用口径" in text and "254" in text


def test_runtime_limitations_declares_cache_mode_and_fallbacks():
    """缓存口径必须写进报告局限：读者要能判断这批数字是不是本次抓的。"""
    text = runtime_limitations(
        [],
        {"no_fulltext": 0, "unclear": 0},
        cache={
            "mode": "cache-only",
            "http_live_requests": 0,
            "http_cache_hits": 0,
            "http_stale_fallbacks": 120,
            "http_cache_misses": 3,
        },
    )
    assert "仅用缓存" in text
    assert "120" in text and "3" in text
    assert "按既有论文数据运行" in text, "复用既有数据时必须写明这一轮没有再发检索请求"


def test_runtime_limitations_keeps_network_mode_neutral():
    """默认的联网优先不该背"非默认"的声明，否则每份报告都在自我否定。"""
    text = runtime_limitations(
        [],
        {"no_fulltext": 0, "unclear": 0},
        cache={"mode": "network", "http_live_requests": 88, "http_cache_hits": 0, "http_stale_fallbacks": 2},
    )
    assert "联网优先" in text and "88" in text
    assert "非默认缓存口径" not in text


def _dashboard(coverage: dict) -> str:
    return render_dashboard(
        profile={"name": "测试学者", "affiliation": "测试机构"},
        representatives=[],
        evidence=[],
        sources=[],
        coverage=coverage,
    )


def test_dashboard_drops_title_ring_when_no_registry_loaded():
    """名册一份没取到时分母是 0，画成 0% 会被读成"引用者都没头衔"，宁可不画。"""
    html = _dashboard({"titled_sources": 0, "titled_name_only": 0, "titles_registry_lists": 0})
    assert "头衔已确认" not in html
    assert "头衔未核验" in html
    assert "一份也没取到" in html


def test_dashboard_draws_title_ring_when_registry_hit():
    html = _dashboard({"titled_sources": 3, "titled_name_only": 2, "titles_registry_lists": 2})
    assert "头衔已确认" in html
    assert "头衔未核验" not in html


def test_coverage_table_explains_zero_titles():
    empty = coverage_table({"titled_sources": 0, "titled_name_only": 0, "titles_registry_lists": 0})
    assert "不是“施引者都没有 Fellow/院士头衔”" in empty
    hit = coverage_table({"titled_sources": 3, "titled_name_only": 0, "titles_registry_lists": 2})
    assert "不是“施引者都没有" not in hit
