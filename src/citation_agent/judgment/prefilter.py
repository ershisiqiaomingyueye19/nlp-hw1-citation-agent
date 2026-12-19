"""本地预筛选：语境里连目标论文的影子都没有时，不去花一次模型调用。

判据只有一条，但要求三条线索全都缺席：窗口上下文里既没有目标论文的标题词，
也没有"第一作者姓氏 + 年份"这种引用式指代，也没有指向该篇的引用标记。
只要命中任意一条，就照常送模型——这一步宁可漏筛，不可误杀。

它的定位是可选加速项（`judgment.prefilter`，默认关）：
- 开：明显无关的语境直接记成 unclear，报告里照样留条目、留原因，只是不占模型调用；
- 关：与原来完全一致。
"""

from __future__ import annotations

import re
from typing import Any

_STOP = {"with", "from", "using", "over", "into", "model", "models", "towards", "toward"}


def title_terms(title: str) -> list[str]:
    """标题里能拿去正文比对的词：长度 > 3、去掉虚词。"""
    words = [w for w in re.findall(r"[a-z0-9]+", (title or "").lower()) if len(w) > 3]
    return [w for w in words if w not in _STOP]


def _has_citation_marker(text: str, point: Any, target: Any) -> bool:
    """文本里有没有指向这篇的引用痕迹：ref id 的编号或方括号引用。"""
    for raw in (
        getattr(point, "matched_ref_id", ""),
        getattr(point, "target_ref_id", ""),
    ):
        digits = re.findall(r"\d+", str(raw or ""))
        for number in digits:
            if re.search(rf"\[\s*{number}\s*[\],]", text):
                return True
    return bool(re.search(r"\[\s*\d+\s*(?:[,\-–]\s*\d+\s*)*\]", text))


def should_skip(bundle: Any, target: Any, point: Any) -> tuple[bool, str]:
    """返回 (是否跳过模型, 原因)。只有三条线索同时缺席才跳过。"""
    text = " ".join((getattr(bundle, "text", "") or "").split()).lower()
    if not text:
        # 连上下文都没有，模型也抄不出可回查的短引；这种情况交给逐条路径降级更稳
        return False, ""

    terms = title_terms(str(getattr(target, "title", "") or ""))
    if terms and any(term in text for term in terms):
        return False, ""

    authors = getattr(target, "authors", None) or []
    if authors:
        surname = str(authors[0]).split()[-1].lower() if str(authors[0]).strip() else ""
        year = str(getattr(target, "year", "") or "")
        if surname and surname in text and (not year or year in text):
            return False, ""

    if _has_citation_marker(text, point, target):
        return False, ""

    return True, "上下文里没有标题词、作者-年份与引用标记，预筛选直接记 unclear"
