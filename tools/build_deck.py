# -*- coding: utf-8 -*-
"""按「深海金芒」模板重造汇报稿：结果讲清楚，改进方法讲透，图都用本轮真实数据重画。

用法：
    python tools/build_deck.py --template <原pptx> --out <新pptx> [--fig-dir <dir>]
"""

from __future__ import annotations

import argparse
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Cm, Pt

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
    for lay in prs.slide_masters[1].slide_layouts:
        if lay.name == layout_name:
            return prs.slides.add_slide(lay)
    raise KeyError(layout_name)


def clear_slides(prs):
    sld_id_lst = prs.slides._sldIdLst
    for sld_id in list(sld_id_lst):
        prs.part.drop_rel(sld_id.rId)
        sld_id_lst.remove(sld_id)


def build(template: Path, out: Path, fig: Path):
    prs = Presentation(str(template))
    clear_slides(prs)
    CONTENT = "内容页-白底"

    # ---------------------------------------------------------------- 1 封面
    s = new_slide(prs, "封面")
    textbox(s, 2.1, 2.0, 22.0, 1.0, "《自然语言处理》课程作业", size=16, color=WHITE, spacing=1.0)
    textbox(s, 2.0, 3.15, 30.0, 3.6, "著名学者引用智能体", size=60, color=WHITE, bold=True, spacing=1.0)
    textbox(s, 2.1, 6.85, 30.0, 1.5, "把「被引 278 次」拆成可回查的原文证据", size=23, color=WHITE, spacing=1.0)
    textbox(s, 5.7, 9.85, 23.0, 1.6, "文艺凯　朱陈昊　王钧", size=28, color=NAVY, bold=True,
            align=PP_ALIGN.CENTER, spacing=1.0)
    textbox(s, 5.7, 11.6, 23.0, 1.2, "2026 年 12 月　｜　上海交通大学", size=17, color=GREY,
            align=PP_ALIGN.CENTER, spacing=1.0)

    # ---------------------------------------------------------------- 2 一页看全
    s = new_slide(prs, CONTENT)
    band_title(s, "流水线四步：从名字到可回查的证据")
    stages = [
        ("01", "代表作识别", "ORCID 反查作者档案，作品列表扩充候选，打分曲线定四篇", "1481 条候选"),
        ("02", "施引召回", "七源交叉取被引与施引，同一 DOI 归并成一个来源", "825 篇归一"),
        ("03", "正文定位", "只取开放版本，认文档、认条目，再找引用句与页号", "248 条语境"),
        ("04", "性质判断", "对象、功能、立场三判\n按主语复核，团队引用另列", "242 条单元"),
    ]
    x = M
    for num, head, body, prod in stages:
        textbox(s, x, 3.25, 2.0, 0.9, num, size=12.5, color=GOLD, bold=True, spacing=1.0)
        textbox(s, x + 1.3, 3.15, 6.3, 0.9, head, size=15.5, color=NAVY, bold=True, spacing=1.0)
        textbox(s, x + 1.3, 4.15, 6.1, 2.4, body, size=11.5, color=INK, spacing=1.45)
        textbox(s, x + 1.3, 6.9, 6.1, 0.9, prod, size=11, color=GOLD, bold=True, spacing=1.0)
        x += 7.6
    rule(s, M, 8.35, FULL, color=LINE)
    nums = [("1481", "候选被引"), ("825", "DOI 归并后"), ("414 / 354", "全文尝试 / 成功"),
            ("248", "定位到语境"), ("242", "支持单元"), ("3", "正向支持")]
    x = M
    for big, small in nums:
        kpi(s, x, 8.95, 4.9, big, small, big_size=25, small_size=10.5)
        x += 5.05
    textbox(s, M, 11.7, FULL, 1.0,
            "四步都吃同一份证据文件：报告、看板与证据表共用一个编号，任一数字可按编号落回原文。",
            size=12, color=INK, spacing=1.4)
    rule(s, M, 12.95, FULL, color=LINE)
    textbox(s, M, 13.3, FULL, 1.2,
            "本轮真实联网跑，墙钟 35 分钟；OpenAlex 晚间配额打满时按设计回落缓存并在日志留痕。",
            size=11.5, color=GREY, spacing=1.4)
    value_band(s, "被引 278 次只能说明关注度；把 242 条单元落回原句，才说得清关注落在方法、资源还是背景。",
               y=15.0)

    # ---------------------------------------------------------------- 3 案例主线
    s = new_slide(prs, CONTENT)
    band_title(s, "案例主线：一个名字，走完五步")
    chain = [
        ("1　输入", "陈露，上海交通大学副教授，自然语言处理方向。只给姓名与机构，不给论文清单。",
         "候选来自 ORCID 档案的作品列表，1481 条，分母可复算。"),
        ("2　代表作", "46 篇候选按四项加权打分，断层落在 6.00，选出四篇，稳定率 0.92。",
         "门槛由断点定，不预设篇数。"),
        ("3　正向引用", "LGESQL 被引 278 次；825 篇来源归一，定位 248 条语境，判读 242 个单元。",
         "三判拆开，背景不算影响力。"),
        ("4　原文证据", "E110：施引工作把 LGESQL 当基线，记方法采用，可与页号、字符区间对齐。",
         "证据带编号、位置与所读版本，谁都能回读。"),
        ("5　决策", "读到 E002 发现主语误判，补主语规则并回读全批。",
         "正向 5 改 3，旧结论作废留痕。"),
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
            "表述克制：只声明被验证的 242 个单元；无全文 60 篇、无语境 81 篇、标题不符 25 篇都计入损耗，"
            "不折成比例，也不拿被引总数当影响力。", size=10.5, color=INK, spacing=1.45)
    value_band(s, "这条链上每一步都留了可回读的位置：换一个人，凭编号还找得到同一句原文。", y=14.9)

    # ---------------------------------------------------------------- 4 代表作识别
    s = new_slide(prs, CONTENT)
    band_title(s, "代表作识别：一条分数曲线，四个入选")
    picture(s, fig / "fig_score_curve.png", M, 3.35, w=18.8)
    textbox(s, M, 12.45, 18.8, 1.0,
            "46 篇候选的综合分与入选线 6.00；四个金点即最终代表作，稳定率同为 0.92。",
            size=10.5, color=GREY, spacing=1.3)
    label(s, 21.3, 3.25, 10.7, "综合分怎么算")
    bullets(s, 21.3, 4.5, 10.7, 5.6, [
        ("四项加权　", "被引数（OA 与 S2 取高）、作者位次、会议与期刊、方向对口。"),
        ("稳定率　", "权重 ±10% 扰动 13 次，仍进前四的比例。"),
        ("入选线　", "6.00，由分数断点定，不预设篇数。"),
    ], size=11)
    rule(s, 21.3, 9.85, 10.7, color=LINE)
    textbox(s, 21.3, 10.15, 10.7, 0.9, "改进　候选从哪来", size=11, color=GOLD, bold=True, spacing=1.0)
    textbox(s, 21.3, 11.05, 10.7, 3.0,
            "不按姓名检索，而是用 ORCID 反查 OpenAlex 档案，再取其作品列表：候选 1481 条，"
            "分母可复算，换一个人重跑不会换一套候选。", size=11, color=INK, spacing=1.45)
    value_band(s, "入选不靠预设篇数：分数断层处就是门槛，换数据重跑，门槛会跟着数据动。", y=14.9)

    # ---------------------------------------------------------------- 4 七个源
    s = new_slide(prs, CONTENT)
    band_title(s, "施引召回：七个源各管一段，身份钉在 ORCID 上")
    sources = [
        ("OpenAlex", "作者档案、作品列表、被引数"),
        ("Semantic Scholar", "施引文献、引用片段与意图"),
        ("Crossref", "题录、DOI 与出版信息"),
        ("ORCID", "身份锚点，作品列表"),
        ("DBLP", "计算机领域作品校验"),
        ("OpenCitations", "开放引用关系"),
        ("arXiv 与开放版本", "全文与所读版本"),
        ("Clarivate / WoS", "商业库，默认关闭，换账号再开"),
    ]
    x0, y0 = M, 3.3
    for i, (name, desc) in enumerate(sources):
        col = i % 4
        row = i // 4
        x = x0 + col * 7.7
        y = y0 + row * 3.35
        card(s, x, y, 7.2, 2.95)
        textbox(s, x + 0.55, y + 0.4, 6.1, 0.9, name, size=13, color=NAVY, bold=True, spacing=1.0)
        textbox(s, x + 0.55, y + 1.35, 6.1, 1.35, desc, size=10.5, color=GREY, spacing=1.35)
    rule(s, M, 10.35, FULL, color=LINE)
    kpi(s, M, 10.8, 5.6, "1481", "候选被引")
    kpi(s, 7.6, 10.8, 5.6, "825", "DOI 归并后")
    kpi(s, 13.4, 10.8, 5.6, "823", "独立来源")
    kpi(s, 19.2, 10.8, 5.6, "7725", "头衔名册")
    textbox(s, 25.0, 10.85, 7.1, 3.4,
            "身份分三档：11 篇 ORCID 确认进名单；49 篇只记姓名命中，不进名单。",
            size=10.5, color=INK, spacing=1.4)
    value_band(s, "身份先定，数字才好数：同一个名字可能对应多人，名字对上不算证据，档案对上才算。", y=14.6)

    # ---------------------------------------------------------------- 5 正文定位
    s = new_slide(prs, CONTENT)
    band_title(s, "正文定位：两道校验，把 414 篇筛到 242 条")
    picture(s, fig / "fig_funnel.png", 12.6, 3.3, w=19.2)
    label(s, M, 3.25, 10.3, "两道校验")
    bullets(s, M, 4.5, 10.3, 6.4, [
        ("认文档　", "解析完先比标题相似度，对不上直接拒收，本轮 25 篇。"),
        ("认条目　", "引用标记要落进参考文献条目，编号与年份都对得上。"),
        ("三条路径　", "编号最硬，标题关键词与作者-年份只补召回。"),
    ], size=11)
    label(s, M, 10.4, 10.3, "为什么先认文档")
    textbox(s, M, 11.65, 10.3, 2.6,
            "开放链接常指向预印本、勘误版甚至别的论文；先认文档，能省掉对错文档的无效定位，"
            "也避免把别人的正文记到目标学者头上。", size=11, color=INK, spacing=1.45)
    value_band(s, "误拒 25 篇是承认下来的保守代价，可复查；错认一条，整段结论就作废。", y=14.7)

    # ---------------------------------------------------------------- 6 性质判断
    s = new_slide(prs, CONTENT)
    band_title(s, "性质判断：被引不等于认可，先把关系拆开")
    picture(s, fig / "fig_composition.png", M, 3.3, w=18.4)
    textbox(s, M, 12.0, 18.4, 1.0,
            "四条代表作的支持单元构成：背景提及占绝大多数，方法采用只有 3 条（LGESQL）。",
            size=10.5, color=GREY, spacing=1.3)
    textbox(s, M, 12.95, 18.4, 0.8, "一条候选引文要拆成三个字段才算单元", size=10.5, color=GOLD,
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
        ("方法采用　", "当基线、在其上改进，或结果被正面引用。"),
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
    value_band(s, "正向条数从 5 降到 3，换来的是「有人用了」四个字站得住；这是项目里唯一一次主动下调结果。",
               y=15.0)
    # ---------------------------------------------------------------- 8 证据卡
    s = new_slide(prs, CONTENT)
    band_title(s, "证据卡：一条证据长什么样，怎么被复核")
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
        ("修得了　", "332 条所读版本全部非空，缓存来源也能还原公开地址。"),
    ], size=10.5, gap=8)
    value_band(s, "任何一条结论都能被第三方按页号与版本复核：报告、看板与证据表共用同一编号。", y=15.25)

    # ---------------------------------------------------------------- 9 结果表
    s = new_slide(prs, CONTENT)
    band_title(s, "四篇代表作：证据结构比被引数字更说明问题")
    rows = [
        ["代表作", "年份", "被引", "综合分", "稳定率", "支持单元", "正向", "数据复用"],
        ["LGESQL", "2021", "278", "7.03", "0.92", "89", "3", "0"],
        ["SciEval", "2023", "212", "6.76", "0.92", "83", "0", "7"],
        ["Schema-Guided", "2020", "175", "6.57", "0.92", "73", "0", "0"],
        ["WebSRC", "2021", "146", "6.39", "0.92", "87", "1", "19"],
    ]
    widths = [6.3, 3.0, 3.2, 3.4, 3.4, 4.0, 3.0, 4.0]
    shape = s.shapes.add_table(len(rows), len(rows[0]), Cm(M), Cm(3.35), Cm(sum(widths)), Cm(7.4))
    table = shape.table
    for i, w in enumerate(widths):
        table.columns[i].width = Cm(w)
    for r, row in enumerate(rows):
        table.rows[r].height = Cm(1.45 if r else 1.55)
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
            "四篇稳定率同为 0.92：权重上下扰动后仍在入选集合，说明入选不靠一次调参的偶然。",
            size=11, color=GREY, spacing=1.3)
    label(s, M, 12.35, 14.6, "两种影响力形态")
    textbox(s, M, 13.6, 14.6, 1.3,
            "LGESQL 被当基础模型与对照基线，价值在方法。", size=11, color=INK, spacing=1.4)
    textbox(s, M, 14.85, 14.6, 1.3,
            "WebSRC 提供公共评测集，被反复取用，价值在资源。", size=11, color=INK, spacing=1.4)
    label(s, 17.4, 12.35, 14.7, "怎么算正向")
    textbox(s, 17.4, 13.6, 14.7, 2.6,
            "正向只含方法采用、方法扩展与结果正面；数据复用、背景对比、负向与未判定分开统计，"
            "背景与对比合计 204 条。", size=11, color=INK, spacing=1.45)
    value_band(s, "278 次被引里能被验证的采用只有 3 条：把结构讲清楚，比把数字写大更有说服力。", y=16.7)

    # ---------------------------------------------------------------- 10 核心四问
    s = new_slide(prs, CONTENT)
    band_title(s, "作业四问：拿一条证据走完全程")
    qs = [
        ("问一　判断依据在哪",
         "每条判断都挂在证据编号上：E110 指向 p.7 字符 18429–18534 的原句，报告、看板、"
         "证据表共用这一个编号，任一处结论可回读到同一句原文。",
         "落点　evidence.json 332 条，所读版本全部非空"),
        ("问二　原文为什么这样判",
         "同一篇被引论文，两句话性质不同：E002 的主语是被引工作本身，记背景；E110 的主语是"
         "施引工作，且把方法当基线，记方法采用。判性质看主语与动作，不看被引次数。",
         "落点　E002 背景 ／ E110 方法采用"),
        ("问三　下一步凭什么动作",
         "只有题录或片段过短时，先取开放全文比标题；文档不符就换版本，换不到就停，不拿摘要"
         "硬判；身份与机构对不上，再查 ORCID 档案，仍不符只记姓名命中。",
         "落点　三处触发点：取全文、换版本、查身份"),
        ("问四　缺材料结论怎么调",
         "缺全文 60 篇记用途未知，有全文无语境 81 篇不升格，标题不符 25 篇直接拒收；这些都不"
         "计入正向，报告只声明覆盖被验证的 242 条单元。",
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
        ("无全文 60 篇　", "付费墙或没有开放版本，用途记未知。"),
        ("有全文无语境 81 篇　", "正文里找不到可锚定的句子，不升格。"),
        ("标题拒收 25 篇　", "文档与目标论文不符，宁可少一条。"),
    ], size=10.8, gap=6)
    textbox(s, M, 7.95, 9.4, 2.2,
            "三类损耗方向不同：缺全文、缺句子、缺正确文档，不能合成一个比例。",
            size=10.8, color=INK, spacing=1.45)
    textbox(s, M, 10.85, 9.4, 2.4,
            "报数口径写明分母：414 篇尝试、354 篇解析成功，不拿 1481 当分母。",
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
            "分层抽样表已生成，结论栏仍空。本稿所有判定都是系统初判，"
            "涉及修正处未声称已获人工确认。",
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
            "正向由 5 条改成 3 条，旧结论作废并在记录里留痕。", size=11, color=INK, spacing=1.45)
    rule(s, M, 16.55, FULL, color=LINE)
    textbox(s, M, 16.9, FULL, 1.8,
            "结论只适用于陈露老师的四篇代表作：不外推到其他学者，也不把「有全文但无语境」当成负向证据。",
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
    ap.add_argument("--template", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--fig-dir", required=True)
    args = ap.parse_args()
    build(Path(args.template), Path(args.out), Path(args.fig_dir))


if __name__ == "__main__":
    main()
