"""引用锚定：ref → biblio 终判、区间引用展开、假阳性过滤。"""

from __future__ import annotations

import re

from ..schemas import CitationPoint
from ..utils.text import title_similarity, year_compatible
from .parser import ParsedDocument

_RANGE_BRACKET = re.compile(r"\[(\d+)\]\s*[-–—~]\s*\[(\d+)\]")
_RANGE_INNER = re.compile(r"\[(\d+)\s*[-–—~]\s*(\d+)\]")
# 正文引用标记：方括号数字（可含逗号/区间），如 [4]、[12, 15]、[3]-[5]
_MARKER = re.compile(r"\[\d+(?:\s*[,–-]\s*\d+)*\]")
# 作者—年份标记，如 (Cao et al., 2021)、(Chen et al. 2021)、(Cao and Yu, 2021)
_AUTHOR_YEAR = re.compile(
    r"\(\s*([A-Z][A-Za-z'’\-]{1,20})"
    r"(?:\s+et\s+al\.?|\s+and\s+[A-Z][A-Za-z'’\-]{1,20})?"
    r"[^()]{0,60}?(?:19|20)\d{2}[a-z]?\s*\)"
)


def _surname(name: str) -> str:
    tokens = [t for t in re.split(r"\s+", name.strip()) if t]
    return tokens[-1].lower() if tokens else ""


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


def _title_keys(title: str) -> list[str]:
    """定位关键词：标题冒号前的简称 + 完整标题。"""
    keys: list[str] = []
    head = title.split(":")[0].strip()
    if 3 <= len(head) <= 40:
        keys.append(head)
    if len(title) >= 8:
        keys.append(title)
    return keys


def _keyword_in(sentence: str, key: str) -> bool:
    pattern = r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])"
    return re.search(pattern, sentence, re.IGNORECASE) is not None


def _looks_like_table(text: str) -> bool:
    """表格/数值行过滤：PDF 纯文本常把表头与数字串当句子，不能当引用语境。"""
    if len(text) > 900:
        return True
    if text.count("|") >= 2 or text.count("✓") >= 2:
        return True
    digits = sum(1 for ch in text if ch.isdigit()) / max(len(text), 1)
    if digits > 0.12:
        return True
    # 一行里堆了多个引用标记、数字又偏多，基本是表格行（如 "A [1,2] B [3] C [4]"）
    return text.count("[") >= 4 and digits > 0.05


def _locate_keyword_fallback(
    document: ParsedDocument,
    target_title: str,
    *,
    min_keyword_len: int = 4,
    first_author: str = "",
) -> list[CitationPoint]:
    """无 GROBID 时的降级定位：句子含代表作简称，且带方括号标记或作者—年份标记。

    这是刻意保守的近似：不核对参考文献条目，也不校验年份，因此一律标
    `is_approx=True`、`match_method` 记为 `keyword`（方括号）或
    `keyword_author_year`（作者—年份）。给了 first_author 时，作者—年份标记
    必须姓一致，避免把 (Wang et al., 2020) 这类句子误认成对目标的引用。
    同时剔除表格/数值行，避免把表格片段当成引用语境。
    """
    keys = [key for key in _title_keys(target_title) if len(key) >= min_keyword_len]
    if not keys:
        return []
    hint = _surname(first_author)
    points: list[CitationPoint] = []
    for sentence in document.sentences:
        if _looks_like_table(sentence.text):
            continue
        if not any(_keyword_in(sentence.text, key) for key in keys):
            continue
        has_bracket = bool(_MARKER.search(sentence.text))
        has_author_year = any(
            (not hint or match.group(1).lower() == hint)
            for match in _AUTHOR_YEAR.finditer(sentence.text)
        )
        if not (has_bracket or has_author_year):
            continue
        # 关键词定位没有核对参考文献条目与年份，也没有 pb 坐标：位置一律按近似记。
        # 只有 GROBID 的结构化锚点（下面 resolve_points）才有资格标"精确"。
        is_approx = True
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
                matched_ref_id="",
                sentence=sentence.text,
                target_ref_id="",
                match_method="keyword" if has_bracket else "keyword_author_year",
            )
        )
    return points


def locate_target_citations(
    document: ParsedDocument,
    target_title: str,
    target_year: int,
    min_similarity: float = 0.85,
    year_tolerance: int = 1,
    first_author: str = "",
) -> list[CitationPoint]:
    """找出所有真正指向目标论文的引用句。

    终判规则：ref 必须能解析到 biblio 条目，且条目标题相似度达标、年份兼容。
    解析不到条目的 ref（上标数字、公式编号等）一律丢弃。
    非结构化文本（PyMuPDF/pypdf 兜底）没有 ref/biblio 对，降级为关键词 + 引用标记定位。
    """
    if not document.structured:
        return _locate_keyword_fallback(
            document, target_title, first_author=first_author
        )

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
            # 结构化路径：ref 已落到参考文献条目，标题与年份都核对过，算精确
            is_approx = sentence.page <= 0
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
