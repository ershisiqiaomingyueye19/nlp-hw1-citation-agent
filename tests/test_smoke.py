import json
from pathlib import Path

from citation_agent.agent.orchestrator import CitationAgent

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "demo.yaml"


def test_offline_pipeline_end_to_end(tmp_path):
    meta = CitationAgent(CONFIG, offline=True, output_dir=tmp_path).run()

    assert meta["validation_ok"] is True
    assert meta["evidence_count"] == 5  # cite-06 没有全文，不进入证据表
    assert meta["coverage"]["no_fulltext"] == 1
    assert meta["coverage"]["positive"] == 2
    assert meta["coverage"]["data_reuse"] == 1

    report = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "E01" in report
    assert "未取得全文" in report or "用途未知" in report
    evidence = json.loads((tmp_path / "evidence.json").read_text(encoding="utf-8"))
    assert all(row["quote_verified"] for row in evidence)
    assert (tmp_path / "validation.json").exists()
    assert (tmp_path / "decisions.jsonl").exists()
