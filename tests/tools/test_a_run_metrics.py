"""验证报告和汇报稿的数据口径，无须安装 Office 渲染依赖。"""

import csv
import json
from pathlib import Path
from runpy import run_path

import pytest

# tools 是独立脚本目录。兼容 pytest 与 python -m pytest 两种入口。
RunMetrics = run_path(str(Path(__file__).resolve().parents[2] / "tools" / "a_run_metrics.py"))["RunMetrics"]


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def folder(tmp_path):
    scope = {
        "candidates": 4,
        "states": {"confirmed": 2, "pending": 1, "excluded": 1},
        "raw": 8,
        "pairs": 6,
        "unique_sources": 5,
        "reference_total": 0,
        "replay": True,
    }
    save(tmp_path / "scope.json", scope)
    base = {
        "citations": 1,
        "corresponding": 0.5,
        "first_author": 0.5,
        "last_author": 0.5,
        "venue": 0.5,
        "focus": 0.4,
        "review": -0.2,
    }
    weights = {"base": base}
    for key in list(base)[:6]:
        for name, factor in [("+", 1.2), ("-", 0.8)]:
            weights[key + name] = {**base, key: base[key] * factor}
    save(
        tmp_path / "ranking.json",
        {
            "confirmed": 2,
            "selected": ["k1", "k2"],
            "sources_scored": {"k1": 2, "k2": 1},
            "weights": weights,
            "citations_mode": "log",
            "scored": {"OA": 2, "S2": 1},
        },
    )
    reps = [
        {
            "paper": {"title": f"T{i}", "paper_id": f"p{i}", "dedup_key": f"k{i}"},
            "score": 8 - i,
            "stability": rate,
        }
        for i, rate in [(1, 1.0), (2, 0.92)]
    ]
    save(tmp_path / "representatives.json", reps)
    with (tmp_path / "ranking.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["论文", "基准分", "稳定率", "是否入选"])
        for r in reps:
            writer.writerow([r["paper"]["title"], r["score"], r["stability"], True])
    cov = {
        "candidate_total": 8,
        "after_dedup": 6,
        "unique_sources": 5,
        "fulltext_attempted": 6,
        "fulltext_success": 5,
        "pdf_mismatch": 1,
        "no_fulltext": 1,
        "cited_but_no_context": 1,
        "located": 3,
        "judged": 2,
        "positive": 1,
        "in_text_evidence": 3,
        "in_bibliography": 1,
    }
    save(tmp_path / "coverage.json", cov)
    save(
        tmp_path / "run_meta.json",
        {
            "evidence_count": 4,
            "independent_support_units": 2,
            "selected_representatives": ["p1", "p2"],
            "coverage": cov,
            "cache": {"mode": "cache-only"},
            "validation_ok": True,
        },
    )
    save(
        tmp_path / "evidence.json",
        [
            {"target_paper_id": "p1", "category": "method_adopt", "support_unit": "s1::p1"},
            {"target_paper_id": "p1", "category": "method_extend", "support_unit": "s1::p1"},
            {"target_paper_id": "p2", "category": "background", "support_unit": "s1::p2"},
            {"target_paper_id": "p2", "category": "unclear", "support_unit": ""},
        ],
    )
    return tmp_path


def test_different_denominators(folder):
    m = RunMetrics(folder)
    assert (m.scope["candidates"], m.confirmed, m.pending, len(m.ranking)) == (4, 2, 1, 2)
    assert (m.cov["candidate_total"], m.cov["after_dedup"], m.cov["unique_sources"]) == (8, 6, 5)
    assert (len(m.evidence), len(m.in_text), m.cov["judged"]) == (4, 3, 2)
    assert m.evidence_counts("p1")["positive"] == 2
    assert m.cov["positive"] == 1
    assert m.evidence_counts("p2").total() == 1
    assert "未定义" in m.recall_note
    assert "cache-only" in m.mode and "重放" in m.mode


def test_audit_not_hardcoded(folder):
    m = RunMetrics(folder)
    assert m.stability == "0.92–1.00"
    assert "±20%" in m.scenarios and "13 组" in m.scenarios
    assert m.formula.count("×") == 7 and "-0.2×综述" in m.formula
    m.audit["weights"] = {"base": m.audit["weights"]["base"]}
    m.audit["citations_mode"] = "log_per_year"
    assert "仅基准" in m.scenarios and "年均" in m.formula
    m.scope.update(reference_total=10, reference_matched=9)
    assert "90.00%" in m.recall_note


@pytest.mark.parametrize(
    ("file", "key", "value", "message"),
    [
        ("scope", "pairs", 8, "after_dedup"),
        ("scope", "unique_sources", 6, "unique_sources"),
        ("run_meta", "evidence_count", 2, "证据条数"),
        ("run_meta", "independent_support_units", 3, "支持单元"),
        ("run_meta", "validation_ok", False, "校验失败"),
        ("coverage", "in_text_evidence", 4, "正文证据"),
        ("coverage", "positive", 5, "正向支持单元"),
        ("ranking", "selected", ["k1"], "入选作品"),
    ],
)
def test_reject_mixed_or_unvalidated_run(folder, file, key, value, message):
    src = folder / (file + ".json")
    save(src, {**json.loads(src.read_text(encoding="utf-8")), key: value})
    with pytest.raises(ValueError, match=message):
        RunMetrics(folder)


def test_collect_only_cannot_generate_final_statistics(folder):
    (folder / "coverage.json").unlink()
    with pytest.raises(FileNotFoundError, match="coverage.json"):
        RunMetrics(folder)


def test_missing_context_and_incomplete_queries(folder):
    m = RunMetrics(folder)
    assert not m.limitations
    m.scope.update(incomplete_queries=["example/S2"], failed_queries=2)
    m.in_text = []
    assert "1 项查询未翻至末页" in m.limitations
    assert "2 项查询失败" in m.limitations
    assert "引用用途未知" in m.limitations
