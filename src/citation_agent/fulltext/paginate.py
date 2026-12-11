"""页码回填：GROBID 8.x 不输出 ``<pb>``，用 PyMuPDF 按页反查句子文本补回页码。

实测（GROBID 0.8.1 + 真实 arXiv PDF）：无论是否带 ``generateTeiCoordinates``，
TEI 里 ``<pb>`` 数量都是 0，于是所有句子 ``page=0``，``anchor`` 只能把位置标成
``is_approx=True``。作业要求"可回查到原文片段与大致位置"，页码缺失会让这条要求打折，
所以这里用原始 PDF 做一次反查：

1. 逐页抽文本并做"去空白/去标点/小写"归一化（PDF 会断行、连字符、大小写不一致）；
2. 取每个句子的归一化前缀当 needle，在页面文本里做子串查找；
3. 命中即写回 ``SpanSentence.page``（1 基），未命中的保持 0 并在统计里计 missed。

只回填 ``page<=0`` 的句子，不覆盖 TEI 里 ``<pb>`` 已经给出的页码。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from .parser import ParsedDocument

logger = logging.getLogger(__name__)

# needle 长度候选：先长后短，长 needle 更不容易误配
NEEDLE_LADDER = (120, 80, 60, 40)
MIN_SENTENCE_CHARS = 12

_NON_WORD = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


@dataclass
class PageBackfill:
    """回填结果，供覆盖统计与报告"局限"一节引用。"""

    total: int = 0
    filled: int = 0
    missed: int = 0
    skipped: int = 0
    pages_in_pdf: int = 0
    error: str = ""
    missed_sentence_ids: list[int] = field(default_factory=list)

    @property
    def fill_rate(self) -> float:
        considered = self.filled + self.missed
        return round(self.filled / considered, 4) if considered else 0.0

    def to_dict(self) -> dict:
        return {
            "total": self.total,
            "filled": self.filled,
            "missed": self.missed,
            "skipped": self.skipped,
            "fill_rate": self.fill_rate,
            "pages_in_pdf": self.pages_in_pdf,
            "error": self.error,
            "missed_sentence_ids": self.missed_sentence_ids,
        }


def normalise_for_match(text: str) -> str:
    """归一化到"只留字母数字"的形式，抹平断行、连字符、标点与大小写差异。"""
    return _NON_WORD.sub("", text.lower())


def _page_texts(pdf_path: Path) -> list[str]:
    """逐页归一化文本；PyMuPDF 缺失或文件损坏时抛 RuntimeError。"""
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise RuntimeError("需要安装 PyMuPDF 才能回填页码") from exc

    with fitz.open(pdf_path) as pdf:
        return [normalise_for_match(page.get_text()) for page in pdf]


def _needles(sentence_text: str) -> list[str]:
    normalised = normalise_for_match(sentence_text)
    if len(normalised) < MIN_SENTENCE_CHARS:
        return []
    return [normalised[:length] for length in NEEDLE_LADDER if len(normalised) >= length]


def backfill_pages(
    document: ParsedDocument, pdf_path: str | Path, *, overwrite: bool = False
) -> PageBackfill:
    """按页反查并写回 ``sentence.page``；返回统计。"""
    stats = PageBackfill()
    path = Path(pdf_path)
    if not path.exists():
        stats.error = "pdf_not_found"
        return stats

    try:
        pages = _page_texts(path)
    except RuntimeError as exc:
        # 含 PyMuPDF 的 FileDataError / EmptyFileError（均继承 RuntimeError）与依赖缺失
        logger.warning("回填页码失败（%s）：%s", path.name, exc)
        stats.error = str(exc)
        return stats
    except (OSError, ValueError) as exc:
        logger.warning("回填页码失败（%s）：%s", path.name, exc)
        stats.error = f"open_failed: {exc}"
        return stats

    stats.pages_in_pdf = len(pages)
    for sentence in document.sentences:
        stats.total += 1
        if not overwrite and sentence.page > 0:
            stats.skipped += 1
            continue
        needles = _needles(sentence.text)
        if not needles:
            stats.skipped += 1
            continue
        for page_number, page_text in enumerate(pages, start=1):
            if any(needle in page_text for needle in needles):
                sentence.page = page_number
                stats.filled += 1
                break
        else:
            stats.missed += 1
            stats.missed_sentence_ids.append(sentence.sentence_id)
    return stats
