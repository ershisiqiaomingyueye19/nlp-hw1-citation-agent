# -*- coding: utf-8 -*-
"""把同一份运行产物另存为《课程设计报告》.docx。

内容不重写：直接复用 build_report_pdf 的章节函数（Run / cover / sec1..8 / appendix），
把 reportlab 的 flowable 转成 Word 对象，再按学术文稿的排版规范落到 docx 上
（A4、宋体五号正文、1.5 倍行距、首行缩进 2 字符、黑体标题、目录、页码从正文起）。

用法：
    python tools/build_report_docx.py --run <同轮目录> --out ..\\..\\著名学者引用智能体_课程设计报告.docx
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_report_pdf as R
from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from reportlab.lib.units import cm as RL_CM
from reportlab.platypus import PageBreak, Spacer
from reportlab.platypus import Paragraph as RLParagraph
from reportlab.platypus import Table as RLTable
from reportlab.platypus.flowables import HRFlowable

CN_H1 = re.compile(r"^([一二三四五六七八九十]+)、\s*")
CN_NUM = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

# 正文里只有一处用中文序号回指章节，改成与阿拉伯编号一致的说法
TEXT_FIX = {"（见第五章）": "（见第 5 章）"}

CONTENT_W = Cm(16.0)  # A4 21cm - 左右各 2.5cm


# --------------------------------------------------------------------------- 字体与样式
def set_run_font(run, cn="宋体", size=12, bold=None, color=None):
    run.font.name = "Times New Roman"
    run.font.size = Pt(size)
    rpr = run._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:ascii"), "Times New Roman")
    fonts.set(qn("w:hAnsi"), "Times New Roman")
    fonts.set(qn("w:eastAsia"), cn)
    if bold is not None:
        run.font.bold = bold
    if color is not None:
        run.font.color.rgb = color


def first_line_chars(par, chars=200):
    ppr = par._p.get_or_add_pPr()
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    ind.set(qn("w:firstLineChars"), str(chars))
    ind.set(qn("w:firstLine"), str(int(chars / 100 * 240)))


def clear_indent(par):
    ppr = par._p.get_or_add_pPr()
    ind = ppr.find(qn("w:ind"))
    if ind is None:
        ind = OxmlElement("w:ind")
        ppr.append(ind)
    for k in ("firstLine", "firstLineChars", "left", "leftChars", "right", "rightChars"):
        ind.set(qn(f"w:{k}"), "0")


def keep_with_next(par):
    ppr = par._p.get_or_add_pPr()
    kwn = OxmlElement("w:keepNext")
    ppr.append(kwn)


def setup_styles(doc):
    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(10.5)
    rpr = normal.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    fonts.set(qn("w:ascii"), "Times New Roman")
    fonts.set(qn("w:hAnsi"), "Times New Roman")
    fonts.set(qn("w:eastAsia"), "宋体")
    pf = normal.paragraph_format
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY

    for name, size, before, after in (("Heading 1", 14, 10, 4), ("Heading 2", 12, 7, 3)):
        st = doc.styles[name]
        st.font.name = "Times New Roman"
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = RGBColor(0, 0, 0)
        srpr = st.element.get_or_add_rPr()
        sfonts = srpr.find(qn("w:rFonts"))
        if sfonts is None:
            sfonts = OxmlElement("w:rFonts")
            srpr.append(sfonts)
        sfonts.set(qn("w:ascii"), "Times New Roman")
        sfonts.set(qn("w:hAnsi"), "Times New Roman")
        sfonts.set(qn("w:eastAsia"), "黑体")
        spf = st.paragraph_format
        spf.space_before = Pt(before)
        spf.space_after = Pt(after)
        spf.line_spacing = 1.5
        spf.keep_with_next = True
        spf.alignment = WD_ALIGN_PARAGRAPH.LEFT


# --------------------------------------------------------------------------- 文本
def split_runs(text: str):
    """把 reportlab 的行内标记拆成 [(片段, 是否加粗)]。"""
    text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
    parts = re.split(r"(<b>|</b>|<i>|</i>|<br/>)", text)
    bold = False
    out = []
    for part in parts:
        low = part.lower()
        if low == "<b>":
            bold = True
            continue
        if low == "</b>":
            bold = False
            continue
        if low in ("<i>", "</i>"):
            continue
        if low == "<br/>":
            out.append(("\n", bold))
            continue
        clean = re.sub(r"<[^>]+>", "", part)
        if clean:
            out.append((clean, bold))
    return out


def add_para_text(par, text, cn="宋体", size=12, bold=False):
    for chunk, is_bold in split_runs(text):
        run = par.add_run(chunk)
        set_run_font(run, cn=cn, size=size, bold=(is_bold or bold))


def emit_paragraph(doc, rl_par):
    style = rl_par.style.name
    text = rl_par.text
    for old, new in TEXT_FIX.items():
        text = text.replace(old, new)

    if style == "h1":
        m = CN_H1.match(text)
        if m:
            num = CN_NUM.get(m.group(1), "")
            title = CN_H1.sub("", text)
            par = doc.add_heading(level=1)
            add_para_text(par, f"{num}　{title}", cn="黑体", size=14, bold=True)
        else:  # 附录 A / B
            par = doc.add_heading(level=1)
            par.paragraph_format.page_break_before = True
            add_para_text(par, text.replace("附录　", "附录"), cn="黑体", size=14, bold=True)
        clear_indent(par)
        return

    if style == "h2":
        par = doc.add_heading(level=2)
        add_para_text(par, text, cn="黑体", size=12, bold=True)
        clear_indent(par)
        return

    if style == "title":
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_after = Pt(18)
        add_para_text(par, text, cn="黑体", size=18, bold=True)
        clear_indent(par)
        return

    if style == "subtitle":
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_after = Pt(12)
        add_para_text(par, text, cn="宋体", size=12)
        clear_indent(par)
        return

    if style == "meta":
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        add_para_text(par, text, cn="宋体", size=10.5)
        clear_indent(par)
        return

    if style == "metaL":
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        par.paragraph_format.space_before = Pt(4)
        par.paragraph_format.space_after = Pt(0)
        par.paragraph_format.line_spacing = 1.9
        add_para_text(par, text, cn="宋体", size=11)
        clear_indent(par)
        return

    if style == "cap":
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.LEFT
        par.paragraph_format.space_before = Pt(4)
        par.paragraph_format.space_after = Pt(4)
        par.paragraph_format.line_spacing = 1.15
        add_para_text(par, text, cn="宋体", size=9)
        clear_indent(par)
        return

    if style == "tag":
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.LEFT
        par.paragraph_format.left_indent = Cm(0.74)
        par.paragraph_format.line_spacing = 1.0
        par.paragraph_format.space_before = Pt(6)
        par.paragraph_format.space_after = Pt(2)
        par.paragraph_format.keep_with_next = True
        add_para_text(par, text, cn="宋体", size=9)
        for run in par.runs:
            run.font.color.rgb = RGBColor(0x4A, 0x4A, 0x4A)
        clear_indent(par)
        par.paragraph_format.left_indent = Cm(0.74)
        return

    if style in ("quote", "code"):
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        par.paragraph_format.left_indent = Cm(0.74)
        par.paragraph_format.right_indent = Cm(0.4)
        par.paragraph_format.line_spacing = 1.28
        par.paragraph_format.space_before = Pt(2)
        par.paragraph_format.space_after = Pt(3)
        add_para_text(par, text, cn="宋体", size=10.5)
        clear_indent(par)
        par.paragraph_format.left_indent = Cm(0.74)
        par.paragraph_format.right_indent = Cm(0.4)
        return

    # body / plain
    par = doc.add_paragraph()
    par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    par.paragraph_format.line_spacing = 1.4
    add_para_text(par, text, cn="宋体", size=10.5)
    if style == "body":
        first_line_chars(par, 200)
    else:
        clear_indent(par)


# --------------------------------------------------------------------------- 表格
def shade(cell, hex_fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    tcpr.append(shd)


def row_flags(row, header=False):
    trpr = row._tr.get_or_add_trPr()
    cant = OxmlElement("w:cantSplit")
    trpr.append(cant)
    if header:
        hdr = OxmlElement("w:tblHeader")
        trpr.append(hdr)


def cell_text(cell):
    data = cell._tc
    texts = []
    for p in data.iter(qn("w:p")):
        piece = "".join(t.text or "" for t in p.iter(qn("w:t")))
        texts.append(piece)
    return " ".join(t for t in texts if t).strip()


def is_numeric(text):
    s = (text or "").strip()
    if not s or not any(ch.isdigit() for ch in s):
        return False
    return bool(re.fullmatch(r"[-\d.,%+/~～—\s]+", s))


def plan_widths(ncols, raw):
    """按版心 16 cm 排定列宽：文字列给足宽度，数值列等宽。"""
    if ncols == 3:
        return [4.0, 3.0, 9.0]
    if ncols == 4:  # 附录 A：字段/数值 两组
        return [6.1, 1.9, 6.1, 1.9]
    if ncols == 10:  # 兼容旧十列表
        return [5.1, 1.18, 1.18, 1.18, 1.45, 1.18, 1.18, 1.18, 1.18, 1.18]
    total = sum(raw) or 1
    ws = [w * 16.0 / total for w in raw]
    if ncols >= 4 and ws[0] < 3.6:  # 文本首列太窄会把英文标题压成竖排
        need = 3.6 - ws[0]
        rest = sum(ws[1:])
        ws = [3.6] + [w - need * w / rest for w in ws[1:]]
    return [round(w, 3) for w in ws]


def three_line(table, ncols, nrows):
    """三线表：无竖线，首行上下各一条、表末一条。"""
    for r in range(nrows):
        for c in range(ncols):
            cell = table.cell(r, c)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            tcpr = cell._tc.get_or_add_tcPr()
            old = tcpr.find(qn("w:tcBorders"))
            if old is not None:
                tcpr.remove(old)
            borders = OxmlElement("w:tcBorders")
            edges = []
            if r == 0:
                edges.append(("top", 8))       # 1 pt
                edges.append(("bottom", 4))    # 0.5 pt
            if r == nrows - 1:
                edges.append(("bottom", 8))
            for edge, sz in edges:
                el = OxmlElement(f"w:{edge}")
                el.set(qn("w:val"), "single")
                el.set(qn("w:sz"), str(sz))
                el.set(qn("w:space"), "0")
                el.set(qn("w:color"), "000000")
                borders.append(el)
            for edge in ("left", "right", "insideH", "insideV"):
                el = OxmlElement(f"w:{edge}")
                el.set(qn("w:val"), "nil")
                borders.append(el)
            tcpr.insert_element_before(borders, "w:shd", "w:noWrap", "w:tcMar",
                                       "w:textDirection", "w:tcFitText", "w:vAlign",
                                       "w:hideMark")


def emit_table(doc, rl_table):
    rows_src = rl_table._cellvalues
    raw = [w / RL_CM for w in rl_table._colWidths]  # cm
    ncols = len(raw)
    # 代表作表的列数随本轮入选数变化，不能按列数套用覆盖表或附录的宽度。
    if ncols > 1 and rows_src[0][0].getPlainText() == "指标":
        widths = [3.6] + [12.4 / (ncols - 1)] * (ncols - 1)
    else:
        widths = plan_widths(ncols, raw)
    size = 9.5

    table = doc.add_table(rows=len(rows_src), cols=ncols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    tbl = table._tbl
    tblpr = tbl.tblPr

    # 表宽与列宽：tblW、tblGrid 与每格 tcW 三处一致，WPS 才按显式列宽排版
    for el in tblpr.findall(qn("w:tblW")):
        tblpr.remove(el)
    tblw = OxmlElement("w:tblW")
    tblw.set(qn("w:type"), "dxa")
    tblw.set(qn("w:w"), str(int(sum(widths) * 567)))
    tblpr.insert_element_before(tblw, "w:jc", "w:tblCellSpacing", "w:tblInd",
                                "w:tblBorders", "w:shd", "w:tblLayout", "w:tblCellMar",
                                "w:tblLook", "w:tblCaption", "w:tblDescription")
    layout = OxmlElement("w:tblLayout")
    layout.set(qn("w:type"), "fixed")
    tblpr.insert_element_before(layout, "w:tblCellMar", "w:tblLook", "w:tblCaption",
                                "w:tblDescription")

    cellmar = OxmlElement("w:tblCellMar")
    for side, w in (("top", 46), ("left", 108), ("bottom", 46), ("right", 108)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(w))
        el.set(qn("w:type"), "dxa")
        cellmar.append(el)
    tblpr.insert_element_before(cellmar, "w:tblLook", "w:tblCaption", "w:tblDescription")

    grid = tbl.find(qn("w:tblGrid"))
    if grid is not None:
        for gc in list(grid):
            grid.remove(gc)
        for w in widths:
            gc = OxmlElement("w:gridCol")
            gc.set(qn("w:w"), str(int(w * 567)))
            grid.append(gc)

    for r, row_vals in enumerate(rows_src):
        row_flags(table.rows[r], header=(r == 0))
        for c, val in enumerate(row_vals):
            cell = table.cell(r, c)
            cell.width = Cm(widths[c])
            text = val.text if isinstance(val, RLParagraph) else str(val)
            text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
            text = re.sub(r"<br/>", "\n", text)
            text = re.sub(r"<[^>]+>", "", text)
            par = cell.paragraphs[0]
            par.paragraph_format.line_spacing = 1.0
            par.paragraph_format.space_before = Pt(0)
            par.paragraph_format.space_after = Pt(0)
            clear_indent(par)
            if r == 0:
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif c == 0:
                par.alignment = WD_ALIGN_PARAGRAPH.LEFT
            elif is_numeric(text):
                par.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            else:
                par.alignment = WD_ALIGN_PARAGRAPH.LEFT
            run = par.add_run(text)
            set_run_font(run, cn="宋体", size=size, bold=(r == 0))
            # 整表与紧随其后的题注同页：避免表格被分页截断或题注落在下一页
            par.paragraph_format.keep_with_next = True

    three_line(table, ncols, len(rows_src))

    par = doc.add_paragraph()
    clear_indent(par)
    par.paragraph_format.space_after = Pt(2)
    par.paragraph_format.line_spacing = 1.0
    par.paragraph_format.keep_with_next = True



# --------------------------------------------------------------------------- 页面元素
def field(par, instr, placeholder=""):
    run = par.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    code = OxmlElement("w:instrText")
    code.set(qn("xml:space"), "preserve")
    code.text = instr
    sep = OxmlElement("w:fldChar")
    sep.set(qn("w:fldCharType"), "separate")
    text = OxmlElement("w:t")
    text.text = placeholder
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    for el in (begin, code, sep, text, end):
        run._r.append(el)
    return run


def add_footer_page_number(section):
    section.footer.is_linked_to_previous = False
    par = section.footer.paragraphs[0]
    par.alignment = WD_ALIGN_PARAGRAPH.CENTER
    clear_indent(par)
    run = field(par, "PAGE", "1")
    set_run_font(run, cn="宋体", size=10.5)


def restart_pagenum(section, start=1):
    sectpr = section._sectPr
    pg = sectpr.find(qn("w:pgNumType"))
    if pg is None:
        pg = OxmlElement("w:pgNumType")
        sectpr.append(pg)
    pg.set(qn("w:start"), str(start))


def page_setup(section):
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)


def toc_page(doc):
    head = doc.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.paragraph_format.space_after = Pt(12)
    clear_indent(head)
    set_run_font(head.add_run("目　录"), cn="黑体", size=16, bold=True)

    par = doc.add_paragraph()
    par.paragraph_format.line_spacing = 1.0
    clear_indent(par)
    field(par, 'TOC \\o "1-2" \\h \\z \\u', "打开后右键“更新域”即可生成本目录。")


def update_fields_on_open(doc):
    settings = doc.settings.element
    upd = OxmlElement("w:updateFields")
    upd.set(qn("w:val"), "true")
    settings.append(upd)


# --------------------------------------------------------------------------- 组装
def fix_theme_fonts(path: Path):
    """主题字体表里的日文/韩文/南亚字体在中文 Windows 上不存在，WPS 会提示「缺失字体」，
    统一改写为宋体后即可消除，且不影响正文已显式指定的字体。"""
    import zipfile

    tmp = path.with_suffix(".tmp")
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/theme/theme1.xml":
                xml = data.decode("utf-8")
                xml = re.sub(
                    r'(<a:font script="[^"]*" typeface=")[^"]*(")',
                    r"\1宋体\2",
                    xml,
                )
                xml = re.sub(r'(<a:(?:major|minor)Font>.*?<a:ea typeface=")[^"]*(")',
                             r"\1宋体\2", xml, flags=re.S)
                data = xml.encode("utf-8")
            zout.writestr(item, data)
    tmp.replace(path)


def build(run, out: Path) -> Path:
    doc = Document()
    setup_styles(doc)
    page_setup(doc.sections[0])

    for fl in R.cover(run):
        if isinstance(fl, RLParagraph):
            emit_paragraph(doc, fl)
        elif isinstance(fl, Spacer):
            gap = doc.add_paragraph()
            clear_indent(gap)
            gap.paragraph_format.space_after = Pt(max(6, fl.height / RL_CM * 28))
        elif isinstance(fl, HRFlowable):
            rule = doc.add_paragraph()
            clear_indent(rule)
            rule.paragraph_format.space_before = Pt(6)
            rule.paragraph_format.space_after = Pt(6)
            ppr = rule._p.get_or_add_pPr()
            bdr = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "6")
            bottom.set(qn("w:space"), "1")
            bottom.set(qn("w:color"), "B8B8B8")
            bdr.append(bottom)
            ppr.append(bdr)

    body: list = []
    body += R.sec1(run)
    body += R.sec2(run)
    body += R.sec3(run)
    body += R.sec4(run)
    body += R.sec5(run)
    body += R.sec6(run)
    body += R.sec7(run)
    body += R.sec8(run)
    body += R.appendix(run)

    sec = doc.add_section(WD_SECTION.NEW_PAGE)
    page_setup(sec)
    restart_pagenum(sec, 1)
    add_footer_page_number(sec)

    for fl in body:
        if isinstance(fl, PageBreak):
            doc.add_page_break()
        elif isinstance(fl, RLParagraph):
            emit_paragraph(doc, fl)
        elif isinstance(fl, RLTable):
            emit_table(doc, fl)
        elif isinstance(fl, Spacer):
            gap = doc.add_paragraph()
            clear_indent(gap)
            gap.paragraph_format.space_after = Pt(4)

    update_fields_on_open(doc)
    doc.core_properties.title = "著名学者引用智能体的设计与真实运行"
    doc.core_properties.author = "上海交通大学 自然语言处理课程设计"
    doc.core_properties.subject = "引用影响力调研智能体"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out))
    fix_theme_fonts(out)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    run = R.Run(Path(args.run))
    out = build(run, Path(args.out))
    print(f"done: {out} size={out.stat().st_size / 1024:.0f}KB")


if __name__ == "__main__":
    main()
