"""人工同名判定表：same_person 采信头衔，different_person 一律不采信。"""

from __future__ import annotations

import csv
from pathlib import Path

from citation_agent.judgment.identity import (
    _norm,
    load_affiliation_overrides,
    verify_identity,
)


def _registry(name: str, affiliation: str = "") -> dict:
    record = {
        "title": "IEEE Fellow 2026",
        "affiliation_at_election": affiliation,
        "url": "https://ieee.org/fellows",
        "source": "ieee-fellows",
    }
    return {_norm(name): [record]}


def test_load_overrides_parses_verdicts(tmp_path: Path):
    path = tmp_path / "aff.csv"
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["citer", "verdict", "resolved_affiliation", "evidence_url", "evidence"])
        writer.writerow(["Bin Li", "different_person", "", "https://ieee.org/fellows", "名单记天津大学"])
        writer.writerow(["Min Zhang", "same_person", "Soochow University", "https://x", "双聘"])
        writer.writerow(["Bad Row", "unknown", "", "", ""])
    table = load_affiliation_overrides(path)
    assert set(table) == {_norm("Bin Li"), _norm("Min Zhang")}
    assert table[_norm("Min Zhang")]["verdict"] == "same_person"
    assert table[_norm("Min Zhang")]["resolved_affiliation"] == "Soochow University"


def test_missing_file_is_noop(tmp_path: Path):
    assert load_affiliation_overrides(tmp_path / "nope.csv") == {}
    assert load_affiliation_overrides(None) == {}


def test_different_person_drops_titles():
    overrides = {_norm("Bin Li"): {"verdict": "different_person", "evidence": "名单记天津大学"}}
    result = verify_identity(
        "Bin Li",
        ["Some One", "Bin Li"],
        registry=_registry("Bin Li", "Tianjin University"),
        authors_from_metadata=True,
        citer_page_text="Microsoft Mage Team",
        affiliation_overrides=overrides,
    )
    assert result.titles == []
    assert result.titles_verified is False
    assert result.titles_match == "different_person"
    assert "同名不同人" in result.evidence_quote
    assert result.relation == "team_work"


def test_same_person_confirms_without_page_affiliation():
    overrides = {
        _norm("Min Zhang"): {
            "verdict": "same_person",
            "resolved_affiliation": "Soochow University",
            "evidence": "双聘",
        }
    }
    result = verify_identity(
        "Min Zhang",
        ["Saihao Huang", "Min Zhang"],
        registry=_registry("Min Zhang", "Harbin Institute of Technology (Shenzhen)"),
        authors_from_metadata=True,
        citer_page_text="Soochow University minzhang@suda.edu.cn",
        affiliation_overrides=overrides,
    )
    assert result.titles == ["IEEE Fellow 2026"]
    assert result.titles_match == "confirmed_manual"
    assert result.affiliation == "Soochow University"
    assert "双聘" in result.evidence_quote


def test_without_override_keeps_old_behaviour():
    result = verify_identity(
        "Bin Li",
        ["Some One", "Bin Li"],
        registry=_registry("Bin Li", "Tianjin University"),
        authors_from_metadata=True,
        citer_page_text="Microsoft Mage Team",
    )
    assert result.titles == ["IEEE Fellow 2026"]
    assert result.titles_match == "unconfirmed"