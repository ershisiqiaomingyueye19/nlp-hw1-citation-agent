"""PDF / GROBID TEI 解析。

优先使用 GROBID 的 TEI 输出：`<ref type="biblio" target="#b12">[12]</ref>`
让我们把正文 callout 与参考文献条目直接对齐。GROBID 不可用时退化为纯文本。
"""

from __future__ import annotations

import json
import logging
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


def _nearest_section_title(element: ET.Element, container: ET.Element) -> str:
    """自段落向上回溯到最近的带 head 的 div，返回其章节标题。

    用一次 id 索引建立 parent 链（ElementTree 默认无 getparent）。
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
                return _element_text(head)
        node = parent.get(id(node))
    # 兜底：container 本身是 div
    if container.tag == f"{{{TEI_NS}}}div":
        head = container.find("tei:head", NS)
        if head is not None:
            return _element_text(head)
    return ""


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
        candidates = element.findall("tei:s", NS) or [element]
        for candidate in candidates:
            text = _element_text(candidate)
            if not text:
                continue
            sentence_id += 1
            refs: list[RefAnchor] = []
            for ref in candidate.findall(".//tei:ref", NS):
                if ref.get("type") not in BIBLIO_REF_TYPES:
                    continue
                target = (ref.get("target") or "").lstrip("#")
                if target:
                    refs.append(RefAnchor(target_ref_id=target, marker=_element_text(ref)))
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
    )


def parse_pdf_fallback(path: str | Path, source_id: str = "unknown") -> ParsedDocument:
    """纯文本兜底：无引用锚点、无章节，只保留句子，供“不可结构化”路径使用。"""
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:  # pragma: no cover - 依赖缺失时给出明确提示
        raise RuntimeError("需要安装 PyMuPDF 才能使用纯文本兜底解析") from exc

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
    try:
        pdf_handle = fitz.open(path)
    except (RuntimeError, OSError, ValueError) as exc:
        # PyMuPDF 的 FileDataError / EmptyFileError 均继承 RuntimeError
        return _unparseable_document(Path(path), source_id, f"pdf_open_failed: {exc}")
    with pdf_handle as pdf:
        for page_index, page in enumerate(pdf, start=1):
            for text in split_sentences(page.get_text()):
                sentence_id += 1
                sentences.append(
                    SpanSentence(
                        sentence_id=sentence_id,
                        text=text,
                        section_title="",
                        paragraph=page_index,
                        page=page_index,
                        char_start=cursor,
                        char_end=cursor + len(text),
                    )
                )
                cursor += len(text) + 1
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


def load_document(path: str | Path, source_id: str, *, backfill_pages: bool = True) -> ParsedDocument:
    """按后缀分流解析；TEI 分支在有同名 PDF 时自动回填页码。"""
    path = Path(path)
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
