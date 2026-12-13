import csv
import json

from citation_agent.ingestion.manual_corpus import load_manual_corpus
from citation_agent.schemas import ScholarProfile


def _profile() -> ScholarProfile:
    return ScholarProfile(
        name="陈露",
        homepage="https://example.edu/x",
        affiliation="上海交通大学",
        year_from=2015,
        year_to=2026,
        whitelist_titles=["LGESQL"],
    )


def _write_csv(path, rows):
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def _setup(tmp_path, health_rows):
    fulltext = tmp_path / "fulltext"
    fulltext.mkdir()
    for name in ("a.pdf", "b.pdf", "c.pdf", "d.pdf"):
        (fulltext / name).write_bytes(b"%PDF-1.4\n")
    citlist = tmp_path / "downloads.csv"
    _write_csv(
        citlist,
        [
            {"rep": "lgesql", "idx": "1", "title": "Paper A", "year": "2024", "status": "ok", "file": "a.pdf"},
            {"rep": "lgesql", "idx": "2", "title": "Paper B", "year": "2024", "status": "ok", "file": "b.pdf"},
            # 与 b 同标题（版本重复），应被 dedup 合并
            {"rep": "lgesql", "idx": "3", "title": "Paper B", "year": "2024", "status": "manual_ok", "file": "c.pdf"},
            # 结构损坏：必须单列，不进成功获取
            {"rep": "lgesql", "idx": "4", "title": "Paper D", "year": "2024", "status": "ok", "file": "d.pdf"},
            # 状态不合格
            {"rep": "lgesql", "idx": "5", "title": "Paper E", "year": "2024", "status": "fail", "file": "a.pdf"},
        ],
    )
    health = tmp_path / "pdf_health.json"
    health.write_text(json.dumps(health_rows, ensure_ascii=False), encoding="utf-8")
    return citlist, fulltext, health


def test_manual_corpus_filters_corrupt_and_dedups(tmp_path):
    citlist, fulltext, health = _setup(
        tmp_path,
        [
            {"file": "a.pdf", "has_eof": True, "err": ""},
            {"file": "b.pdf", "has_eof": True, "err": ""},
            {"file": "c.pdf", "has_eof": True, "err": ""},
            {"file": "d.pdf", "has_eof": False, "err": "Stream has ended unexpectedly"},
        ],
    )
    manual = {
        "citlist": str(citlist),
        "fulltext_dir": str(fulltext),
        "health": str(health),
        "representatives": {
            "lgesql": {"title": "LGESQL", "year": 2021, "doi": "10.1/x"},
        },
    }
    corpus = load_manual_corpus(manual, _profile())
    assert corpus.stats["rows_total"] == 5
    assert corpus.stats["status_rejected"] == 1
    assert corpus.stats["pdf_corrupt"] == 1
    # a + b（c 与 b 同标题合并）→ 2 条可用来源
    assert corpus.stats["rows_usable"] == 2
    paper, sources = corpus.pairs[0]
    assert paper.paper_id == "rep-lgesql"
    assert len(sources) == 2
    assert "lgesql-01" in {s.source_id for s in sources}
    assert set(corpus.fixture_map) >= {"lgesql-01"}
    assert corpus.representatives[0].selected is True


def test_manual_corpus_without_authors_sidecar_leaves_authors_empty(tmp_path):
    citlist, fulltext, health = _setup(tmp_path, [{"file": "a.pdf", "has_eof": True, "err": ""}])
    manual = {
        "citlist": str(citlist),
        "fulltext_dir": str(fulltext),
        "health": str(health),
        "representatives": {"lgesql": {"title": "LGESQL", "year": 2021}},
    }
    corpus = load_manual_corpus(manual, _profile())
    authors = {s.source_id: s.authors for s in corpus.pairs[0][1]}
    # 没有侧表就不臆测作者：一律为空，身份核验自然落到 unverified
    assert all(not names for names in authors.values())


def test_manual_corpus_reads_authors_sidecar(tmp_path):
    citlist, fulltext, health = _setup(tmp_path, [{"file": "a.pdf", "has_eof": True, "err": ""}])
    sidecar = tmp_path / "authors.csv"
    _write_csv(sidecar, [{"rep": "lgesql", "idx": "1", "authors": "Alice Zhang; Bob Li"}])
    manual = {
        "citlist": str(citlist),
        "fulltext_dir": str(fulltext),
        "health": str(health),
        "authors_csv": str(sidecar),
        "representatives": {"lgesql": {"title": "LGESQL", "year": 2021}},
    }
    corpus = load_manual_corpus(manual, _profile())
    sources = {s.source_id: s for s in corpus.pairs[0][1]}
    assert sources["lgesql-01"].authors == ["Alice Zhang", "Bob Li"]
