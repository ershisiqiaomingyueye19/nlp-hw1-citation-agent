"""引用锚定：ref → biblio 终判、区间引用展开、假阳性过滤。"""

from __future__ import annotations

import re

from ..schemas import CitationPoint
from ..utils.text import title_similarity, year_compatible
from .parser import ParsedDocument

_RANGE_BRACKET = re.compile(r"\[(\d+)\]\s*[-–—~]\s*\[(\d+)\]")
_RANGE_INNER = re.compile(r"\[(\d+)\s*[-–—~]\s*(\d+)\]")


def _expand_match(pattern: re.Pattern[str], text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        start, end = int(match.group(1)), int(match.group(2))
        if start > end or end - start > 50:
            return match.group(0)
        return "".join(f"[{n}]" for n in range(start, end + 1))

    return pattern.sub(repl, text)


def expand_citation_ranges(text: str) -> str:
    """`[3]-[5]` 与 `[3-5]` 展开为 `[3][4][5]`，避免假阴性。"""
    return _expand_match(_RANGE_BRACKET, _expand_match(_RANGE_INNER, text))


def locate_target_citations(
    document: ParsedDocument,
    target_title: str,
    target_year: int,
    min_similarity: float = 0.85,
    year_tolerance: int = 1,
) -> list[CitationPoint]:
    """找出所有真正指向目标论文的引用句。

    终判规则：ref 必须能解析到 biblio 条目，且条目标题相似度达标、年份兼容。
    解析不到条目的 ref（上标数字、公式编号等）一律丢弃。
    """
    points: list[CitationPoint] = []
    for sentence in document.sentences:
        for anchor in sentence.refs:
            entry = document.references.get(anchor.target_ref_id)
            if entry is None:
                continue  # 假阳性：标记无法落到参考文献条目
            if not entry.title:
                continue
            if title_similarity(entry.title, target_title) < min_similarity:
                continue
            if not year_compatible(entry.year, target_year, year_tolerance):
                continue
            is_approx = sentence.page <= 0 or not sentence.section_title
            points.append(
                CitationPoint(
                    source_id=document.source_id,
                    sentence_id=sentence.sentence_id,
                    page=sentence.page,
                    paragraph=sentence.paragraph,
                    char_start=sentence.char_start,
                    char_end=sentence.char_end,
                    section_title=sentence.section_title,
                    is_approx=is_approx,
                    matched_ref_id=anchor.target_ref_id,
                    sentence=sentence.text,
                    target_ref_id=anchor.target_ref_id,
                )
            )
            break  # 一句话只记一次，避免同一目标重复计数
    return points
