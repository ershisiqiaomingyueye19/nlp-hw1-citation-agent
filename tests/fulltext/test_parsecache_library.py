"""解析缓存与全文库的行为测试：只验证"复用不改结果、清理不越界"。"""

from __future__ import annotations

import json
from pathlib import Path

from citation_agent.fulltext import library, parsecache
from citation_agent.fulltext.parser import (
    ParsedDocument,
    RefAnchor,
    RefEntry,
    SpanSentence,
)


def _document(source_id: str = "src-x") -> ParsedDocument:
    sentence = SpanSentence(
        sentence_id=1,
        text="We follow LGESQL [12] in the encoder design.",
        section_title="Method",
        paragraph=2,
        page=3,
        char_start=10,
        char_end=54,
        refs=[RefAnchor(target_ref_id="12", marker="[12]")],
    )
    return ParsedDocument(
        source_id=source_id,
        sentences=[sentence],
        references={"12": RefEntry(ref_id="12", title="LGESQL", authors=["A"], year=2021, raw="[12]")},
        structured=True,
        text="We follow LGESQL [12] in the encoder design.",
        title="A paper",
    )


def test_round_trip_keeps_every_field(tmp_path: Path) -> None:
    document = _document()
    parsecache.store(tmp_path / "src-x.pdf", document, backfill=True)
    # store 需要真实文件才落盘，这里直接走序列化/反序列化验证结构
    raw = parsecache.dumps(document, backfill=True)
    restored, backfill = parsecache.loads(raw)
    assert backfill is True
    assert restored.text == document.text
    assert restored.title == document.title
    assert restored.sentences[0].page == 3
    assert restored.sentences[0].refs[0].marker == "[12]"
    assert restored.references["12"].year == 2021


def test_backfill_flag_mismatch_is_a_miss(tmp_path: Path) -> None:
    pdf = tmp_path / "src-y.pdf"
    pdf.write_bytes(b"%PDF-1.4 dummy")
    parsecache.store(pdf, _document(), backfill=True)
    assert parsecache.load(pdf, backfill=True) is not None
    assert parsecache.load(pdf, backfill=False) is None


def test_changed_content_invalidates(tmp_path: Path) -> None:
    pdf = tmp_path / "src-z.pdf"
    pdf.write_bytes(b"%PDF-1.4 one")
    parsecache.store(pdf, _document(), backfill=True)
    assert parsecache.load(pdf) is not None
    pdf.write_bytes(b"%PDF-1.4 two, different bytes")
    assert parsecache.load(pdf) is None


def test_head_text_comes_from_cache(tmp_path: Path, monkeypatch) -> None:
    pdf = tmp_path / "src-h.pdf"
    pdf.write_bytes(b"%PDF-1.4 head")
    parsecache.store(pdf, _document(), backfill=True)
    assert parsecache.head_text(pdf).startswith("We follow LGESQL")


def test_library_stats_and_prune(tmp_path: Path) -> None:
    root = tmp_path / "fulltext"
    root.mkdir()
    for name in ("src-a", "src-b"):
        (root / f"{name}.pdf").write_bytes(b"x" * 1024)
        meta = root / "meta" / f"{name}.json"
        meta.parent.mkdir(exist_ok=True)
        meta.write_text(
            json.dumps(
                {
                    "source_id": name,
                    "title": f"paper {name}",
                    "year": 2021,
                    "first_seen": 1.0,
                    "last_used": 1.0,
                }
            ),
            encoding="utf-8",
        )
    stats = library.stats(root)
    assert stats["items"] == 2
    assert stats["with_meta"] == 2

    preview = library.prune(root, older_than_days=1, dry_run=True)
    assert preview["items"] == 2
    assert (root / "src-a.pdf").exists()

    done = library.prune(root, older_than_days=1)
    assert done["items"] == 2
    assert not (root / "src-a.pdf").exists()
    assert not (root / "meta" / "src-a.json").exists()


def test_download_url_skips_grobid_and_local_paths(tmp_path: Path) -> None:
    root = tmp_path / "fulltext"
    root.mkdir()
    rows = [
        {
            "source_id": "src-a",
            "attempts": [
                {"strategy": "s2_open_access_pdf", "url": "https://arxiv.org/pdf/2101.00001.pdf",
                 "status": "success"},
                {"strategy": "cache", "url": str(root / "src-a.pdf"), "status": "success"},
                {"strategy": "grobid_tei", "url": "http://127.0.0.1:8070/api/processFulltextDocument",
                 "status": "success"},
            ],
        },
        {
            "source_id": "src-b",
            "attempts": [
                {"strategy": "cache", "url": str(root / "src-b.pdf"), "status": "success"},
            ],
        },
    ]
    (root / "attempts.jsonl").write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n",
        encoding="utf-8",
    )
    meta = root / "meta" / "src-b.json"
    meta.parent.mkdir()
    meta.write_text(
        json.dumps({"source_id": "src-b", "url": "https://aclanthology.org/2023.acl-long.1.pdf"}),
        encoding="utf-8",
    )
    # 取全文命中缓存时，成功地址是磁盘路径；所读版本要回到当初的下载地址
    assert library.download_url(root, "src-a") == "https://arxiv.org/pdf/2101.00001.pdf"
    assert library.download_url(root, "src-b") == "https://aclanthology.org/2023.acl-long.1.pdf"
    assert library.download_url(root, "src-missing") == ""
