"""语境窗口：±1 句 → ±3 句 → 整段，并拼接章节标题作为结构脚手架。"""

from __future__ import annotations

import re

from ..schemas import CitationPoint, ContextBundle
from .parser import ParsedDocument

LEVELS: tuple[int | str, ...] = (1, 3, "paragraph")

# 论文最前面这几节里，引用基本是“相关工作/研究现状”的并列提及。
# 采用与比较类表述通常出现在方法与实验节，按文档顺序截断会整批丢掉后一类。
_FRONT_SECTIONS = (
    "introduction",
    "related work",
    "related works",
    "literature review",
    "background",
    "motivation",
    "preliminaries",
)
_SECTION_PREFIX = re.compile(r"^[\s\d.、:：\-–—(（]*")
# “II. Related Work”这种罗马数字编号：剥掉编号后仍要能认出是前置节
_ROMAN_PREFIX = re.compile(r"^(?:[ivx]{1,4})[.)、:：]?\s+")


def section_kind(section: str) -> str:
    """章节粗分类：front（最前面的背景节）/ body（方法与实验结果所在）/ unknown。"""
    text = _SECTION_PREFIX.sub("", (section or "").strip()).lower()
    text = _ROMAN_PREFIX.sub("", text)
    if not text:
        return "unknown"
    for name in _FRONT_SECTIONS:
        if text.startswith(name):
            return "front"
    return "body"


def select_points(points: list[CitationPoint], budget: int) -> list[CitationPoint]:
    """同一来源内挑要判定的引用语境：前置节至多 1 条，其余留给正文节。

    只按文档顺序取前 N 条，等于把预算全花在引言与相关工作节上：那里几乎都是
    “某某等人也做过”的并列提及，判出来自然一片 background。这里改成先保底
    一条前置节（保证引用确实出现在正文而不是只出现在书目里），剩下的名额给
    方法/实验节，后者才是“采用/扩展/当基线”发生的地方。返回仍按文档顺序，
    证据编号与原文位置不受影响。
    """
    if budget <= 0:
        return []
    if len(points) <= budget:
        return list(points)

    kinds = [section_kind(p.section_title) for p in points]
    front = [i for i, k in enumerate(kinds) if k == "front"]
    body = [i for i, k in enumerate(kinds) if k != "front"]
    keep: list[int] = []
    if body and front:
        keep = [front[0], *body[: budget - 1]]
    elif body:
        keep = body[:budget]
    else:
        keep = front[:budget]
    return [points[i] for i in sorted(keep)]


def _window_text(document: ParsedDocument, indices: list[int], section: str) -> str:
    texts = [document.sentences[i].text for i in indices if 0 <= i < len(document.sentences)]
    body = " ".join(texts)
    return f"[{section}] {body}" if section else body


def build_context(document: ParsedDocument, point: CitationPoint, level: int | str = 1) -> ContextBundle:
    index = next(
        (i for i, s in enumerate(document.sentences) if s.sentence_id == point.sentence_id),
        -1,
    )
    section = point.section_title
    if index < 0:
        return ContextBundle(point=point, windows={}, used_level=str(level), text=point.sentence)

    if level == "paragraph":
        key = "paragraph"
    else:
        key = f"±{int(level)}"

    windows = {
        "±1": _window_text(document, list(range(index - 1, index + 2)), section),
        "±3": _window_text(document, list(range(index - 3, index + 4)), section),
        "paragraph": _window_text(
            document,
            [
                i
                for i, s in enumerate(document.sentences)
                if s.paragraph == document.sentences[index].paragraph
            ],
            section,
        ),
    }
    return ContextBundle(point=point, windows=windows, used_level=key, text=windows.get(key, point.sentence))
