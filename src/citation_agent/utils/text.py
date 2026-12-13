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


def truncate(text: str, limit: int = 400) -> str:
    text = normalize_ws(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def strip_namespace(name: str) -> str:
    """去掉函数名命名空间前缀，如 math.factorial -> factorial。"""
    return (name or "").split(".")[-1]
