from __future__ import annotations

from citation_agent.fulltext.parser import _clean_section_title, _looks_like_heading
from citation_agent.judgment.identity import (
    registry_title_evidence,
    title_registry_from_payload,
)
from citation_agent.judgment.titles import parse_wikidata_rows


def test_wikidata_registry_keeps_provenance_fields():
    payload = {
        "results": {
            "bindings": [
                {
                    "person": {"value": "http://www.wikidata.org/entity/Q123"},
                    "personLabel": {"value": "Jie Tang"},
                    "awardLabel": {"value": "AAAI Fellow"},
                    "employerLabel": {"value": "Tsinghua University"},
                    "date": {"value": "2023-01-01T00:00:00Z"},
                }
            ]
        }
    }
    records = parse_wikidata_rows(payload, "https://query.wikidata.org/sparql")
    assert records[0]["person_qid"] == "Q123"
    registry = title_registry_from_payload(records)
    evidence = registry_title_evidence("Jie Tang", [], registry)
    assert evidence
    item = evidence[0]
    assert item["title"] == "AAAI Fellow"
    assert item["url"] == "https://query.wikidata.org/sparql"
    assert item["year"] == "2023"
    assert item["affiliation_at_election"] == "Tsinghua University"
    assert item["person_qid"] == "Q123"


def test_default_award_ids_cover_required_categories():
    from citation_agent.judgment.titles import DEFAULT_AWARD_QIDS

    titles = set(DEFAULT_AWARD_QIDS.values())
    assert "Turing Award" in titles
    assert "IEEE Fellow" in titles
    assert "AAAS Fellow" in titles
    assert any("Nobel" in t for t in titles)
    assert any("Chinese Academy of Sciences" in t for t in titles)
    assert any("Chinese Academy of Engineering" in t for t in titles)


def test_section_title_noise_filtered():
    assert _clean_section_title("78.2 (↑3.8)") == ""
    assert _clean_section_title("Table 4: Results") == "Table 4: Results"
    assert _clean_section_title("approach, each node pair has an equal probability") == ""
    assert not _looks_like_heading("78.2 (↑3.8)")
    assert _looks_like_heading("4.1 Experiment setup")
