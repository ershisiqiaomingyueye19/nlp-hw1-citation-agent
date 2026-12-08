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


def test_positive_evidence_requires_method_use():
    item = _item(labels={"object": "data", "function": "use", "stance": "positive"})
    issues = validate_report("[E01]", [item])
    assert any("对象不是 method" in issue for issue in issues)
