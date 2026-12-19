# -*- coding: utf-8 -*-
"""按「深海金芒」模板重造汇报稿：结果讲清楚，改进方法讲透，图都用本轮真实数据重画。

用法：
    python tools/build_deck.py --run <同轮目录> --template <原pptx> --out <新pptx> --fig-dir <dir>

--run 与 build_report_pdf.py、build_report_docx.py 使用同一个完整运行目录。
--fig-dir 是输出目录。每次均用本轮数据重新生成三张图，需要 matplotlib 与 python-pptx。
E002、E110 以及评测基线是原稿教学案例，展示前由对应模块核实编号、原句与版本。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Cm, Pt

if __package__:
    from .a_run_metrics import RunMetrics, short_name
    from .make_deck_figures import build as build_figures
else:
    from a_run_metrics import RunMetrics, short_name
    from make_deck_figures import build as build_figures

NAVY = RGBColor(0x00, 0x40, 0x98)
GOLD = RGBColor(0xBF, 0xA2, 0x5A)
INK = RGBColor(0x26, 0x26, 0x26)
GREY = RGBColor(0x6E, 0x6E, 0x6E)
LINE = RGBColor(0xD9, 0xDD, 0xE3)
PALE = RGBColor(0xF4, 0xF6, 0xF9)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
FONT = "微软雅黑"

M = 1.8
FULL = 30.3


# --------------------------------------------------------------------------- 基础件
def _tf(shape, *, spacing=1.4, anchor=MSO_ANCHOR.TOP):
    tf = shape.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = 0
    tf.margin_right = 0
    tf.margin_top = 0
    tf.margin_bottom = 0
    tf.paragraphs[0].line_spacing = spacing
    return tf


def textbox(slide, x, y, w, h, text, *, size=12.5, color=INK, bold=False,
            align=PP_ALIGN.LEFT, spacing=1.4):
    box = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    tf = _tf(box, spacing=spacing)
    para = tf.paragraphs[0]
    para.alignment = align
    run = para.add_run()
    run.text = text
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    return box


def bullets(slide, x, y, w, h, items, *, size=11.8, color=INK, spacing=1.45, gap=7):
    box = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    tf = _tf(box, spacing=spacing)
    first = True
    for head, body in items:
        para = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        para.line_spacing = spacing
        para.space_after = Pt(gap)
        if head:
            r1 = para.add_run()
            r1.text = head
            r1.font.name = FONT
            r1.font.size = Pt(size)
            r1.font.bold = True
            r1.font.color.rgb = NAVY
        r2 = para.add_run()
        r2.text = body
        r2.font.name = FONT
        r2.font.size = Pt(size)
        r2.font.color.rgb = color
    return box


def rule(slide, x, y, w, *, color=GOLD, width=1.0):
    from pptx.enum.shapes import MSO_CONNECTOR

    line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Cm(x), Cm(y), Cm(x + w), Cm(y))
    line.line.color.rgb = color
    line.line.width = Pt(width)
    return line


def label(slide, x, y, w, text, *, size=15):
    textbox(slide, x, y, w, 0.9, text, size=size, color=NAVY, bold=True, spacing=1.0)
    rule(slide, x, y + 1.05, w)


def band_title(slide, text, *, size=33):
    box = slide.shapes.add_textbox(Cm(3.9), Cm(0.35), Cm(28.4), Cm(1.9))
    tf = _tf(box, spacing=1.0, anchor=MSO_ANCHOR.MIDDLE)
    para = tf.paragraphs[0]
    para.alignment = PP_ALIGN.LEFT
    run = para.add_run()
    run.text = text
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = True
    run.font.color.rgb = WHITE
    return box


def kpi(slide, x, y, w, big, small, *, big_size=28, small_size=11):
    textbox(slide, x, y, w, 1.4, big, size=big_size, color=NAVY, bold=True, spacing=1.0)
    textbox(slide, x, y + 1.48, w, 1.1, small, size=small_size, color=GREY, spacing=1.2)


def tagged(slide, x, y, w, h, tag, text, *, size=12, color=INK):
    box = slide.shapes.add_textbox(Cm(x), Cm(y), Cm(w), Cm(h))
    tf = _tf(box, spacing=1.4)
    para = tf.paragraphs[0]
    r1 = para.add_run()
    r1.text = tag
    r1.font.name = FONT
    r1.font.size = Pt(size)
    r1.font.bold = True
    r1.font.color.rgb = NAVY
    r2 = para.add_run()
    r2.text = text
    r2.font.name = FONT
    r2.font.size = Pt(size)
    r2.font.color.rgb = color
    return box


def value_band(slide, text, *, y=14.55, size=13):
    from pptx.enum.shapes import MSO_SHAPE

    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Cm(M), Cm(y + 0.12), Cm(0.24), Cm(1.75))
    bar.fill.solid()
    bar.fill.fore_color.rgb = GOLD
    bar.line.fill.background()
    bar.shadow.inherit = False
    textbox(slide, M + 0.6, y + 0.1, 1.9, 0.9, "价值", size=size, color=NAVY, bold=True, spacing=1.0)
    textbox(slide, M + 2.5, y + 0.05, FULL - 2.5, 1.9, text, size=size, color=INK, spacing=1.45)


def picture(slide, path: Path, x, y, *, w=None, h=None):
    from PIL import Image

    with Image.open(path) as im:
        iw, ih = im.size
    ratio = ih / iw
    if w is not None and h is None:
        h = w * ratio
    elif h is not None and w is None:
        w = h / ratio
    elif h is not None and w is not None:
        w = min(w, h / ratio)
        h = w * ratio
    return slide.shapes.add_picture(str(path), Cm(x), Cm(y), Cm(w), Cm(h))


def card(slide, x, y, w, h, *, fill=PALE, line=None):
    from pptx.enum.shapes import MSO_SHAPE

    shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Cm(x), Cm(y), Cm(w), Cm(h))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill
    if line is None:
        shape.line.fill.background()
    else:
        shape.line.color.rgb = line
        shape.line.width = Pt(0.75)
    shape.shadow.inherit = False
    shape.text_frame.word_wrap = True
    return shape


# --------------------------------------------------------------------------- 版面
def new_slide(prs, layout_name):
    # 原稿使用第二个母版，原始模板只有一个母版。
    for master in reversed(list(prs.slide_masters)):
        for lay in master.slide_layouts:
            if lay.name == layout_name:
                return prs.slides.add_slide(lay)
    raise KeyError(layout_name)


def clear_slides(prs):
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        prs.part.drop_rel(sld_id.rId)
        sld_id_lst.remove(sld_id)


def build(template: Path, out: Path, fig: Path, run_dir: Path):
    if out.resolve() == template.resolve():
        raise ValueError("输出文件不能覆盖模板")
    m = RunMetrics(run_dir)
    cov, scope, audit = m.cov, m.scope, m.audit
    n, count = len(m.papers), len(m.evidence)
    in_text = len(m.in_text)
    read_ok = sum(bool(e.get("read_version")) for e in m.evidence)
    build_figures(m, fig)
    prs = Presentation(str(template))
    clear_slides(prs)
    CONTENT = "内容页-白底"

    # ---------------------------------------------------------------- 1 封面
    s = new_slide(prs, "封面")
    textbox(s, 2.1, 2.0, 22.0, 1.0, "《自然语言处理》课程作业", size=16, color=WHITE, spacing=1.0)
    textbox(s, 2.0, 3.15, 30.0, 3.6, "著名学者引用智能体", size=60, color=WHITE, bold=True, spacing=1.0)
    textbox(s, 2.1, 6.85, 30.0, 1.5, f"从 {n} 篇代表作追踪施引来源与正文证据", size=23, color=WHITE, spacing=1.0)
    textbox(s, 5.7, 9.85, 23.0, 1.6, "文艺凯　朱陈昊　王钧", size=28, color=NAVY, bold=True,
            align=PP_ALIGN.CENTER, spacing=1.0)
    textbox(s, 5.7, 11.6, 23.0, 1.2, "2026 年 12 月　｜　上海交通大学", size=17, color=GREY,
            align=PP_ALIGN.CENTER, spacing=1.0)

    # ---------------------------------------------------------------- 2 一页看全
    s = new_slide(prs, CONTENT)
    band_title(s, "流水线四步：从名字到可回查的证据")
    stages = [
        ("01", "代表作识别", f"{scope['candidates']} 篇候选作品中确认 {m.confirmed} 篇，逐库评分并检验稳定率", f"{n} 篇代表作"),
        ("02", "施引召回", "按来源和代表作配对，归并同一施引论文的不同版本", f"{cov['after_dedup']} 对施引关系"),
        ("03", "正文定位", "只取开放版本，认文档、认条目，再找引用句与页号", f"{cov['located']} 对定位到语境"),
        ("04", "性质判断", "逐句判断引用用途，同一来源对同一代表作只计一个单元", f"{cov['judged']} 个支持单元"),
    ]
    x = M
    for num, head, body, prod in stages:
        textbox(s, x, 3.25, 2.0, 0.9, num, size=12.5, color=GOLD, bold=True, spacing=1.0)
        textbox(s, x + 1.3, 3.15, 6.3, 0.9, head, size=15.5, color=NAVY, bold=True, spacing=1.0)
        textbox(s, x + 1.3, 4.15, 6.1, 2.4, body, size=11.5, color=INK, spacing=1.45)
        textbox(s, x + 1.3, 6.9, 6.1, 0.9, prod, size=11, color=GOLD, bold=True, spacing=1.0)
        x += 7.6
    rule(s, M, 8.35, FULL, color=LINE)
    nums = [(str(cov["candidate_total"]), "原始施引记录"), (str(cov["unique_sources"]), "独立施引来源"),
            (f"{cov['fulltext_attempted']} / {cov['fulltext_success']}", "全文尝试 / 成功"),
            (str(count), "证据记录总数"), (str(cov["judged"]), "支持单元"), (str(cov["positive"]), "正向支持单元")]
    x = M
    for big, small in nums:
        kpi(s, x, 8.95, 4.9, big, small, big_size=25, small_size=10.5)
        x += 5.05
    textbox(s, M, 11.7, FULL, 1.0,
            m.limitations or "采集数据来自本轮范围清单，正文判定可按证据编号回查原句和位置。",
            size=12, color=INK, spacing=1.4)
    rule(s, M, 12.95, FULL, color=LINE)
    textbox(s, M, 13.3, FULL, 1.2,
            f"运行目录 {run_dir.name}　｜　{m.mode}　｜　示例编号 E002 和 E110 沿用原演示案例。",
            size=11.5, color=GREY, spacing=1.4)
    value_band(s, "同一篇施引论文可能引用多篇代表作。关系按目标分别统计，独立来源跨目标去重。",
               y=15.0)

    # ---------------------------------------------------------------- 3 案例主线
    s = new_slide(prs, CONTENT)
    band_title(s, "案例主线：一个名字，走完五步")
    chain = [
        ("1　输入", "上海交通大学陈露，按姓名、机构、主页和 ORCID 核验身份。",
         f"作品 {scope['publication_years'][0]}–{scope['publication_years'][1]} 年，施引 {scope['citation_years'][0]}–{scope['citation_years'][1]} 年。"),
        ("2　代表作", f"{len(m.ranking)} 篇计分，按{audit['cutoff_label']}及稳定率门槛选出 {n} 篇。",
         f"入选作品稳定率为 {m.stability}。"),
        ("3　施引分析", f"{cov['after_dedup']} 对关系涉及 {cov['unique_sources']} 个独立来源。",
         f"{count} 条证据记录，{in_text} 条来自正文，合计 {cov['judged']} 个支持单元。"),
        ("4　原文证据", "原稿示例 E110 把 LGESQL 当基线，记方法采用，可与页号、字符区间对齐。",
         "证据带编号、位置与所读版本，谁都能回读。"),
        ("5　决策", "原稿示例 E002 展示了如何根据句子主语复核判定。",
         "按来源和代表作汇总，保留逐句判断。"),
    ]
    x = M
    for head, body, gain in chain:
        card(s, x, 3.3, 5.5, 6.7)
        textbox(s, x + 0.45, 3.65, 4.6, 0.9, head, size=11.5, color=NAVY, bold=True, spacing=1.0)
        textbox(s, x + 0.45, 4.55, 4.6, 2.9, body, size=9.4, color=INK, spacing=1.45)
        rule(s, x + 0.45, 7.55, 4.6, color=GOLD, width=0.75)
        textbox(s, x + 0.45, 7.75, 4.6, 2.0, gain, size=9.2, color=GREY, spacing=1.4)
        x += 6.1
    card(s, M, 10.35, 19.0, 2.45, fill=WHITE, line=LINE)
    textbox(s, M + 0.6, 10.6, 17.8, 1.2,
            "“In the experiments, we choose LGESQL (Cao et al., 2021) as our base model given its "
            "superior performance.”", size=10.5, color=INK, spacing=1.4)
    textbox(s, M + 0.6, 11.9, 17.8, 0.8, "E110　施引论文 p.7　Model Comparison　字符 18429–18534",
            size=9.6, color=GREY, spacing=1.0)
    card(s, 21.4, 10.35, 10.7, 2.45, fill=PALE)
    textbox(s, 22.0, 10.6, 9.5, 1.9,
            "同一篇论文的两句话，主语不同，性质就不同：一句在介绍，一句在采用。",
            size=9.8, color=NAVY, spacing=1.4)
    textbox(s, M, 13.15, FULL, 1.2,
            f"本轮有 {cov['no_fulltext']} 次未取得全文，{cov['cited_but_no_context']} 次未定位到语境，"
            f"{cov['pdf_mismatch']} 次标题不符。缺少正文证据时，引用用途记为未知。", size=10.5, color=INK, spacing=1.45)
    value_band(s, "这条链上每一步都留了可回读的位置：换一个人，凭编号还找得到同一句原文。", y=14.9)

    # ---------------------------------------------------------------- 4 代表作识别
    s = new_slide(prs, CONTENT)
    band_title(s, f"代表作筛选从 {scope['candidates']} 篇候选到 {n} 篇入选")
    picture(s, fig / "fig_score_curve.png", M, 3.35, w=18.8)
    textbox(s, M, 12.45, 18.8, 1.0,
            f"计分表覆盖 {len(m.ranking)} 篇，入选作品稳定率为 {m.stability}。金点同时满足基准和稳定率要求。",
            size=10.5, color=GREY, spacing=1.3)
    label(s, 21.3, 3.25, 10.7, "综合分怎么算")
    bullets(s, 21.3, 4.5, 10.7, 5.6, [
        ("七项评分　", "对数被引、通讯、首位、末位、会议期刊、主题匹配和综述降权。通讯与末位互斥。"),
        ("稳定率　", f"{m.scenarios}。逐库计算达标比例，取有记录各库的最低值。"),
        ("入选条件　", f"{audit['cutoff_label']}，稳定率 ≥ {audit['stability_threshold']:.2f}。"),
    ], size=11)
    rule(s, 21.3, 9.85, 10.7, color=LINE)
    textbox(s, 21.3, 10.15, 10.7, 0.9, "候选作品与施引记录", size=11, color=GOLD, bold=True, spacing=1.0)
    textbox(s, 21.3, 11.05, 10.7, 3.0,
            f"确认 {m.confirmed} 篇，待定 {m.pending} 篇。只有确认归属的作品进入筛选。"
            f"{cov['candidate_total']} 条施引记录来自对入选代表作的后续检索。", size=11, color=INK, spacing=1.45)
    scored = "、".join(f"{k} {v} 篇" for k, v in audit["scored"].items())
    value_band(s, f"各库分别计分（{scored}）。同一作品可被多库收录，缺失库不计零分。", y=14.9)

    # ---------------------------------------------------------------- 数据源及召回范围
    s = new_slide(prs, CONTENT)
    band_title(s, "数据源分工与施引召回范围")
    sources = [
        ("OpenAlex", "作者档案、作品列表、被引数"),
        ("Semantic Scholar", "施引文献、引用片段与意图"),
        ("Crossref", "题录、DOI 与出版信息"),
        ("ORCID", "身份锚点，作品列表"),
        ("DBLP", "计算机领域作品校验"),
        ("OpenCitations", "开放引用关系"),
        ("arXiv 与开放版本", "全文与所读版本"),
        ("Clarivate / WoS", "本轮启用" if scope["sources"].get("clarivate") else "本轮未启用"),
    ]
    x0, y0 = M, 3.3
    for i, (name, desc) in enumerate(sources):
        key = name.lower().replace(" ", "_")
        if scope["sources"].get(key) is False:
            desc = "本轮未启用"
        col = i % 4
        row = i // 4
        x = x0 + col * 7.7
        y = y0 + row * 3.35
        card(s, x, y, 7.2, 2.95)
        textbox(s, x + 0.55, y + 0.4, 6.1, 0.9, name, size=13, color=NAVY, bold=True, spacing=1.0)
        textbox(s, x + 0.55, y + 1.35, 6.1, 1.35, desc, size=10.5, color=GREY, spacing=1.35)
    rule(s, M, 10.35, FULL, color=LINE)
    kpi(s, M, 10.8, 5.6, str(cov["candidate_total"]), "原始施引记录")
    kpi(s, 7.6, 10.8, 5.6, str(cov["after_dedup"]), "施引关系对")
    kpi(s, 13.4, 10.8, 5.6, str(cov["unique_sources"]), "独立施引来源")
    kpi(s, 19.2, 10.8, 5.6, str(cov.get("titles_registry_people", "—")), "头衔名册人数")
    textbox(s, 25.0, 10.85, 7.1, 3.4,
            f"头衔核验中，{cov.get('titled_orcid_confirmed', '—')} 篇来源有 ORCID 确认，"
            f"{cov.get('titled_name_only', '—')} 篇仅姓名命中。",
            size=10.5, color=INK, spacing=1.4)
    value_band(s, m.recall_note, y=14.6)

    # ---------------------------------------------------------------- 5 正文定位
    s = new_slide(prs, CONTENT)
    band_title(s, f"全文尝试 {cov['fulltext_attempted']} 次，定位到语境 {cov['located']} 对")
    picture(s, fig / "fig_funnel.png", 12.6, 3.3, w=19.2)
    label(s, M, 3.25, 10.3, "两道校验")
    bullets(s, M, 4.5, 10.3, 6.4, [
        ("认文档　", f"解析后检查标题相似度，本轮拒收 {cov['pdf_mismatch']} 次。"),
        ("认条目　", "引用标记要落进参考文献条目，编号与年份都对得上。"),
        ("三条路径　", "编号最硬，标题关键词与作者-年份只补召回。"),
    ], size=11)
    label(s, M, 10.4, 10.3, "为什么先认文档")
    textbox(s, M, 11.65, 10.3, 2.6,
            "开放链接常指向预印本、勘误版甚至别的论文；先认文档，能省掉对错文档的无效定位，"
            "也避免把别人的正文记到目标学者头上。", size=11, color=INK, spacing=1.45)
    value_band(s, "标题不符的文档单列待查。缺少可核对的正文时，引用用途保留为未知。", y=14.7)

    # ---------------------------------------------------------------- 6 性质判断
    s = new_slide(prs, CONTENT)
    band_title(s, "性质判断：被引不等于认可，先把关系拆开")
    picture(s, fig / "fig_composition.png", M, 3.3, w=18.4)
    textbox(s, M, 12.0, 18.4, 1.0,
            f"按代表作统计 {in_text} 条正文证据的类别分布。同一支持单元可包含多条证据。",
            size=10.5, color=GREY, spacing=1.3)
    textbox(s, M, 12.95, 18.4, 0.8, "逐条证据记录三个判断字段", size=10.5, color=GOLD,
            bold=True, spacing=1.0)
    chips = [("对象", "被引论文本身，或其数据与工具"), ("功能", "背景、比较、复用，或当基线"),
             ("立场", "作依据撑结论，还是被质疑")]
    cx = M
    for head, body in chips:
        card(s, cx, 13.85, 5.9, 2.3)
        textbox(s, cx + 0.45, 14.05, 5.1, 0.8, head, size=10.5, color=NAVY, bold=True, spacing=1.0)
        textbox(s, cx + 0.45, 14.85, 5.1, 1.2, body, size=9.5, color=GREY, spacing=1.3)
        cx += 6.25
    label(s, 21.1, 3.25, 10.9, "五个类别")
    bullets(s, 21.1, 4.5, 10.9, 6.0, [
        ("背景提及　", "在引言或相关工作里被列举，说明存在。"),
        ("背景对比　", "作对照基线或相关工作比较。"),
        ("数据复用　", "取用数据集、评测集或代码。"),
        ("正向类别　", "方法采用、方法扩展或结果正面。"),
        ("负向与未判定　", "明确批评，或证据不足。"),
    ], size=10.5, gap=4)
    rule(s, 21.1, 10.55, 10.9, color=LINE)
    textbox(s, 21.1, 10.85, 10.9, 3.0,
            "类别一混，区别就被抹掉：LGESQL 的价值在方法，WebSRC 在资源。",
            size=10.5, color=INK, spacing=1.4)
    value_band(s, "一条结论能被拆开引用，也就能被拆开质疑；结构清楚，才敢讲影响力。", y=16.55)

    # ---------------------------------------------------------------- 7 主语规则
    s = new_slide(prs, CONTENT)
    band_title(s, "主语规则：介绍别人，不等于使用别人")
    # 左卡：背景
    card(s, M, 3.3, 14.6, 6.5)
    textbox(s, M + 0.7, 3.75, 13.2, 0.9, "被记成背景", size=12, color=GREY, bold=True, spacing=1.0)
    textbox(s, M + 0.7, 4.7, 13.2, 2.6,
            "“Cao et al. (2021) further improve relations modeling by line graph neural networks.”",
            size=12, color=INK, spacing=1.45)
    textbox(s, M + 0.7, 7.35, 13.2, 1.6, "p.3　Text-to-SQL　E002｜主语是被引工作本身",
            size=10.5, color=GREY, spacing=1.2)
    textbox(s, M + 0.7, 8.6, 13.2, 1.0, "在介绍这项工作总结，不是在采用它", size=10.5, color=NAVY, spacing=1.2)
    # 右卡：采用
    card(s, 17.5, 3.3, 14.6, 6.5)
    textbox(s, 18.2, 3.75, 13.2, 0.9, "被记成方法采用", size=12, color=NAVY, bold=True, spacing=1.0)
    textbox(s, 18.2, 4.7, 13.2, 2.6,
            "“In the experiments, we choose LGESQL (Cao et al., 2021) as our base model given its "
            "superior performance.”", size=12, color=INK, spacing=1.45)
    textbox(s, 18.2, 7.35, 13.2, 1.6, "p.7　Model Comparison　E110｜主语是施引工作",
            size=10.5, color=GREY, spacing=1.2)
    textbox(s, 18.2, 8.6, 13.2, 1.0, "把方法拿来当基线，属于采用", size=10.5, color=NAVY, spacing=1.2)
    # 规则
    label(s, M, 10.6, 30.3, "规则怎么落地")
    bullets(s, M, 11.85, 30.3, 4.4, [
        ("触发　", "正向类别、无第一人称标记、命中作者-年份或编号引用，三者同时成立。"),
        ("动作　", "主语是被引论文本身即降为背景，并在证据里记下触发规则，复核时一眼看到原因。"),
        ("边界　", "主语是施引工作作主语的句子不受影响；规则只收缩虚增，不放过真采用。"),
    ], size=11, gap=6)
    value_band(s, "示例中的 E002 和 E110 展示主语怎样影响判定。本轮正向单元数以覆盖统计为准。",
               y=15.0)
    # ---------------------------------------------------------------- 8 证据卡
    s = new_slide(prs, CONTENT)
    band_title(s, "证据卡示例与复核方法")
    card(s, M, 3.3, 19.4, 11.4, fill=WHITE, line=LINE)
    textbox(s, M + 0.8, 3.7, 8.0, 0.9, "E110", size=14, color=NAVY, bold=True, spacing=1.0)
    textbox(s, M + 3.4, 3.7, 12.0, 0.9, "目标论文　LGESQL　｜　类别　方法采用", size=11, color=GREY, spacing=1.0)
    rule(s, M + 0.8, 4.65, 17.8, color=LINE)
    textbox(s, M + 0.8, 4.95, 17.8, 3.4,
            "“In the experiments, we choose LGESQL (Cao et al., 2021) as our base model given its "
            "superior performance.”", size=12.5, color=INK, spacing=1.5)
    fields = [
        ("位置", "p.7　Model Comparison on Downstream Tasks"),
        ("区间", "字符 18429–18534（解析文本内的起止）"),
        ("标签", "object=method　function=use　stance=positive"),
        ("版本", "preprint　https://arxiv.org/pdf/2210.11888.pdf"),
    ]
    y = 8.6
    for name, val in fields:
        textbox(s, M + 0.8, y, 2.2, 0.9, name, size=10.5, color=NAVY, bold=True, spacing=1.2)
        textbox(s, M + 3.1, y, 15.6, 1.0, val, size=10.5, color=INK, spacing=1.2)
        y += 1.42
    card(s, 22.3, 3.3, 9.9, 11.4, fill=PALE)
    textbox(s, 22.9, 3.75, 8.7, 0.9, "复核查什么", size=12, color=NAVY, bold=True, spacing=1.0)
    bullets(s, 22.9, 4.85, 8.7, 8.6, [
        ("找得到　", "按页号与字符区间回读原句。"),
        ("认得准　", "标题、年份、条目标题都对得上。"),
        ("说得清　", "类别与标签写在证据里，不靠口径复述。"),
        ("修得了　", f"本轮 {count} 条记录中，{read_ok} 条有版本信息。"),
    ], size=10.5, gap=8)
    value_band(s, "任何一条结论都能被第三方按页号与版本复核：报告、看板与证据表共用同一编号。", y=15.25)

    # ---------------------------------------------------------------- 9 结果表
    s = new_slide(prs, CONTENT)
    band_title(s, f"{n} 篇代表作的评分与正文证据")
    rows = [["代表作", "年份", "被引", "基准分", "稳定率", "证据条数", "正向类", "数据复用"]]
    for rep in m.papers:
        paper = rep["paper"]
        cats = m.evidence_counts(paper["paper_id"])
        rows.append([
            short_name(paper["title"]), str(paper["year"]), str(paper["citation_count"]),
            f"{rep['score']:.2f}", f"{rep['stability']:.2f}", str(cats.total()),
            str(cats["positive"]), str(cats["data_reuse"]),
        ])
    widths = [6.3, 3.0, 3.2, 3.4, 3.4, 4.0, 3.0, 4.0]
    shape = s.shapes.add_table(len(rows), len(rows[0]), Cm(M), Cm(3.35), Cm(sum(widths)), Cm(7.4))
    table = shape.table
    for i, w in enumerate(widths):
        table.columns[i].width = Cm(w)
    for r, row in enumerate(rows):
        table.rows[r].height = Cm(5.8 / n if r else 1.55)
        for c, val in enumerate(row):
            cell = table.cell(r, c)
            cell.text = ""
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.margin_left = Cm(0.3)
            cell.margin_right = Cm(0.15)
            cell.fill.solid()
            cell.fill.fore_color.rgb = RGBColor(0xEE, 0xF2, 0xF8) if r == 0 else WHITE
            para = cell.text_frame.paragraphs[0]
            para.alignment = PP_ALIGN.LEFT if c == 0 else PP_ALIGN.CENTER
            run = para.add_run()
            run.text = val
            run.font.name = FONT
            run.font.size = Pt(11.5)
            run.font.bold = r == 0
            run.font.color.rgb = NAVY if r == 0 else INK
    rule(s, M, 11.05, FULL, color=LINE)
    textbox(s, M, 11.4, FULL, 1.0,
            f"末三列共涉及 {in_text} 条正文证据，另有 {count - in_text} 条参考文献记录。表内正向类包含方法采用、方法扩展和结果正面。",
            size=11, color=GREY, spacing=1.3)
    label(s, M, 12.35, 14.6, "怎样解读表格")
    textbox(s, M, 13.6, 14.6, 1.3,
            "基准分反映作品入选依据，被引数来自文献库。", size=11, color=INK, spacing=1.4)
    textbox(s, M, 14.85, 14.6, 1.3,
            "逐句证据反映可核验的用途，缺失全文时用途未知。", size=11, color=INK, spacing=1.4)
    label(s, 17.4, 12.35, 14.7, "怎么算正向")
    textbox(s, 17.4, 13.6, 14.7, 2.6,
            "对同一施引来源和同一代表作的证据进行合并。数据复用单列，启发式降级判定的正向单元单列。",
            size=11, color=INK, spacing=1.45)
    value_band(s, f"{in_text} 条正文证据归为 {cov['judged']} 个支持单元，其中 {cov['positive']} 个为正向支持。", y=16.7)

    # ---------------------------------------------------------------- 10 核心四问
    s = new_slide(prs, CONTENT)
    band_title(s, "作业四问：拿一条证据走完全程")
    qs = [
        ("问一　判断依据在哪",
         "每条判断都挂在证据编号上：E110 指向 p.7 字符 18429–18534 的原句，报告、看板、"
         "证据表共用这一个编号，任一处结论可回读到同一句原文。",
         f"本轮 {count} 条证据中有 {read_ok} 条记录所读版本"),
        ("问二　原文为什么这样判",
         "同一篇被引论文，两句话性质不同：E002 的主语是被引工作本身，记背景；E110 的主语是"
         "施引工作，且把方法当基线，记方法采用。判性质看主语与动作，不看被引次数。",
         "落点　E002 背景 ／ E110 方法采用"),
        ("问三　下一步凭什么动作",
         "只有题录或片段过短时，先取开放全文比标题；文档不符就换版本，换不到就停，不拿摘要"
         "硬判；身份与机构对不上，再查 ORCID 档案，仍不符只记姓名命中。",
         "落点　三处触发点：取全文、换版本、查身份"),
        ("问四　缺材料结论怎么调",
         f"无全文 {cov['no_fulltext']} 次、无语境 {cov['cited_but_no_context']} 次、标题不符 {cov['pdf_mismatch']} 次。"
         f"结论限于 {cov['judged']} 个支持单元。未发现可核验证据时，引用用途仍未知。",
         "落点　三类损耗方向不同，不合成一个比例"),
    ]
    for i, (head, body, foot) in enumerate(qs):
        x = M if i % 2 == 0 else 17.4
        y = 3.25 if i < 2 else 9.3
        card(s, x, y, 14.6, 5.35, fill=PALE if i % 2 else WHITE, line=None if i % 2 else LINE)
        textbox(s, x + 0.75, y + 0.5, 13.2, 0.9, head, size=13, color=GOLD, bold=True, spacing=1.0)
        textbox(s, x + 0.75, y + 1.5, 13.1, 2.6, body, size=11, color=INK, spacing=1.45)
        textbox(s, x + 0.75, y + 4.15, 13.1, 0.9, foot, size=10, color=GREY, spacing=1.0)
    value_band(s, "四问合起来是一句话：换一个人拿到这套文件，能按编号把每个结论重走一遍。", y=15.9)

    # ---------------------------------------------------------------- 11 局限
    s = new_slide(prs, CONTENT)
    band_title(s, "还能说什么，不能说什么")
    label(s, M, 3.2, 9.4, "三类损耗")
    bullets(s, M, 4.45, 9.4, 4.6, [
        (f"无全文 {cov['no_fulltext']} 次　", "付费墙或没有开放版本，用途记未知。"),
        (f"有全文无语境 {cov['cited_but_no_context']} 次　", "正文里找不到可锚定的句子，不升格。"),
        (f"标题拒收 {cov['pdf_mismatch']} 次　", "文档与目标论文不符，宁可少一条。"),
    ], size=10.8, gap=6)
    textbox(s, M, 7.95, 9.4, 2.2,
            "三类损耗方向不同：缺全文、缺句子、缺正确文档，不能合成一个比例。",
            size=10.8, color=INK, spacing=1.45)
    textbox(s, M, 10.85, 9.4, 2.4,
            f"以 {cov['fulltext_attempted']} 次全文尝试为分母，解析成功 {cov['fulltext_success']} 次。",
            size=10.8, color=GREY, spacing=1.45)
    label(s, 11.9, 3.2, 9.0, "关键词基线的位置")
    textbox(s, 11.9, 4.45, 9.0, 2.6,
            "46 条人工标注引文作金标，纯关键词规则 macro-F1 为 0.16（95% CI 0.08–0.29）。"
            "它认得出「提到数据集」，分不清「提到」与「使用」。",
            size=10.8, color=INK, spacing=1.45)
    textbox(s, 11.9, 7.55, 9.0, 2.2,
            "靠词表判性质，天花板就落在这里。", size=10.8, color=INK, spacing=1.45)
    textbox(s, 11.9, 10.55, 9.0, 2.4,
            "它的用处是给出对照线：三判与主语复核要跨过 0.16，才算真改动。",
            size=10.8, color=GREY, spacing=1.45)
    label(s, 21.4, 3.2, 10.6, "人工复核与下一步")
    textbox(s, 21.4, 4.45, 10.6, 2.6,
            "抽检进度以同一轮独立复核表为准。"
            "仅有系统判定时，无法报告人工锚定准确率。",
            size=10.8, color=INK, spacing=1.45)
    textbox(s, 21.4, 7.55, 10.6, 2.2,
            "下一步：把抽样复核补完，把初判改成可引用的判定。",
            size=10.8, color=NAVY, spacing=1.45)
    textbox(s, 21.4, 10.55, 10.6, 2.4,
            "对照设计：同口径换学者重跑，比类别分布，不比被引总数。",
            size=10.8, color=GREY, spacing=1.45)
    card(s, M, 13.1, FULL, 3.0, fill=PALE)
    textbox(s, M + 0.7, 13.45, 7.6, 0.9, "一处已承认的误判", size=11, color=GOLD, bold=True,
            spacing=1.0)
    textbox(s, M + 0.7, 14.35, FULL - 1.4, 1.6,
            "主语规则上线前，把「介绍这项工作总结」的句子也记成了方法采用；同批回读后，这两条降为背景，"
            "汇报时区分历史调试案例和本轮统计。", size=11, color=INK, spacing=1.45)
    rule(s, M, 16.55, FULL, color=LINE)
    textbox(s, M, 16.9, FULL, 1.8,
            f"结论限于陈露老师本轮入选的 {n} 篇代表作。有全文但缺少可定位语境时，无法判断引用立场。",
            size=12, color=NAVY, spacing=1.45)

    # ---------------------------------------------------------------- 11 封底
    s = new_slide(prs, "封底-1")
    textbox(s, 3.2, 3.55, 27.5, 3.2, "谢谢", size=52, color=WHITE, bold=True, spacing=1.0)
    textbox(s, 3.2, 7.0, 27.5, 1.2, "著名学者引用智能体　｜　陈露副教授代表作引用影响力调研",
            size=15, color=WHITE, spacing=1.2)
    textbox(s, 3.2, 8.45, 27.5, 1.1, "文艺凯　朱陈昊　王钧　｜　2026 年 12 月", size=13, color=WHITE, spacing=1.2)

    prs.save(str(out))
    print(f"done: {out}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True, help="包含采集、判读及覆盖统计的同一运行目录")
    ap.add_argument("--template", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fig-dir", required=True)
    args = ap.parse_args()
    build(Path(args.template), Path(args.out), Path(args.fig_dir), Path(args.run))


if __name__ == "__main__":
    main()
