"""文本归一化、切句、标题匹配与短引校验。"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from functools import lru_cache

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


@lru_cache(maxsize=200_000)
def normalize_title(title: str) -> str:
    """标题归一化：只保留字母数字（含中文），用于去重与近似匹配。"""
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", (title or "").lower())


@lru_cache(maxsize=200_000)
def title_similarity(left: str, right: str) -> float:
    """标题相似度，0~1。空标题返回 0。

    定位阶段同一篇参考文献条目会跟同一目标标题反复比对，difflib 是整个
    流水线最贵的一段；函数本身纯、结果只取决于两个字符串，直接做记忆化。
    """
    a, b = normalize_title(left), normalize_title(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return SequenceMatcher(None, a, b).ratio()


@lru_cache(maxsize=200_000)
def title_similarity_at_least(left: str, right: str, threshold: float) -> bool:
    """`title_similarity(left, right) >= threshold` 的快速版，判定结果完全一致。

    difflib 的 ratio 是 O(n·m)，定位阶段每条参考文献都要跟目标标题比一次，
    一篇动辄几十句就是几万次。先用长度上界 real_quick_ratio 与多重集上界
    quick_ratio 短路：上界都够不到阈值的对，必不可能达标，不必再算精确值。
    """
    a, b = normalize_title(left), normalize_title(right)
    if not a or not b:
        return False
    if a == b:
        return True
    matcher = SequenceMatcher(None, a, b)
    if matcher.real_quick_ratio() < threshold:
        return False
    if matcher.quick_ratio() < threshold:
        return False
    return matcher.ratio() >= threshold


def year_compatible(left: int | None, right: int | None, tolerance: int = 1) -> bool:
    if not left or not right:
        return True
    return abs(int(left) - int(right)) <= tolerance


def split_sentences(text: str) -> list[str]:
    """轻量切句，保留中英文句末标点。仅用于兜底解析。

    先保护英文缩写，再按"句末标点 + 空白 + 大写起始"切分，切完还原缩写。
    这样 `... and 某系统 (第一作者 et al., 2021); zero-shot ...` 不会被 `al.` 切断。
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


_TERMINAL = ".!?。！？"


def ends_sentence(text: str) -> bool:
    """文本是否以句末标点收尾（收尾引号/括号先剥掉）。"""
    body = str(text or "").strip().rstrip("\"')]”’")
    return bool(body) and body[-1] in _TERMINAL


def snap_to_sentence(quote: str, sentence: str, *, min_coverage: float = 0.4) -> str | None:
    """把"只抄了半句"的短引还原成它所在的那一整句。

    模型判定时倾向只摘支撑它的片段，于是证据表里常出现
    `we integrate high-quality scientific inquiries from three distinct sources,
    including SciEval (Sun et al., 2024), SciBench (Wang et al., 2024)` 这种
    从句中开始、在引用标记处断掉的片段：主语被切掉，读者无法判断这句话在说什么。

    只在短引确实逐字落在这一句里（仍是原文，不放松回查）的前提下还原，且满足其一：
    短引是整句的开头或结尾（截断必然不完整，无关于覆盖率），
    或短引覆盖了整句的相当一部分（≥ 40%）。这样既补全半句，也不会把
    "只顺带提了一句的短引"放大成整段。
    """
    q, s = normalize_ws(quote), normalize_ws(sentence)
    if not q or not s or q == s:
        return None
    if len(q) > len(s) or not verify_quote(q, s):
        return None
    head_or_tail = s.casefold().startswith(q.casefold()) or s.casefold().endswith(q.casefold())
    if head_or_tail or len(q) >= min_coverage * len(s):
        return s
    return None


def _sentence_end_index(window: str) -> int | None:
    """在窗口里找第一个真正的句末标点（跳过缩写、小数与 dotted acronym）。"""
    for match in re.finditer(r"[.!?。！？]", window):
        index = match.start()
        char = match.group(0)
        if char == ".":
            before = window[index - 1] if index > 0 else ""
            after = window[index + 1] if index + 1 < len(window) else ""
            # 1.5 / v1.0 / U.S.A 这类不是句末
            if before.isdigit() and after.isdigit():
                continue
            prefix = window[: index + 1]
            if any(prefix.casefold().endswith(abbr.casefold()) for abbr in _ABBREV):
                continue
            # 句点后紧跟小写字母通常是缩写/网址，不切
            next_nonspace = after
            if next_nonspace and not (next_nonspace.isspace() or next_nonspace in "\"'”’)]"):
                continue
        # 把紧跟句末的引号/括号一并带回
        end = index + 1
        while end < len(window) and window[end] in "\"'”’)]":
            end += 1
        return end
    return None


def extend_quote_to_sentence(
    quote: str,
    source_text: str,
    *,
    max_extra: int = 200,
) -> str | None:
    """把跨页/跨表格而被截断的短引，按全文向后补到下一个句末。

    snap_to_sentence 只能还原触发句；如果解析器把一句话切成了页边界/表格行
    两段，触发句本身就不完整（实测 E090 “... as the downstream”），这时需要
    在全文里向后延展到真正的句末。返回的仍是原文连续片段，可回查。
    """
    q = normalize_ws(quote)
    body = normalize_ws(source_text)
    if not q or not body or ends_sentence(q):
        return None
    position = body.casefold().find(q.casefold())
    if position < 0:
        return None
    tail_start = position + len(q)
    window = body[tail_start : tail_start + max_extra + 80]
    if not window:
        return None
    end_in_window = _sentence_end_index(window)
    if end_in_window is None:
        return None
    if end_in_window > max_extra + 20:  # 离得太远：可能是另一句，宁可标截断
        return None
    added = window[:end_in_window]
    if not added.strip() or re.search(r"\breferences\b", added, re.IGNORECASE):
        return None
    candidate = body[position : tail_start + end_in_window]
    if not ends_sentence(candidate):
        return None
    if not verify_quote(candidate, source_text):
        return None
    return candidate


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


_CITATION_STRING = re.compile(
    r"\b(vol\.|volume)\s*\d+|\bpp?\.\s*\d+\s*[-–]\s*\d+|\bdoi:\s*10\.\d{4,}",
    re.IGNORECASE,
)


def looks_like_citation_string(text: str) -> bool:
    """短引是否像一条书目串（卷号/页码/DOI），不看它落在哪个章节。

    只看章节标题会漏判：解析器把参考文献页的标题猜成 "Related Work" 或空时，
    一条 "Silver, et al., “Human-level control…,” Nature, vol. 518, pp. 529–533, 2015"
    会被当成正文引用语境去判定，最后落成 unclear，把正文证据数抬高。
    这类串的形态（vol./pp./doi:）在正文里几乎不会出现，单凭它就可以判附录条目。
    """
    body = normalize_ws(text or "")
    return bool(body) and bool(_CITATION_STRING.search(body))


def is_bibliography_evidence(section: object, quote: str) -> bool:
    """证据是否算"参考文献条目"：章节标题 + 短引形态，或短引本身就是书目串。

    只看标题会把页眉带 References 的整页正文误判成附录条目（正文覆盖率被低估）；
    只看短引形态则会把正文里直接引用论文标题的句子误判成条目。所以：
    - 标题在参考文献区 且 短引不像正文句 → 条目；
    - 或者短引带 vol./pp./doi 形态 → 条目（章节标题猜错也拦得住）。
    """
    if looks_like_citation_string(quote):
        return True
    return is_bibliography_section(section) and looks_like_reference_entry(quote)


def is_title_only_quote(quote: str, target_title: str, min_similarity: float = 0.8) -> bool:
    """短引是否几乎就是目标论文标题本身（参考文献条目，而非正文语境）。

    参考文献页被拆行后，一条条目常被切成只剩标题的"句子"，章节标题又被
    解析器猜成正文小标题（实测出现过 `limitations and future scope,” Internet
    of Things and`），上面两条规则都拦不住。这类碎片与目标标题高度重合、
    且不含任何额外实词，可以直接按条目处理，不必花一次 LLM 调用。
    """
    body = normalize_ws(quote or "").strip(" .;,，。")
    title = normalize_ws(target_title or "")
    if not body or len(title) < 8 or len(body.split()) < 5:
        return False
    if len(body) > 260:  # 长段落即便含标题也是正文
        return False
    if title_similarity_at_least(body, title, min_similarity):
        return True
    return body.casefold() in title.casefold()


def truncate(text: str, limit: int = 400) -> str:
    text = normalize_ws(text)
    return text if len(text) <= limit else text[: limit - 3] + "..."


def strip_namespace(name: str) -> str:
    """去掉函数名命名空间前缀，如 math.factorial -> factorial。"""
    return (name or "").split(".")[-1]

def title_in_head(title: str, text: str, head_chars: int = 1500, tokens: int = 8) -> bool:
    """标题的前若干词是否出现在文首（含 arXiv 印章、页眉的首屏文本）。

    S2 的 openAccessPdf 偶尔指向另一篇论文（会议论文集整卷、同作者的另一篇），
    下载成功但正文里根本没有目标引用，最后变成"取到全文却没有上下文"。
    拿标题前 8 个词做包含判断，比整串相似度稳：文首常带 arXiv 编号与版权行。
    """
    head = normalize_ws((text or "")[:head_chars]).casefold()
    words = normalize_ws(title or "").casefold().split()
    if not head or not words:
        return False
    probe = " ".join(words[:tokens])
    if probe and probe in head:
        return True
    # 标题断行/连字符会让前 8 词跨行拼不上，退一步用前 5 词
    probe = " ".join(words[:5])
    return bool(probe) and probe in head
