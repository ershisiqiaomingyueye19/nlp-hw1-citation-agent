from citation_agent.report.renderer import _conflict_refs, _high_impact_citers, evaluation_section
from citation_agent.report.validators import validate_report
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
    # 仅共同署名不能进"个人明确评价/团队工作"两组
    assert "Demo Author" in text
    assert "仅共同署名" in text
    assert "个人明确评价（计入高影响力）" in text
    assert "  - Demo Author（锚点" not in text


def test_high_impact_lists_individual_positive():
    verified = _item(
        identity={
            "name": "Alice Fellow",
            "relation": "individual_positive",
            "anchor": "orcid:s2",
            "confidence": "high",
            "titles": ["ACL Fellow 2025"],
        }
    )
    text = _high_impact_citers([verified])
    assert "个人明确评价（计入高影响力）" in text
    assert "Alice Fellow" in text
    assert "ACL Fellow 2025" in text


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
