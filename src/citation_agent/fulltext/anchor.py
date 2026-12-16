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
_YEAR = re.compile(r"(?:19|20)\d{2}")
_REF_NUMBER = re.compile(r"^\s*\[(\d{1,3})\]\s*")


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
    # 一行里堆了多个引用标记、数字又偏多，且几乎没有成句的字母词，基本是表格行
    # （如 "A [1,2] B [3] C [4]"）。正文里的枚举句（"RATSQL [1], LGESQL [23], …"）
    # 同样会有多个标记，但字母占比高、带小写单词，不能一起误杀。
    brackets = text.count("[")
    if brackets < 4 or digits <= 0.05:
        return False
    letters = sum(1 for ch in text if ch.isalpha())
    has_words = re.search(r"[a-z]{3,}", text) is not None
    return not has_words or letters / max(len(text), 1) < 0.55


def _title_matches(text: str, target_title: str, threshold: float = 0.85) -> bool:
    """标题核对：标题主体整段出现 → 用词覆盖率兜底 → 再退回相似度。"""
    norm_text = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", text.lower()))
    words = [
        w
        for w in re.sub(r"[^a-z0-9 ]+", " ", target_title.lower()).split()
        if len(w) > 2
    ]
    if len(words) >= 3:
        if " ".join(words[:12]) in norm_text:
            return True
        present = sum(1 for w in set(words) if w in norm_text.split())
        if present / len(set(words)) >= 0.85:
            return True
    return title_similarity(text, target_title) >= threshold


def _reference_entries(document: ParsedDocument) -> list[tuple[int | None, str]]:
    """把参考文献区切成条目：优先按 [n] / “n.” 编号切，其次按“作者, 名”边界切。

    PyMuPDF 兜底解析会把整段参考文献压成一句话，逐句合并拿不到条目边界，
    所以这里在整段文本上按编号/作者边界重新切一次。
    """
    blob = " ".join(
        sentence.text
        for sentence in document.sentences
        if (sentence.section_title or "").strip().lower().startswith(
            ("reference", "bibliograph", "参考文献", "literature cited")
        )
    )
    if not blob:
        return []
    entries: list[tuple[int | None, str]] = []
    if re.search(r"\[\d{1,3}\]", blob):
        parts = re.split(r"\[(\d{1,3})\]", blob)
        for index in range(1, len(parts) - 1, 2):
            text = parts[index + 1].strip()
            if len(text) > 20:
                entries.append((int(parts[index]), text[:600]))
    if not entries and re.search(r"(?:^|\s)\d{1,3}\.\s+[A-Z]", blob):
        chunks = re.split(r"(?:^|\s)(\d{1,3})\.\s+(?=[A-Z])", blob)
        for index in range(1, len(chunks) - 1, 2):
            text = chunks[index + 1].strip()
            if len(text) > 20:
                entries.append((int(chunks[index]), text[:600]))
    if not entries:
        chunks = re.split(r"(?<=[.!?])\s+(?=[A-Z][A-Za-z'’\-]+,\s)", blob)
        entries = [(None, chunk.strip()[:600]) for chunk in chunks if len(chunk.strip()) > 40]
    return entries


def _entry_matches(
    entry_text: str, target_title: str, target_year: int, year_tolerance: int
) -> bool:
    if not _title_matches(entry_text, target_title):
        return False
    years = [int(y) for y in _YEAR.findall(entry_text)]
    return (not years) or any(
        year_compatible(y, target_year, year_tolerance) for y in years
    )


def _marker_verified(
    sentence_text: str,
    entries: list[tuple[int | None, str]],
    target_title: str,
    target_year: int,
    year_tolerance: int,
) -> bool:
    """引用标记能不能落到"目标论文自己的"参考文献条目。

    方括号引用按编号核对；作者—年份按"姓 + 年份"核对，并要求该条目标题也是
    目标论文。这样同一篇论文里引了同作者的其他工作时，不会跟着被标成精确。
    """
    for raw in re.findall(r"\[(\d{1,3})\]", sentence_text):
        number = int(raw)
        for entry_number, entry_text in entries:
            if entry_number == number and _entry_matches(
                entry_text, target_title, target_year, year_tolerance
            ):
                return True
    for match in _AUTHOR_YEAR.finditer(sentence_text):
        surname = (match.group(1) or "").lower()
        marker_years = [int(y) for y in _YEAR.findall(match.group(0))]
        for _, entry_text in entries:
            if surname and surname not in entry_text.lower()[:60]:
                continue
            entry_years = [int(y) for y in _YEAR.findall(entry_text)]
            if marker_years and entry_years and not any(
                year_compatible(m, e, year_tolerance)
                for m in marker_years
                for e in entry_years
            ):
                continue
            if _entry_matches(entry_text, target_title, target_year, year_tolerance):
                return True
    return False


def _locate_keyword_fallback(
    document: ParsedDocument,
    target_title: str,
    *,
    min_keyword_len: int = 4,
    first_author: str = "",
    target_year: int = 0,
    year_tolerance: int = 1,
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
    entries = _reference_entries(document) if target_year else []
    points: list[CitationPoint] = []
    for sentence in document.sentences:
        section = (sentence.section_title or "").strip().lower()
        if section.startswith(("reference", "bibliograph", "参考文献", "literature cited")):
            continue  # 参考文献条目不是引用语境，不能当证据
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
        # 只有本句的引用标记能落到"目标论文自己的"参考文献条目时，位置才算精确。
        verified = bool(entries) and _marker_verified(
            expand_citation_ranges(sentence.text),
            entries,
            target_title,
            target_year,
            year_tolerance,
        )
        is_approx = not verified or sentence.page <= 0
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
                match_method=("keyword" if has_bracket else "keyword_author_year")
                + ("+ref_verified" if verified else ""),
            )
        )
    if entries:
        points.extend(_locate_by_reference_pass(document, points, entries, target_title, target_year, year_tolerance))
    return points


def _locate_by_reference_pass(
    document: ParsedDocument,
    existing: list[CitationPoint],
    entries: list[tuple[int | None, str]],
    target_title: str,
    target_year: int,
    year_tolerance: int,
) -> list[CitationPoint]:
    """正文只写编号（如 "… as in [23] …"）时，用参考文献条目反查语境。

    很多论文正文不重复目标论文的名称，只给 `[23]` 这样的数字；纯文本兜底解析
    没有 GROBID 的 callout 链接，关键词路径因此整段丢失。这里退一步：本句的
    编号若能落到"标题相似度达标且年份兼容"的参考文献条目，就认为这句在引用
    目标论文。条目标题与年份都核对过，仍属可回查的精确位置。
    """
    seen = {point.sentence_id for point in existing}
    extra: list[CitationPoint] = []
    for sentence in document.sentences:
        if sentence.sentence_id in seen:
            continue
        section = (sentence.section_title or "").strip().lower()
        if section.startswith(("reference", "bibliograph", "参考文献", "literature cited")):
            continue
        if not _MARKER.search(sentence.text) or _looks_like_table(sentence.text):
            continue
        if len(re.findall(r"[A-Za-z]{2,}", sentence.text)) < 4:
            continue
        if not _marker_verified(
            expand_citation_ranges(sentence.text),
            entries,
            target_title,
            target_year,
            year_tolerance,
        ):
            continue
        extra.append(
            CitationPoint(
                source_id=document.source_id,
                sentence_id=sentence.sentence_id,
                page=sentence.page,
                paragraph=sentence.paragraph,
                char_start=sentence.char_start,
                char_end=sentence.char_end,
                section_title=sentence.section_title,
                is_approx=sentence.page <= 0,
                matched_ref_id="",
                sentence=sentence.text,
                target_ref_id="",
                match_method="ref_entry",
            )
        )
    return extra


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
            document,
            target_title,
            first_author=first_author,
            target_year=target_year,
            year_tolerance=year_tolerance,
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
