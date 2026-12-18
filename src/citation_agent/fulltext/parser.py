"""PDF / GROBID TEI 解析。

优先使用 GROBID 的 TEI 输出：`<ref type="biblio" target="#b12">[12]</ref>`
让我们把正文 callout 与参考文献条目直接对齐。GROBID 不可用时退化为纯文本。
"""

from __future__ import annotations

import json
import logging
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from ..utils.text import split_sentences

logger = logging.getLogger(__name__)

TEI_NS = "http://www.tei-c.org/ns/1.0"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NS = {"tei": TEI_NS}

# GROBID 0.6 之后把正文引用的 @type 从 "biblio" 改成了 "bibr"。
# 真实输出只认前者会让锚定链路整体失效（且合成样本用的正是旧标签，测不出来），
# 因此这里同时接受两种取值。
BIBLIO_REF_TYPES = frozenset({"biblio", "bibr"})

PDF_MAGIC = b"%PDF"


def is_pdf_payload(content: bytes) -> bool:
    """按魔数判断是否 PDF。PyMuPDF 对 HTML 也会"成功打开"并抽出垃圾文本，
    所以下载与解析两处都必须先过这一关。"""
    return content.lstrip()[: len(PDF_MAGIC)] == PDF_MAGIC


@dataclass
class RefEntry:
    ref_id: str
    title: str = ""
    authors: list[str] = field(default_factory=list)
    year: int = 0
    raw: str = ""


@dataclass
class RefAnchor:
    target_ref_id: str
    marker: str


@dataclass
class SpanSentence:
    sentence_id: int
    text: str
    section_title: str
    paragraph: int
    page: int
    char_start: int
    char_end: int
    refs: list[RefAnchor] = field(default_factory=list)


@dataclass
class ParsedDocument:
    source_id: str
    sentences: list[SpanSentence]
    references: dict[str, RefEntry]
    structured: bool
    text: str
    # 文档自报的标题（GROBID 从 teiHeader/titleStmt 取）。
    # 正文是从 <body> 起的，标题不在 text 里，所以"下到的是不是这篇"这道校验
    # 必须能单独拿到标题，否则 TEI 路径会把每一篇都判成错件。
    title: str = ""
    # 非空表示"拿到了文件但解析不出来"。作业要求不可解析必须明确标注，
    # 不能静默当成"读过正文但没引用"，也不能让异常掀掉整个 run。
    parse_error: str = ""

    @property
    def unparseable(self) -> bool:
        return bool(self.parse_error)

    def sentence_by_id(self, sentence_id: int) -> SpanSentence | None:
        for sentence in self.sentences:
            if sentence.sentence_id == sentence_id:
                return sentence
        return None


def _element_text(element: ET.Element | None) -> str:
    if element is None:
        return ""
    return " ".join("".join(element.itertext()).split())


def _parse_int(value: str | None) -> int:
    if not value:
        return 0
    digits = "".join(ch for ch in value if ch.isdigit())
    return int(digits[:4]) if digits else 0


def _clean_section_title(title: str) -> str:
    """过滤表格/数值行等被误判为章节标题的噪声。"""
    text = " ".join(str(title or "").split())
    if not text:
        return ""
    if re.search(r"[↑↓]", text):
        return ""
    if re.fullmatch(r"[\d\s.,%()+\-–—/]+", text):
        return ""
    if len(text) > 120 or len(text.split()) > 16:
        return ""
    if text[0].islower() and ("," in text or len(text.split()) > 6):
        return ""
    return text


def _nearest_section_title(element: ET.Element, container: ET.Element) -> str:
    """自段落向上回溯到最近的带 head 的 div，返回其章节标题。

    用一次 id 索引建立 parent 链（ElementTree 默认无 getparent）。
    噪声标题（表格数值/误切正文）跳过并继续向上找有效章节。
    """
    parent: dict[int, ET.Element] = {}
    for node in container.iter():
        for child in node:
            parent[id(child)] = node
    node = element
    while node is not None and node is not container:
        if node.tag == f"{{{TEI_NS}}}div":
            head = node.find("tei:head", NS)
            if head is not None:
                cleaned = _clean_section_title(_element_text(head))
                if cleaned:
                    return cleaned
        node = parent.get(id(node))
    # 兜底：container 本身是 div
    if container.tag == f"{{{TEI_NS}}}div":
        head = container.find("tei:head", NS)
        if head is not None:
            return _clean_section_title(_element_text(head))
    return ""


# ---- 段内分句：GROBID 0.8 的 TEI 没有 <s>，一个 <p> 就是一大段 ----
#
# 不分句的后果不是"位置粗一点"这么简单：整段被当成一个"句子"，段里任何一个
# callout 都会把整段标成"引用目标论文"，于是引文里出现的是同段另一句在讲的东西
# （实测：某段讲 copy mechanism (Zhao et al., 2018)，因为同段后文引了 WebSRC，
# 整段被记成一条"WebSRC 正面证据"）。分句 + 按 callout 位置归句，才谈得上可回查。
_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+(?=[(\[\"'A-Z0-9\u4e00-\u9fff])")
# 句点其实不是句界：缩写尾巴、编号尾巴（"Fig. 3"）都要留在同一句里
_ABBREV_TAIL = re.compile(
    r"(?i)^(?:e\.g|i\.e|et\s+al|etc|fig|eq|sec|tab|no|vs|cf|ref|dr|mr|ms|prof|"
    r"approx|resp|ch|pp?|al|vol|ed|eds)$"
)


def _looks_abbrev(head: str) -> bool:
    """`head` 是句点前那一小段文本，判断句点是不是缩写点。"""
    token = re.search(r"([A-Za-z][A-Za-z.]*)$", head.rstrip())
    if not token:
        return bool(re.search(r"\b[A-Z]\.$", head.rstrip()))
    return bool(_ABBREV_TAIL.match(token.group(1).rstrip(".")))


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """把一段文本切成句子区间（左闭右开，基于原文偏移，不做空白归一）。"""
    spans: list[tuple[int, int]] = []
    start = 0
    for match in _SENTENCE_BOUNDARY.finditer(text):
        cut = match.start()
        if _looks_abbrev(text[max(0, cut - 24) : cut]):
            continue
        spans.append((start, cut))
        start = match.end()
    if start < len(text):
        spans.append((start, len(text)))
    cleaned = [(a, b) for a, b in spans if text[a:b].strip()]
    if not cleaned:
        return [(0, len(text))] if text.strip() else []
    return cleaned


def _paragraph_text(el: ET.Element) -> tuple[str, list[tuple[int, int, str, str]]]:
    """拼出段落纯文本，同时记下每个 biblio callout 的字符区间与目标。

    返回 (text, refs)，refs 每项是 (start, end, target_ref_id, marker)。
    逐节点走一遍而不是 `_element_text`，是因为归句需要 callout 在段落里的准确位置。
    """
    chunks: list[str] = []
    refs: list[tuple[int, int, str, str]] = []
    pos = 0

    def walk(node: ET.Element) -> None:
        nonlocal pos
        if node.text:
            chunks.append(node.text)
            pos += len(node.text)
        for child in node:
            if child.tag == f"{{{TEI_NS}}}ref" and child.get("type") in BIBLIO_REF_TYPES:
                marker = _element_text(child)
                target = (child.get("target") or "").lstrip("#")
                if target:
                    refs.append((pos, pos + len(marker), target, marker))
                if marker:
                    chunks.append(marker)
                    pos += len(marker)
            else:
                walk(child)
            if child.tail:
                chunks.append(child.tail)
                pos += len(child.tail)

    walk(el)
    return "".join(chunks), refs


def _refs_by_sentence(
    spans: list[tuple[int, int]], refs: list[tuple[int, int, str, str]]
) -> list[list[RefAnchor]]:
    """把 callout 归到它落在的那一句；落在句间空白的，归前一句。"""
    buckets: list[list[RefAnchor]] = [[] for _ in spans]
    for start, _end, target, marker in refs:
        index = None
        for i, (span_start, span_end) in enumerate(spans):
            if span_start <= start < span_end:
                index = i
                break
        if index is None:
            for i, (_span_start, span_end) in enumerate(spans):
                if start >= span_end:
                    index = i
        if index is None:
            index = 0
        buckets[index].append(RefAnchor(target_ref_id=target, marker=marker))
    return buckets


def _sentence_refs(el: ET.Element) -> list[RefAnchor]:
    """`<s>` 段落（GROBID 开了分句时）里的 biblio callout。"""
    refs: list[RefAnchor] = []
    for ref in el.findall(".//tei:ref", NS):
        if ref.get("type") not in BIBLIO_REF_TYPES:
            continue
        target = (ref.get("target") or "").lstrip("#")
        if target:
            refs.append(RefAnchor(target_ref_id=target, marker=_element_text(ref)))
    return refs


def parse_grobid_tei(xml_text: str, source_id: str = "unknown") -> ParsedDocument:
    root = ET.fromstring(xml_text)

    # 真实 GROBID 输出参考文献为 <biblStruct xml:id="b0">，题名为 <title level="a">；
    # 同时兼容 <bibl>。title 优先取 level="a"（文章题名），回退任意 title。
    references: dict[str, RefEntry] = {}
    seen_ids: set[str] = set()
    fallback_index = 0
    for bibl in list(root.iter(f"{{{TEI_NS}}}biblStruct")) + list(root.iter(f"{{{TEI_NS}}}bibl")):
        ref_id = bibl.get(f"{{{XML_NS}}}id") or ""
        while ref_id in seen_ids:
            ref_id = f"{ref_id}_{fallback_index}"
            fallback_index += 1
        if not ref_id:
            ref_id = f"b{fallback_index}"
            fallback_index += 1
        seen_ids.add(ref_id)
        title = ""
        for title_node in bibl.iter(f"{{{TEI_NS}}}title"):
            if title_node.get("level") == "a":
                title = _element_text(title_node)
                break
            if not title:
                title = _element_text(title_node)
        date = bibl.find(".//tei:date", NS)
        year = _parse_int(date.get("when") if date is not None else None) or _parse_int(
            _element_text(date)
        )
        authors = [
            _element_text(name)
            for name in bibl.findall(".//tei:persName", NS)
            if _element_text(name)
        ]
        references[ref_id] = RefEntry(
            ref_id=ref_id,
            title=title,
            authors=authors,
            year=year,
            raw=_element_text(bibl),
        )

    sentences: list[SpanSentence] = []
    body = root.find(".//tei:body", NS)
    container = body if body is not None else root
    # 标题只在 teiHeader 里：正文从 <body> 起。注意不能写成 `find(a) or find(b)`——
    # 没有子元素的 Element 布尔为 False，会把刚取到的标题整条丢掉。
    title_node = root.find(".//tei:titleStmt/tei:title", NS)
    if title_node is None:
        title_node = root.find(".//tei:titleStmt/tei:title[@type='main']", NS)
    header_title = _element_text(title_node)

    # 文档级游标：当前页码、句子号、段号、正文字符偏移。
    # 正文段落用 container.iter(p) 递归收集（含嵌套 div），页码按 <pb n="N"/> 文档顺序累计。
    current_page = 0
    sentence_id = 0
    paragraph = 0
    cursor = 0
    for element in container.iter():
        if element.tag == f"{{{TEI_NS}}}pb":
            parsed = _parse_int(element.get("n"))
            if parsed > 0:
                current_page = parsed
            continue
        if element.tag != f"{{{TEI_NS}}}p":
            continue
        paragraph += 1
        # 章节标题：取该段落最近的祖先 div 的 head
        section_title = _nearest_section_title(element, container)
        candidates = element.findall("tei:s", NS)
        if candidates:
            blocks = [
                (_element_text(candidate), _sentence_refs(candidate))
                for candidate in candidates
                if _element_text(candidate)
            ]
        else:
            # 没有 <s>：自己分句，callout 只归它所在的那一句
            para_text, ref_positions = _paragraph_text(element)
            spans = _sentence_spans(para_text)
            buckets = _refs_by_sentence(spans, ref_positions)
            blocks = [
                (para_text[start:end].strip(), bucket)
                for (start, end), bucket in zip(spans, buckets, strict=True)
                if para_text[start:end].strip()
            ]
        for text, refs in blocks:
            sentence_id += 1
            start = cursor
            end = start + len(text)
            cursor = end + 1
            sentences.append(
                SpanSentence(
                    sentence_id=sentence_id,
                    text=text,
                    section_title=section_title,
                    paragraph=paragraph,
                    page=current_page,
                    char_start=start,
                    char_end=end,
                    refs=refs,
                )
            )

    return ParsedDocument(
        source_id=source_id,
        sentences=sentences,
        references=references,
        structured=True,
        text=" ".join(s.text for s in sentences),
        title=header_title,
    )


# ---- 纯文本兜底的章节标题启发式（无 GROBID 时给判定一点结构脚手架） ----

_HEADING_HINT = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s*)?"
    r"(abstract|introduction|related\s+work|background|preliminar|method|approach|"
    r"experiment|evaluation|result|analysis|discussion|conclusion|limitation|"
    r"references|bibliography|acknowledg)",
    re.IGNORECASE,
)
_HEADING_STOP = ("references", "bibliography", "acknowledg")

# 页眉页脚：`Page 2 of 10`、`3/12`、`Preprint submitted to Elsevier`、arXiv 首行。
# 这些行会被当成句子，然后被模型抄进短引（证据里出现过
# `… SADGA [8], First Author et al.: Preprint submitted to Elsevier Page 2 of 10 S2SQL[18]`）。
_FOOTER_LINE = re.compile(
    r"(?i)^(?:"
    r"page\s+\d+\s*(?:of|/)\s*\d+"
    r"|\d{1,4}\s*/\s*\d{1,4}"
    r"|\d{1,4}"
    r"|preprint\.?\s+under\s+review.*"
    r"|.*preprint\s+submitted\s+to\s+\w+.*"
    r"|arxiv:\d{4}\.\d{4,5}(?:v\d+)?\s*\[[^\]]*\].*"
    r")$"
)
_INLINE_FOOTER = re.compile(r"(?i)\s*\bpage\s+\d+\s+(?:of|/)\s*\d+\s*\b")


def _strip_page_furniture(line: str) -> str:
    """去掉行内的 `Page 2 of 10`，整行是页眉页脚时返回空串。"""
    text = _INLINE_FOOTER.sub(" ", line).strip()
    if not text or _FOOTER_LINE.match(text):
        return ""
    return text


def _looks_like_heading(line: str) -> bool:
    """PDF 纯文本的章节标题启发式：短行、无句末标点、命中常见章节名或编号小标题。

    正文里以 "Evaluation metrics. We use ..." 开头的句子也满足"首词命中 + 不以句号结尾"
    （PDF 断行会把句号换成行尾连字符），此前会被当成标题，导致报告里的章节名是半句话。
    这里额外要求：不跨行断词、句内不出现 ". " 句界、词数不超过 8。
    """
    text = _clean_section_title(line)
    if not text or len(text) > 80 or len(text.split()) > 8:
        return False
    if text.endswith((".", ",", ";", ":", "-")):
        return False
    if re.search(r"\.\s", text):  # "Evaluation metrics. We use" 这类是正文
        return False
    # 纯数字/表格数值行（如 "78.2 (↑3.8)"）不是章节标题
    if len(re.findall(r"\d", text)) / max(1, len(text)) > 0.4:
        return False
    if _HEADING_HINT.match(text):
        return True
    return bool(re.match(r"^\d+(?:\.\d+)+\s+\S", text))


def _iter_pages(path: str | Path):
    """逐页产出纯文本：优先 PyMuPDF，缺依赖时退到 pypdf。

    两个库都在时才用前者；只有 pypdf 时行为一致，仅抽取质量略有差别。
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        fitz = None
    if fitz is not None:
        with fitz.open(path) as pdf:
            for page in pdf:
                yield page.get_text()
        return
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - 两套依赖都缺时给出明确提示
        raise RuntimeError("需要安装 PyMuPDF 或 pypdf 才能使用纯文本兜底解析") from exc
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            pass
    for page in reader.pages:
        yield page.extract_text() or ""


def _ends_sentence(text: str) -> bool:
    """句子是否已经说完。

    只看句末标点：PDF 一页的最后一行常常是半句话（`... representative`、
    `... and ScienceQA [45]`），把它当句子会让下游拿半句去判定。
    收尾的引号/括号要先剥掉，`...(Chen et al., 2021)` 不算说完。
    """
    body = text.strip().rstrip("\"')]”’")
    return bool(body) and body[-1] in ".!?。！？"


def _join_continuation(tail: str, head: str) -> str:
    """接回跨页被切断的半句：词被劈开时不加空格（`represen-` + `tative`）。"""
    tail, head = tail.strip(), head.strip()
    if not tail:
        return head
    if not head:
        return tail
    if tail.endswith("-"):
        # 行尾连字符是排版断词：去掉连字符直接接
        return tail[:-1] + head if head[:1].islower() else tail + head
    if tail[-1].isalpha() and head[:1].islower():
        # 没有连字符、下一页又以小写开头：同一个词被劈开（`S` + `ciRIFF`）
        return tail + head
    return tail + " " + head


def parse_pdf_fallback(path: str | Path, source_id: str = "unknown") -> ParsedDocument:
    """纯文本兜底：无引用锚点，按行启发式恢复章节标题，供"章节脚手架"使用。

    健壮性来自 B 线：先校验 %PDF 魔数（落地页 HTML 会被 PyMuPDF 当成成功），
    打开/解析异常一律转成带 parse_error 的空文档，不抛异常掀掉 run。
    页码是 PDF 物理页，无精确坐标 → 下游标 is_approx。
    """
    try:
        head = Path(path).read_bytes()[:64]
    except OSError as exc:
        return _unparseable_document(Path(path), source_id, f"pdf_unreadable: {exc}")
    if not is_pdf_payload(head):
        # 落地页/JSON/纯文本：PyMuPDF 可能照样"打开"，但那只是垃圾文本
        return _unparseable_document(Path(path), source_id, "not_a_pdf")

    sentences: list[SpanSentence] = []
    sentence_id = 0
    cursor = 0
    section = ""
    # 跨页延续：上一页末尾没说完的半句（含被劈开的词），带到下一页继续拼
    carry = ""

    def emit(text: str, page_no: int) -> None:
        nonlocal sentence_id, cursor
        text = text.strip()
        if not text:
            return
        sentence_id += 1
        sentences.append(
            SpanSentence(
                sentence_id=sentence_id,
                text=text,
                section_title=section,
                # 纯文本兜底没有段落结构：写 0 表示"未知"，报告里不渲染 ¶，
                # 避免出现 p.11 / ¶11 这种把页码当段落序号的假位置。
                paragraph=0,
                page=page_no,
                char_start=cursor,
                char_end=cursor + len(text),
            )
        )
        cursor += len(text) + 1

    def flush(buffer: list[str], page_no: int) -> str:
        """把缓冲行切成句子，返回末尾那句没说完的半句（交给下一页续写）。

        切页处强行断句会让 98 条证据里 30 条以逗号/引用标记结尾、7 条从词中间
        开始（`ative graph-based…`、`able 4`）。半句既不完整也不忠实，判定器
        拿到的就是被砍掉主语的片段，所以这里把尾巴留给下一页。
        """
        if not buffer:
            return ""
        # 行尾连字符是排版断词，不是词内连字符：接回去再切句
        joined = re.sub(r"([A-Za-z])-\s+([a-z])", r"\1\2", " ".join(buffer))
        parts = split_sentences(joined)
        if not parts:
            return ""
        tail = ""
        if not _ends_sentence(parts[-1]):
            tail = parts[-1]
            parts = parts[:-1]
        for text in parts:
            emit(text, page_no)
        return tail

    try:
        pages = list(_iter_pages(path))
    except (RuntimeError, OSError, ValueError) as exc:
        # PyMuPDF 的 FileDataError / EmptyFileError 均继承 RuntimeError；
        # _iter_pages 在两套依赖都缺时抛 RuntimeError
        return _unparseable_document(Path(path), source_id, f"pdf_open_failed: {exc}")

    carry_page = 0

    for page_index, page_text in enumerate(pages, start=1):
        # 上一页的半句落到本页开头：页码记它起始的那一页，词被劈开时不加空格
        buffer: list[str] = []
        page_no = (carry_page or page_index) if carry else page_index
        merging = bool(carry)
        for line in page_text.splitlines():
            stripped = _strip_page_furniture(line.strip())
            if not stripped:
                continue
            if _looks_like_heading(stripped):
                if merging:
                    # 半句遇到新章节标题：就地收尾，别把标题并进正文
                    emit(carry, page_no)
                    carry = ""
                    merging = False
                if buffer:
                    tail = flush(buffer, page_no)
                    if tail:
                        emit(tail, page_no)
                    buffer = []
                cleaned_heading = _clean_section_title(stripped)
                section = (
                    "References"
                    if cleaned_heading.lower().startswith(_HEADING_STOP)
                    else cleaned_heading or section
                )
                page_no = page_index
                continue
            if merging:
                buffer = [_join_continuation(carry, stripped)]
                merging = False
            else:
                buffer.append(stripped)
        if merging:
            # 本页没有正文行：半句原样带到下一页
            continue
        carry = flush(buffer, page_no)
        carry_page = page_no

    if carry:
        emit(carry, carry_page)

    return ParsedDocument(
        source_id=source_id,
        sentences=sentences,
        references={},
        structured=False,
        text=" ".join(s.text for s in sentences),
    )


def _record_parse_failure(path: Path, source_id: str, error: str) -> None:
    """把"不可解析"写进下载目录下的 parse_failures.jsonl，供 B 线统计引用。"""
    record = {"source_id": source_id, "file": path.name, "error": error}
    try:
        with (path.parent / "parse_failures.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as exc:  # 留痕失败不能影响主流程
        logger.warning("写解析失败记录失败: %s", exc)


def _unparseable_document(path: Path, source_id: str, error: str) -> ParsedDocument:
    logger.warning("文档不可解析，按「用途未知」处理（%s）：%s", path.name, error)
    _record_parse_failure(path, source_id, error)
    return ParsedDocument(
        source_id=source_id,
        sentences=[],
        references={},
        structured=False,
        text="",
        parse_error=error,
    )


def _backfill_from_sibling_pdf(document: ParsedDocument, tei_path: Path) -> None:
    """TEI 旁边的同名 PDF 存在时，用它反查页码（GROBID 8.x 不输出 ``<pb>``）。

    延迟导入 ``paginate``：它在模块层导入本文件，避免循环依赖。
    """
    pdf_path = tei_path.with_suffix(".pdf")
    if not pdf_path.exists():
        return
    from .paginate import backfill_pages

    stats = backfill_pages(document, pdf_path)
    if stats.error:
        logger.warning("页码回填未执行（%s）：%s", pdf_path.name, stats.error)
    elif stats.missed:
        logger.info(
            "页码回填：%s/%s 命中，%s 条未命中", stats.filled, stats.filled + stats.missed, stats.missed
        )


def load_document(
    path: str | Path,
    source_id: str,
    *,
    backfill_pages: bool = True,
    use_cache: bool = True,
) -> ParsedDocument:
    """按后缀分流解析；命中解析缓存就直接返回，不再动 PyMuPDF / GROBID。

    解析是文件内容的纯函数，同一份文件在复跑里没必要再抽一遍文本。
    缓存只跳过"抽文本"这一步，判读与定位逻辑不变。
    """
    path = Path(path)
    if use_cache:
        # 延迟导入：parsecache 依赖本模块的数据类，模块级互导会成环
        from .parsecache import load as cache_load

        cached = cache_load(path, backfill=backfill_pages)
        if cached is not None:
            # 同一份文件可能被两个来源指向，source_id 以本次调用为准
            cached.source_id = source_id
            return cached

    document = _parse_document(path, source_id, backfill_pages=backfill_pages)
    if use_cache:
        from .parsecache import store as cache_store

        # 解析失败的也落盘：一篇打不开的 PDF 不必每轮都重试一次
        cache_store(path, document, backfill=backfill_pages)
    return document


def _parse_document(path: Path, source_id: str, *, backfill_pages: bool) -> ParsedDocument:
    """真正的解析分支，与缓存无关。"""
    if path.suffix.lower() in {".xml", ".tei"}:
        try:
            document = parse_grobid_tei(path.read_text(encoding="utf-8"), source_id=source_id)
        except (ET.ParseError, OSError, ValueError) as exc:
            return _unparseable_document(path, source_id, f"tei_parse_failed: {exc}")
        if document.sentences and backfill_pages:
            _backfill_from_sibling_pdf(document, path)
        if not document.sentences:
            return _unparseable_document(path, source_id, "tei_has_no_sentences")
        return document
    return parse_pdf_fallback(path, source_id=source_id)
