import json
from pathlib import Path

import pytest

from citation_agent.agent.orchestrator import CitationAgent
from citation_agent.schemas import ScholarProfile

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "demo.yaml"


def test_offline_pipeline_end_to_end(tmp_path):
    meta = CitationAgent(CONFIG, offline=True, output_dir=tmp_path).run()

    assert meta["validation_ok"] is True
    assert meta["evidence_count"] == 5  # cite-06 没有全文，不进入证据表
    assert meta["coverage"]["no_fulltext"] == 1
    # 关键词降级判出的正向不计入正向单元，单列 heuristic_positive
    assert meta["coverage"]["positive"] == 0
    assert meta["coverage"]["heuristic_positive"] == 2
    assert meta["coverage"]["data_reuse"] == 1

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "E01" in report
    assert "未取得全文" in report or "用途未知" in report
    evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert all(row["quote_verified"] for row in evidence)
    assert (tmp_path / "validation.json").exists()
    assert (tmp_path / "decisions.jsonl").exists()


def test_preflight_rejects_placeholder_homepage(tmp_path):
    agent = CitationAgent(CONFIG, offline=False, output_dir=tmp_path)
    profile = ScholarProfile(
        name="某学者",
        homepage="https://example.org/replace-with-verified-homepage",
        affiliation="某大学",
        year_from=2018,
        year_to=2025,
        whitelist_titles=["A Representative Paper"],
    )
    with pytest.raises(RuntimeError):
        agent._preflight(profile)
