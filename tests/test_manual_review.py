"""人工复核表：待核要点标注、回填结论的解析与改判台账。"""

from __future__ import annotations

import csv
from types import SimpleNamespace

from citation_agent.report import review as manual_review


def _item(**over):
    base = dict(
        evidence_id="E7",
        target_paper_id="p1",
        source_id="src-1",
        category="positive_support",
        confidence="high",
        location={"page": 5, "paragraph": 2},
        quote=(
            "we adopt two representative graph-based models RAT-SQL and LGESQL as our base systems, "
            "and further extend LGESQL to the context-dependent schema linking setting where the "
            "database schema is partially omitted from the input question"
        ),
        identity={"relation": "host_confirmed"},
        is_approx=False,
        judge_mode="llm",
    )
    base.update(over)
    return SimpleNamespace(**base)


def test_sheet_flags_risky_items_and_marks_clean_ones():
    rows = manual_review.build_rows(
        [
            _item(),
            _item(
                evidence_id="E8",
                is_approx=True,
                quote="as the downstream",
                location={"page": 3, "quote_verified": False},
                identity={"relation": "unverified"},
                judge_mode="heuristic",
            ),
        ],
        {"p1": "Schema-Guided DST"},
    )
    clean, risky = rows
    assert clean[1] == "Schema-Guided DST" and clean[5] == "p.5/¶2"
    assert "回查原文确认" in clean[7], "正向结论一律要求人工回查原文"
    assert "近似" not in clean[7] and "未核验" not in clean[7]
    checks = risky[7]
    for expected in ("近似匹配", "短引未能", "身份未核验", "关键词降级"):
        assert expected in checks


def test_sheet_does_not_overwrite_human_work(tmp_path):
    first = manual_review.write_sheet(tmp_path, [_item()])
    assert first.name == manual_review.SHEET_NAME
    (tmp_path / manual_review.SHEET_NAME).write_text("人工已填\n", encoding="utf-8")
    second = manual_review.write_sheet(tmp_path, [_item()])
    assert second.name == "review_evidence.generated.csv"
    assert (tmp_path / manual_review.SHEET_NAME).read_text(encoding="utf-8") == "人工已填\n"


def test_summary_splits_kept_changed_and_pending():
    rows = [
        {"编号": "E1", manual_review.VERDICT_COLUMN: "维持", manual_review.REASON_COLUMN: ""},
        {"编号": "E2", manual_review.VERDICT_COLUMN: "改判为背景", manual_review.REASON_COLUMN: "短引指向另一篇"},
        {"编号": "E3", manual_review.VERDICT_COLUMN: "", manual_review.REASON_COLUMN: ""},
    ]
    stats = manual_review.summarize(rows)
    assert (stats["kept"], stats["changed"], stats["pending"]) == (1, 1, 1)
    assert [row["编号"] for row in stats["changed_rows"]] == ["E2"]


def test_markdown_lists_manual_corrections_with_reason(tmp_path):
    path = tmp_path / manual_review.SHEET_NAME
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(manual_review.HEADER)
        writer.writerow(["E24", "SciEval", "src-3", "negative", "medium", "p.7", "…", "无", "改判", "短引未点名目标系统"])
        writer.writerow(["E33", "LGESQL", "src-4", "positive_support", "high", "p.3", "…", "无", "维持", ""])
    text = manual_review.render_markdown(manual_review.read_sheet(tmp_path))
    assert "已回填结论：2 条" in text
    assert "| E24 | SciEval | negative | medium | 改判 | 短引未点名目标系统 |" in text
    assert "E33" in text
