"""全文库的"长期存档"形态：按学者/年份的浏览视图 + catalog 筛选。

这几项守的是用户在意的两件事：
1. 库按"论文"与"学者/年份"组织，不按"哪次运行"组织；
2. 浏览视图只是第二个名字（硬链接），删正文时不会留下占盘的孤儿。
"""

from __future__ import annotations

from pathlib import Path

from citation_agent.fulltext import library
from citation_agent.schemas import CitationSource


def _source(source_id: str, title: str, year: int) -> CitationSource:
    return CitationSource(
        source_id=source_id,
        title=title,
        year=year,
        doi="",
        url="https://example.org/x.pdf",
    )


def _put(tmp_path: Path, source_id: str, scholar: str, title: str, year: int) -> None:
    pdf = tmp_path / f"{source_id}.pdf"
    pdf.write_bytes(b"%PDF-1.4 " + b"x" * 200)
    library.upsert(tmp_path, _source(source_id, title, year), pdf, scholar=scholar, run_id="run_x")


def test_upsert_creates_scholar_year_view(tmp_path: Path) -> None:
    _put(tmp_path, "src-aaaa1111", "陈露", "SciInstruct: a training series", 2024)
    made = list((tmp_path / "by-scholar" / "陈露" / "2024").glob("SciInstruct*--aaaa1111.pdf"))
    assert len(made) == 1
    assert made[0].parent.parent.name == "陈露"
    assert made[0].parent.name == "2024"
    # 同一份数据，不是复制
    assert made[0].stat().st_ino == (tmp_path / "src-aaaa1111.pdf").stat().st_ino


def test_catalog_filters_by_scholar_and_year(tmp_path: Path) -> None:
    _put(tmp_path, "src-bb", "陈露", "Older paper", 2016)
    _put(tmp_path, "src-cc", "陈露", "Newer paper", 2024)
    _put(tmp_path, "src-dd", "张伟", "Other scholar paper", 2024)
    built = library.build_catalog(tmp_path)
    assert built["items"] == 3
    assert (tmp_path / library.CATALOG_CSV).is_file()
    assert (tmp_path / library.CATALOG_JSON).is_file()

    only_chen = library.query(tmp_path, scholar="陈露")
    assert len(only_chen) == 2
    recent = library.query(tmp_path, scholar="陈露", year_from=2020)
    assert [row["source_id"] for row in recent] == ["src-cc"]
    assert library.query(tmp_path, text="other")[0]["source_id"] == "src-dd"


def test_prune_removes_view_link_so_space_is_freed(tmp_path: Path) -> None:
    _put(tmp_path, "src-ee", "陈露", "Prunable paper", 2019)
    view = library.view_path(tmp_path, "src-ee", scholar="陈露", year=2019, title="Prunable paper")
    assert view.with_suffix(".pdf").exists()

    result = library.prune(tmp_path, max_mb=0)
    assert result["items"] == 1
    assert not (tmp_path / "src-ee.pdf").exists()
    assert not view.with_suffix(".pdf").exists()
    assert library.entries(tmp_path) == []


def test_assign_scholar_only_fills_empty(tmp_path: Path) -> None:
    _put(tmp_path, "src-ff", "", "Untagged paper", 2020)
    _put(tmp_path, "src-gg", "张伟", "Tagged paper", 2021)
    result = library.assign_scholar(tmp_path, "陈露")
    assert result["updated"] == 1
    assert library.load_meta(tmp_path, "src-ff")["scholar"] == "陈露"
    assert library.load_meta(tmp_path, "src-gg")["scholar"] == "张伟"
