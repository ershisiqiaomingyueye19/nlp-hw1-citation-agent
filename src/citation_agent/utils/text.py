"""文本归一化、切句、标题匹配与短引校验。"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

_WS = re.compile(r"\s+")
# 只在“句末标点 + 空白 + 下一个大写/数字/括号/引号/汉字”处切句：
# 小数（1.5）、缩写（et al.）与行内引用（(Chen et al., 2021)）因此不会被切开。
_SENT_SPLIT = re.compile(
    r"(?<=[。！？])\s*|(?<=[!?])\s+|(?<=\.)\s+(?=[A-Z0-9\"'(\u4e00-\u9fff])"
)
# 常见缩写：先把点保护起来，避免 "et al." 被当成句末
_ABBREV = (
    "et al.", "e.g.", "i.e.", "Fig.", "Figs.", "Eq.", "Eqs.", "vs.", "No.", "Nos.",
    "Sec.", "Tab.", "Ref.", "Refs.", "cf.", "resp.", "approx.", "etc.", "Proc.",
    "Conf.", "pp.", "vol.", "eds.", "ed.", "Dr.", "Prof.",
)
_ABBREV_MARK = "\u0001"


def _protect_abbrev(text: str) -> tuple[str, dict[str, str]]:
    marks: dict[str, str] = {}
    for index, abbr in enumerate(_ABBREV):
        if abbr not in text:
            continue
        token = f"{_ABBREV_MARK}{index}{_ABBREV_MARK}"
        marks[token] = abbr
        text = text.replace(abbr, token)
    return text, marks


def normalize_ws(text: str) -> str:
    """空白归一化：连续空白压成一个空格。"""
    return _WS.sub(" ", (text or "").strip())


def normalize_title(title: str) -> str:
    """标题归一化：只保留字母数字（含中文），用于去重与近似匹配。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (title or "").lower())


def title_similarity(left: str, right: str) -> float:
    """标题相似度，0~1。空标题返回 0。"""
    a, b = normalize_title(left), normalize_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


def year_compatible(left: int | None, right: int | None, tolerance: int = 1) -> bool:
    if not left or not right:
        return True
    return abs(int(left) - int(right)) <= tolerance


def split_sentences(text: str) -> list[str]:
    """轻量切句，保留中英文句末标点。仅用于兜底解析。

    先保护英文缩写，再按"句末标点 + 空白 + 大写起始"切分，切完还原缩写。
    这样 `... and WebSRC (Chen et al., 2021); zero-shot ...` 不会被 `al.` 切断。
    """
    normalized = normalize_ws(text)
    if not normalized:
        return []
    guarded, marks = _protect_abbrev(normalized)
    parts = [p.strip() for p in _SENT_SPLIT.split(guarded)]
    for token, abbr in marks.items():
        parts = [p.replace(token, abbr) for p in parts]
    return [p for p in parts if p]


_HYPHEN_BREAK = re.compile(r"(?<=[A-Za-z])-\s*(?=[A-Za-z])")


def _dehyphen(text: str) -> str:
    """去掉字母之间的连字符与空白，用来吸收 PDF 跨行断字（`OCR-\\nBench`）。"""
    return _HYPHEN_BREAK.sub("", text)


def verify_quote(quote: str, source_text: str) -> bool:
    """短引校验：空白归一化、大小写无关后必须是原文的子串，改一个字即失败。

    先做严格比对；不中时再按"还原跨行断字"重试一次——PDF 文本层会把
    `OCR-Bench` 拆成 `OCR-\nBench`，模型照原文抄下来也会因此被判失败。
    两次都只做空白与连字符的归一，不放松到模糊匹配。
    """
    q, s = normalize_ws(quote).casefold(), normalize_ws(source_text).casefold()
    if not q or not s:
        return False
    if q in s:
        return True
    q2 = normalize_ws(_dehyphen(quote)).casefold()
    s2 = normalize_ws(_dehyphen(source_text)).casefold()
    return bool(q2) and q2 in s2


_BIBLIO_SECTIONS = {"references", "bibliography", "works cited", "references & notes"}


def trim_to_verbatim(quote: str, source_text: str, min_chars: int = 40) -> str | None:
    """把过长的短引从尾部逐词裁掉，直到能在原文里回查成功。

    参考文献条目往往整行被当成一句抄下来，里面夹着页码、DOI 与断行，
    整句回查必然失败。裁出来的仍是原文的连续片段（只是更短），
    比"整条证据被校验剔除"更接近事实：这条引用确实存在，只是引不了那么长。
    """
    tokens = str(quote or "").split()
    if not tokens:
        return None
    for end in range(len(tokens) - 1, 0, -1):
        candidate = " ".join(tokens[:end])
        if len(candidate) < min_chars:
            return None
        if verify_quote(candidate, source_text):
            return candidate
    return None


def is_bibliography_section(section: object) -> bool:
    """章节标题落在参考文献区 → 这条证据不是正文引用语境。

    只按章节标题判定，不看短引内容：参考文献条目里的标题同样能被关键词命中，
    但那里没有"采用/扩展/比较/评价"可言，不能和正文引用同权计入统计。
    """
    return str(section or "").strip().lower() in _BIBLIO_SECTIONS


_PROSE_SIGNALS = re.compile(
    r"\b(which|that|we|our|this|these|those|is|are|was|were|has|have|uses?|can|introduces?|introduced|improves?|improved)\b",
    re.IGNORECASE,
)


def looks_like_reference_entry(text: str) -> bool:
    """短引是否像一条参考文献条目（而不是被误标成 References 的正文句）。

    章节标题来自解析器的标题启发式，页眉里出现 References 就可能把整页正文
    挂到参考文献区。文献条目是书目字符串，没有"which/is/we"这类句子连接词；
    正文句几乎必然带一个。宁可从宽认定为正文（多算覆盖），也不把真句子藏进附录。
    """
    body = normalize_ws(text or "")
    if not body:
        return False
    return not _PROSE_SIGNALS.search(body)


def is_bibliography_evidence(section: object, quote: str) -> bool:
    """证据是否算"参考文献条目"：章节标题 + 短引形态两票都过才算。

    只看标题会把页眉带 References 的整页正文误判成附录条目（正文覆盖率被低估）；
    只看短引形态则会把正文里直接引用论文标题的句子误判成条目。两个条件同时成立才单列。
    """
    return is_bibliography_section(section) and looks_like_reference_entry(quote)


def truncate(text: str, limit: int = 400) -> str:
    text = normalize_ws(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def strip_namespace(name: str) -> str:
    """去掉函数名命名空间前缀，如 math.factorial -> factorial。"""
    return (name or "").split(".")[-1]
