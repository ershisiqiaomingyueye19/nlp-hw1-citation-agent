"""B 线统计脚本的单元测试（脚本不是包，用 importlib 载入）。"""

import importlib.util
import json
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "fulltext_stats.py"
_spec = importlib.util.spec_from_file_location("fulltext_stats", _SCRIPT)
fulltext_stats = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fulltext_stats)


def _trace_record(source_id, status="fulltext", file="s.pdf", reasons=(), fixture=False, attempts=()):
    return {
        "source_id": source_id,
        "status": status,
        "file": file,
        "fixture": fixture,
        "grobid_enabled": True,
        "reason_codes": list(reasons),
        "attempts": list(attempts),
    }


def test_hit_rate_counts_only_real_runs():
    coverage = {"fulltext_attempted": 4, "fulltext_success": 2, "located": 2, "cited_but_no_context": 0}
    trace = [
        _trace_record("s1", file="s1.xml"),
        _trace_record("s2", file="s2.pdf", reasons=["grobid_unavailable"]),
        _trace_record("s3", status="no_fulltext", file="", reasons=["paywall"]),
        _trace_record("s4", status="no_fulltext", file="", reasons=["no_url"]),
        _trace_record("f1", file="f1.xml", fixture=True),
    ]
    stats = fulltext_stats.compute_hit_rate(coverage, trace)

    assert stats["fulltext_attempted"] == 4
    assert stats["fulltext_success"] == 2
    assert stats["hit_rate"] == 0.5
    assert stats["fail_reason_distribution"] == {"paywall": 1, "no_url": 1}
    assert stats["structured"]["real_fulltext_sources"] == 2
    assert stats["structured"]["tei_sources"] == 1
    assert stats["structured"]["tei_rate_of_fulltext"] == 0.5
    assert stats["structured"]["pdf_text_fallback"] == 1


def test_tei_without_anchors_is_counted_separately():
    coverage = {"fulltext_attempted": 1, "fulltext_success": 1}
    trace = [
        _trace_record("s1", file="s1.xml", reasons=["no_biblio_anchors"]),
    ]
    stats = fulltext_stats.compute_hit_rate(coverage, trace)

    assert stats["structured"]["tei_without_anchors"] == 1
    assert stats["structured"]["pdf_text_fallback"] == 0


def test_fixture_only_run_reports_zero_real_sources():
    coverage = {"fulltext_attempted": 5, "fulltext_success": 5}
    trace = [_trace_record(f"s{i}", file=f"s{i}.xml", fixture=True) for i in range(5)]
    stats = fulltext_stats.compute_hit_rate(coverage, trace)

    assert stats["structured"]["real_fulltext_sources"] == 0
    assert stats["structured"]["tei_rate_of_fulltext"] == 0.0


def test_spotcheck_flattens_location_and_is_deterministic():
    evidence = [
        {
            "evidence_id": f"E{i:02d}",
            "source_id": f"s{i}",
            "quote": f"quote {i}",
            "location": {
                "page": i,
                "paragraph": i + 1,
                "section_title": "3 Method",
                "char_start": 10 * i,
                "char_end": 10 * i + 9,
                "is_approx": True,
            },
        }
        for i in range(40)
    ]
    first = fulltext_stats.build_spotcheck(evidence, 30, 20241210)
    second = fulltext_stats.build_spotcheck(evidence, 30, 20241210)

    assert len(first) == 30
    assert first == second
    assert first[0]["page"] != ""
    assert first[0]["section_title"] == "3 Method"
    assert first[0]["char_start"] != ""
    assert "人工_定位是否正确" in first[0]


def test_spotcheck_returns_all_when_pool_is_small():
    evidence = [{"evidence_id": "E01", "source_id": "s1", "location": {"page": 2}}]
    rows = fulltext_stats.build_spotcheck(evidence, 30, 1)

    assert len(rows) == 1
    assert rows[0]["page"] == 2


def test_collect_failures_separates_no_fulltext_from_not_located():
    trace = [
        _trace_record("s1", file="s1.xml"),
        _trace_record("s2", status="no_fulltext", file="", reasons=["paywall"]),
        _trace_record("s3", file="s3.xml"),
    ]
    decisions = [
        {
            "decision_id": "D06",
            "trigger": "全文获取五跳失败",
            "observation": "s2 失败原因码: ['paywall']",
            "action": "标记 no_fulltext",
        },
        {"decision_id": "D07", "trigger": "身份核验降级", "observation": "无", "action": "无"},
    ]
    evidence = [{"evidence_id": "E01", "source_id": "s1"}]

    failures = fulltext_stats.collect_failures(trace, decisions, evidence)

    assert [item["source_id"] for item in failures["no_fulltext"]] == ["s2"]
    assert [item["source_id"] for item in failures["fulltext_but_not_located"]] == ["s3"]
    assert len(failures["decision_log_cases"]) == 1
    assert failures["decision_log_cases"][0]["reason_codes"] == ["paywall"]


def test_main_writes_all_deliverables(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "coverage.json").write_text(
        json.dumps({"fulltext_attempted": 2, "fulltext_success": 1, "located": 1}),
        encoding="utf-8",
    )
    (run_dir / "evidence.json").write_text(
        json.dumps([{"evidence_id": "E01", "source_id": "s1", "quote": "q", "location": {"page": 3}}]),
        encoding="utf-8",
    )
    (run_dir / "decisions.jsonl").write_text(
        json.dumps(
            {
                "decision_id": "D01",
                "trigger": "全文获取五跳失败",
                "observation": "s2 失败原因码: ['network']",
                "action": "标记 no_fulltext",
            },
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    trace = tmp_path / "attempts.jsonl"
    trace.write_text(
        "\n".join(
            json.dumps(record, ensure_ascii=False)
            for record in (
                _trace_record("s1", file="s1.xml"),
                _trace_record("s2", status="no_fulltext", file="", reasons=["network"]),
            )
        )
        + "\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    code = fulltext_stats.main(
        ["--run", str(run_dir), "--trace", str(trace), "--out", str(out_dir), "--sample", "5"]
    )

    assert code == 0
    assert (out_dir / "fulltext_hit_rate.json").exists()
    assert (out_dir / "locate_failures.json").exists()
    assert (out_dir / "anchor_spotcheck.csv").exists()
    assert (out_dir / "fulltext_report.md").exists()

    stats = json.loads((out_dir / "fulltext_hit_rate.json").read_text(encoding="utf-8"))
    assert stats["hit_rate"] == 0.5
    assert stats["fail_reason_distribution"] == {"network": 1}

    report = (out_dir / "fulltext_report.md").read_text(encoding="utf-8")
    assert "全文命中率" in report
    assert "锚定准确率抽检" in report


def test_main_rejects_missing_run_dir(tmp_path):
    assert fulltext_stats.main(["--run", str(tmp_path / "nope"), "--out", str(tmp_path / "o")]) == 2


def test_parse_failures_are_summarised_by_kind():
    rows = [
        {"source_id": "s1", "error": "pdf_open_failed: bad xref"},
        {"source_id": "s2", "error": "not_a_pdf"},
        {"source_id": "s3", "error": "not_a_pdf"},
        {"source_id": "s4", "error": "tei_has_no_sentences"},
    ]
    summary = fulltext_stats.summarise_parse_failures(rows)

    assert summary["count"] == 4
    assert summary["by_kind"] == {"not_a_pdf": 2, "pdf_open_failed": 1, "tei_has_no_sentences": 1}
    assert summary["sources"] == ["s1", "s2", "s3", "s4"]


def test_main_reports_parse_failures_in_outputs(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "coverage.json").write_text(json.dumps({"fulltext_attempted": 1, "fulltext_success": 1}))
    (run_dir / "evidence.json").write_text("[]")
    trace = tmp_path / "attempts.jsonl"
    trace.write_text(json.dumps(_trace_record("s1", file="s1.pdf")) + "\n")
    (tmp_path / "parse_failures.jsonl").write_text(
        json.dumps({"source_id": "s1", "file": "s1.pdf", "error": "not_a_pdf"}) + "\n"
    )

    out_dir = tmp_path / "out"
    assert fulltext_stats.main(["--run", str(run_dir), "--trace", str(trace), "--out", str(out_dir)]) == 0

    stats = json.loads((out_dir / "fulltext_hit_rate.json").read_text(encoding="utf-8"))
    assert stats["parse_failures"]["count"] == 1

    report = (out_dir / "fulltext_report.md").read_text(encoding="utf-8")
    assert "不可解析" in report
