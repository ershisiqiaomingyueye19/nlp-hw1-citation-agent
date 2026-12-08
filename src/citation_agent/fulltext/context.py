"""语境窗口：±1 句 → ±3 句 → 整段，并拼接章节标题作为结构脚手架。"""

from __future__ import annotations

from ..schemas import CitationPoint, ContextBundle
from .parser import ParsedDocument

LEVELS: tuple[int | str, ...] = (1, 3, "paragraph")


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
