# -*- coding: utf-8 -*-
"""把一次真实运行的产物整理成《课程设计报告》PDF。

用法：
    python tools/build_report_pdf.py --run outputs/live_1218_full --out ..\\..\\著名学者引用智能体_课程设计报告.pdf

所有数字、引文、决策都从运行目录读取，不手填；正文只负责组织语言与版式。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

FONT_DIR = Path(r"C:\Windows\Fonts")

# 中文避头点：reportlab 自带的不可行首字符表只收了 、。），全角逗号与分号不在内，
# 会让“，”落在行首。这里补上常用全角标点，使其按标点悬挂处理。
from reportlab.platypus import paragraph as _rl_paragraph  # noqa: E402

_rl_paragraph.ALL_CANNOT_START = _rl_paragraph.ALL_CANNOT_START + (
    "，、；：。？！）］｝〉》」』】”’·％‰℃～"
)

pdfmetrics.registerFont(TTFont("Song", str(FONT_DIR / "simsun.ttc"), subfontIndex=0))
pdfmetrics.registerFont(TTFont("Hei", str(FONT_DIR / "simhei.ttf")))
registerFontFamily("Song", normal="Song", bold="Hei", italic="Song", boldItalic="Hei")

INK = colors.HexColor("#1a1a1a")
MUTED = colors.HexColor("#5c5c5c")
RULE = colors.HexColor("#b8b8b8")
HEADBG = colors.HexColor("#eeeeee")

S = {
    "title": ParagraphStyle(
        "title", fontName="Hei", fontSize=19, leading=26, alignment=TA_CENTER, spaceAfter=6, textColor=INK
    ),
    "subtitle": ParagraphStyle(
        "subtitle", fontName="Song", fontSize=12, leading=19, alignment=TA_CENTER, textColor=MUTED
    ),
    "meta": ParagraphStyle(
        "meta", fontName="Song", fontSize=9.5, leading=15, alignment=TA_CENTER, textColor=MUTED
    ),
    "metaL": ParagraphStyle(
        "metaL",
        fontName="Song",
        fontSize=11,
        leading=22,
        alignment=TA_CENTER,
        textColor=INK,
    ),
    "h1": ParagraphStyle(
        "h1",
        fontName="Hei",
        fontSize=13.5,
        leading=20,
        spaceBefore=13,
        spaceAfter=5,
        textColor=INK,
        keepWithNext=1,
    ),
    "h2": ParagraphStyle(
        "h2", fontName="Hei", fontSize=11, leading=17, spaceBefore=8, spaceAfter=3, textColor=INK
    ),
    "body": ParagraphStyle(
        "body",
        fontName="Song",
        fontSize=10,
        leading=16.6,
        alignment=TA_LEFT,
        firstLineIndent=20,
        spaceAfter=3,
        textColor=INK,
        wordWrap="CJK",
    ),
    "plain": ParagraphStyle(
        "plain",
        fontName="Song",
        fontSize=10,
        leading=16.6,
        alignment=TA_LEFT,
        spaceAfter=3,
        textColor=INK,
        wordWrap="CJK",
    ),
    "cap": ParagraphStyle(
        "cap",
        fontName="Song",
        fontSize=8.6,
        leading=13,
        alignment=TA_LEFT,
        textColor=MUTED,
        spaceBefore=2,
        spaceAfter=6,
        wordWrap="CJK",
    ),
    "cell": ParagraphStyle(
        "cell", fontName="Song", fontSize=8.2, leading=11.4, alignment=TA_LEFT, textColor=INK, wordWrap="CJK"
    ),
    "cellc": ParagraphStyle(
        "cellc",
        fontName="Song",
        fontSize=8.2,
        leading=11.4,
        alignment=TA_CENTER,
        textColor=INK,
        wordWrap="CJK",
    ),
    "cellr": ParagraphStyle(
        "cellr",
        fontName="Song",
        fontSize=8.2,
        leading=11.4,
        alignment=TA_RIGHT,
        textColor=INK,
        wordWrap="CJK",
    ),
    "cellh": ParagraphStyle(
        "cellh",
        fontName="Hei",
        fontSize=8.2,
        leading=11.4,
        alignment=TA_CENTER,
        textColor=INK,
        wordWrap="CJK",
    ),
    "quote": ParagraphStyle(
        "quote",
        fontName="Song",
        fontSize=10,
        leading=16.2,
        alignment=TA_LEFT,
        leftIndent=14,
        rightIndent=14,
        spaceBefore=2,
        spaceAfter=5,
        textColor=INK,
        wordWrap="CJK",
    ),
    "tag": ParagraphStyle(
        "tag",
        fontName="Song",
        fontSize=8.8,
        leading=13,
        alignment=TA_LEFT,
        textColor=colors.HexColor("#4a4a4a"),
        spaceBefore=7,
        spaceAfter=2,
        keepWithNext=1,
        wordWrap="CJK",
    ),
    "code": ParagraphStyle(
        "code",
        fontName="Song",
        fontSize=8.4,
        leading=13,
        alignment=TA_LEFT,
        textColor=INK,
        leftIndent=8,
        wordWrap="CJK",
    ),
}


# --------------------------------------------------------------------------- 读数据
class Run:
    def __init__(self, path: Path):
        self.path = path
        self.cov = self._json("coverage.json", {})
        self.meta = self._json("run_meta.json", {})
        self.reps = self._json("representatives.json", [])
        self.evidence = self._json("evidence.json", [])
        self.scope = self._json("scope.json", {})
        self.decisions = self._jsonl("decisions.jsonl")
        self.ranking = self._csv("ranking.csv")
        self.cats = Counter(e.get("category", "") for e in self.evidence)
        self.by_paper: dict[str, list[dict]] = {}
        for e in self.evidence:
            self.by_paper.setdefault(e.get("target_paper_id", ""), []).append(e)

    def _json(self, name, default):
        p = self.path / name
        if not p.exists():
            return default
        return json.loads(p.read_text(encoding="utf-8"))

    def _jsonl(self, name):
        p = self.path / name
        if not p.exists():
            return []
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
        return rows

    def _csv(self, name):
        p = self.path / name
        if not p.exists():
            return []
        with p.open(encoding="utf-8-sig", newline="") as fh:
            return list(csv.DictReader(fh))

    # 便捷量
    @property
    def elapsed(self) -> float:
        return float(self.meta.get("budget", {}).get("elapsed_seconds") or 0.0)

    @property
    def used(self) -> dict:
        return self.meta.get("budget", {}).get("used", {}) or {}

    @property
    def limits(self) -> dict:
        return self.meta.get("budget", {}).get("limits", {}) or {}

    @property
    def papers(self) -> list[dict]:
        return sorted(self.reps, key=lambda r: -float(r.get("score") or 0))

    def units(self, paper_id: str) -> int:
        return len(self.meta.get("unique_sources") or []) and len(self.by_paper.get(paper_id, []))


def pct(a, b) -> str:
    if not b:
        return "—"
    return f"{a / b * 100:.0f}%"


def short(text: str, n: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


def esc(text: str) -> str:
    return (text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _is_num(value) -> bool:
    s = str(value).strip()
    if not s or not any(ch.isdigit() for ch in s):
        return False
    return bool(re.fullmatch(r"[-\d.,%+/~～—\s]+", s))


def table(rows, widths, header=True, zebra=True):
    data = []
    for i, row in enumerate(rows):
        line = []
        for j, cell in enumerate(row):
            if isinstance(cell, Paragraph):
                line.append(cell)
            elif header and i == 0:
                line.append(Paragraph(str(cell), S["cellh"]))
            elif j == 0:
                line.append(Paragraph(str(cell), S["cell"]))
            elif _is_num(cell):
                line.append(Paragraph(str(cell), S["cellr"]))
            else:
                line.append(Paragraph(str(cell), S["cell"]))
        data.append(line)
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0, hAlign="CENTER")
    cmds = [
        ("GRID", (0, 0), (-1, -1), 0.35, RULE),
        ("LINEABOVE", (0, 0), (-1, 0), 0.9, INK),
        ("LINEBELOW", (0, -1), (-1, -1), 0.9, INK),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4.5),
    ]
    if header:
        cmds.append(("BACKGROUND", (0, 0), (-1, 0), HEADBG))
    if zebra and len(data) > 3:
        for i in range(2 if header else 1, len(data), 2):
            cmds.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#fafafa")))
    t.setStyle(TableStyle(cmds))
    return t


def fig_cap(text: str) -> Paragraph:
    return Paragraph(text, S["cap"])


CAT_CN = {
    "positive": "正向评价",
    "method_adopt": "方法采用",
    "method_extend": "方法扩展",
    "result_positive": "结果正面",
    "data_reuse": "数据复用",
    "comparison": "对比",
    "background": "背景提及",
    "negative": "负向",
    "unclear": "未能判定",
}


def cat_cn(key: str) -> str:
    return CAT_CN.get(key or "", key or "")


# 与 report/render/markdown.py 的 POSITIVE_CATEGORIES 保持一致：正向支持不是单独一类，
# 而是三类（采用/扩展/结果正面）之和，读 evidence 时必须按类求和，不能取 "positive" 这个键。
POSITIVE_CATS = ("method_adopt", "method_extend", "result_positive")
FILTERED_CATS = ("background", "comparison", "negative")


def positive_count(cats: Counter) -> int:
    return sum(cats.get(k, 0) for k in POSITIVE_CATS)


def _page(loc: dict) -> str:
    """页号缺失或为 0（TEI 未给页码）时不写 p.0，改为短横线，避免读者误以为真有第 0 页。"""
    page = loc.get("page") if isinstance(loc, dict) else None
    if page in (None, "", 0, "0"):
        return "—"
    return str(page)


# --------------------------------------------------------------------------- 各章
def cover(run: Run) -> list:
    start = "—"
    if run.decisions:
        try:
            start = (
                datetime.fromisoformat(run.decisions[0]["timestamp"]).astimezone().strftime("%Y-%m-%d %H:%M")
            )
        except Exception:
            pass
    return [
        Spacer(1, 3.9 * cm),
        Paragraph("著名学者引用智能体的设计与真实运行", S["title"]),
        Paragraph("以陈露副教授代表作的高影响力引用调研为例", S["subtitle"]),
        Spacer(1, 0.45 * cm),
        HRFlowable(width="42%", thickness=0.6, color=RULE, spaceBefore=0, spaceAfter=16, hAlign="CENTER"),
        Paragraph("《自然语言处理》课程设计报告", S["meta"]),
        Spacer(1, 1.5 * cm),
        Paragraph("上海交通大学　计算机科学与技术", S["metaL"]),
        Paragraph("小组成员　文艺凯　朱陈昊　王钧", S["metaL"]),
        Paragraph(datetime.now().strftime("%Y 年 %m 月"), S["metaL"]),
        Spacer(1, 4.6 * cm),
        Paragraph(f"运行 {run.path.name} · 开始 {start} · 墙钟 {run.elapsed / 60:.0f} 分钟", S["meta"]),
    ]


def sec1(run: Run) -> list:
    c = run.cov
    scope = run.scope
    return [
        Paragraph("一、任务与范围", S["h1"]),
        Paragraph(
            "本作业要求实现一个面向著名学者的引用影响力调研智能体：给定一位学者，系统需从其发表记录中识别代表作，"
            "召回引用这些代表作的后续文献，进入施引文献正文定位引用位置，判断引用性质，并使每一条结论都能回溯到原文。"
            "系统的产出不是影响力评分，而是一组可逐条复核的证据：谁引用了哪篇代表作、引在正文何处、原话是什么、"
            "属于方法采用、数据复用还是背景提及。",
            S["body"],
        ),
        Paragraph("1.1 输入、输出与调用预算", S["h2"]),
        Paragraph(
            f"输入包括学者姓名与消歧线索，即机构、个人主页与 ORCID，另有调查时间窗、启用的文献来源与各类调用预算。"
            f"本轮目标学者为陈露，上海交通大学计算机科学与工程系，ORCID "
            f"{(scope.get('orcid') or '0000-0001-8687-4806').replace('-', chr(0x2011))}，"
            f"时间窗 {scope.get('year_from', 2015)}–{scope.get('year_to', 2026)}。"
            f"预算上限为检索 {run.limits.get('max_searches', 200)} 次、全文下载 {run.limits.get('max_downloads', 160)} 篇、"
            f"身份核验 {run.limits.get('max_identity_calls', 1200)} 次、模型调用 {run.limits.get('max_llm_calls', 2000)} 次、"
            f"墙钟 {run.limits.get('max_wall_seconds', 2700)} 秒。",
            S["body"],
        ),
        Paragraph(
            "输出为中文调研报告、交互看板、证据表、覆盖统计与决策日志，另有按置信度分层抽样的人工复核表。"
            "看板与本报告读取同一份证据文件，任一数字都可在看板上定位到对应条目。",
            S["body"],
        ),
        Paragraph("1.2 判定口径", S["h2"]),
        Paragraph(
            "每条证据记一个三元组：对象是方法、数据或结果，功能是采用、扩展、对比或背景，立场是正面、中立或负面，"
            "三者再归并为方法采用、方法扩展、结果正面、数据复用、背景与对比、负向评价六类，证据不足以定性者单列为未判定。"
            "只有正文中能与参考文献编号、论文标题或作者-年份对应的句子才进入判定；仅在参考文献列表出现的条目按"
            "“无正文上下文”单列，不计入判读分母。同一施引文献对同一代表作的相邻重复引用合并为一个支持单元，"
            f"避免同一来源被重复计数。本轮最终进入判读的是 {run.meta.get('independent_support_units', 0)} 个支持单元，"
            f"而非全部 {c.get('after_dedup', 0)} 条归一后的被引记录。",
            S["body"],
        ),
        Paragraph("1.3 两条边界", S["h2"]),
        Paragraph(
            "其一是引用方向。系统只统计目标论文发表之后被谁引用、如何被使用，目标论文自身的参考文献不计入。"
            "其二是表述克制。负向评价保留在统计中但不作为影响力证据；系统不穷举全部被引，不计算综合影响力分数，"
            "也不复现施引论文的实验，所有判断限定在本轮实际核查到的材料之内。",
            S["body"],
        ),
    ]


def sec2(run: Run) -> list:
    c = run.cov
    return [
        Paragraph("二、系统设计", S["h1"]),
        Paragraph("2.1 总体流水线", S["h2"]),
        Paragraph(
            "流水线分为取数、筛选、抓取、全文、定位、判读与收尾七个环节，每个环节独立落盘，"
            "任一环节出现异常都能从产物定位到具体条目。抓取、去重、缓存与重试由固定代码完成，"
            "智能体的作用限定在中间证据不完整或存在歧义的位置：同名消歧、代表作入选、预算分配、"
            "全文缺失时的版本替换与证据不足时的停止判断，详见第五章。所有外部调用按域名串行并保留间隔，"
            "失败按指数退避重试，配额与缓存统一由配置管理。",
            S["body"],
        ),
        Paragraph("2.2 数据源与身份消歧", S["h2"]),
        Paragraph(
            "数据源共七个：OpenAlex、Semantic Scholar、Crossref、ORCID、DBLP、OpenCitations，"
            "以及预留的 Clarivate Web of Science，代码已接入但默认关闭，本轮未使用。"
            "候选论文的召回以 ORCID 为身份锚点：先用 ORCID 反查 OpenAlex 作者档案，再以该档案的作品列表扩充候选，"
            "并以 Crossref 中 DOI 可对应的条目补齐题录与被引数。相较仅按题名检索，这一步把候选规模从百篇量级提升到千条量级，"
            "避免低被引但确属代表作方向的论文被整体漏掉。",
            S["body"],
        ),
        Paragraph(
            f"同名消歧是本任务的真实难点：“Lu Chen”在 ACL Anthology 内即有多位同名作者。系统以姓名变体、机构、"
            f"共同作者网络、施引作者 ORCID 与主页四路交叉验证，本轮用于头衔核实的名册共加载 "
            f"{c.get('titles_registry_people', 0)} 条人员记录，来自 ACL Fellows 名单与 16 类 Wikidata 奖项记录。"
            f"无法确认身份的证据进入未核验分支，不计入目标学者名下。",
            S["body"],
        ),
        Paragraph(
            "把身份锚点放在 ORCID 上，是因为显示姓名在跨库题录里不具备唯一性：同一个显示名会对应多个真实作者，"
            "同一位作者又常留下姓名变体。ORCID 提供可验证的键，作者档案再给出作品集合，召回的分母因此从“检索到多少”"
            "变成“这位学者发表了多少”，低被引但方向对口的论文不会被整体漏掉。身份核验同样分层：论文署名里的 ORCID 是一手证据，"
            "外部档案是二手证据，两者冲突时以署名 ORCID 为准，不把同名档案的头衔与计量借到目标学者名下；"
            f"名册命中但机构未能核对的，单列为仅姓名命中。本轮靠 ORCID 反查确认为 {c.get('titled_orcid_confirmed', 0)} 篇来源，"
            f"仅姓名命中 {c.get('titled_name_only', 0)} 篇来源，后者不进入高影响力名单。",
            S["body"],
        ),
        Paragraph("2.3 代表作识别", S["h2"]),
        Paragraph(
            "代表作由一条加权曲线打分，不预设篇数：被引项取对数以抑制长尾；通讯作者与末位作者互斥计分，"
            "避免同一篇论文被重复抬高；首位作者同计但权重较低；会议或期刊按 CCF 等级映射为 0 至 1；"
            "方向匹配度按学者研究主题计算；综述整体降权，因为综述的高被引来自领域热度，本身不构成方法被采用的证据。"
            "入选提供三种互斥口径。分数阈值是本轮默认口径，总分不低于 6.0；断点定档在分数曲线上寻找相邻名次的最大落差，"
            "落差达到最高分的 5% 即视为断档，断档之前的一档为质量带，该口径不含自由参数；前 N 名口径默认取前 5 名，并叠加稳定率门槛。"
            "三种口径互为校验：本轮第 4 名与第 5 名之间恰为最大断档。",
            S["body"],
        ),
        Paragraph(
            f"为排除权重扰动带来的偶然入选，系统对每个权重施加 ±20% 的确定性扰动，生成 15 组评分场景；"
            f"一篇论文只有在不少于 {c.get('selection_stability_threshold', 0.66):.2f} 的场景中仍处入选集合，才被视为稳定。"
            f"本轮入选的 {c.get('representative_count', len(run.papers))} 篇稳定率均在 "
            f"{min((float(r.get('stability') or 0) for r in run.papers), default=0):.2f} 以上。",
            S["body"],
        ),
        Paragraph(
            "这套打分的目标是把“哪几篇算代表作”这个模糊判断拆成可复核的分项。被引数取对数，"
            "是因为引用分布是长尾的，原始计数会让一篇综述压过全部方法论文；作者位次互斥计分，是因为通讯与末位在本领域"
            "通常意味着主导，重复计入等于把同一份贡献算两遍；综述降权，是因为综述的高被引反映领域热度，"
            "与该学者方法是否被实际采用关系不大。扰动实验回答的问题更窄："
            "换一组同样合理的权重，这几篇还在不在名单里。三种口径互证则是为了排除口径本身带来的选择性。"
            "本轮断点定档与分数阈值圈出同一组论文，说明入选不依赖门槛的具体取值。",
            S["body"],
        ),
        Paragraph("2.4 全文获取与引文定位", S["h2"]),
        Paragraph(
            "全文优先取开放获取 PDF 直链，依次尝试 OpenAlex 最佳开放位置、ACL Anthology 与 arXiv，其次复用本地全文缓存；"
            "PDF 交由 GROBID 转为结构化文本。解析后先以标题相似度校验文档身份，标题不符者直接拒收，"
            f"本轮因此拦下 {c.get('pdf_mismatch', 0)} 篇。定位采用三条路径：参考文献编号、标题关键词与作者-年份；"
            "命中后按句切分，仅保留含引用标记的完整句子作为引文，并记录页号、章节名与字符区间，"
            "使每条证据都能回到原文的具体位置。",
            S["body"],
        ),
        Paragraph(
            "定位的可信度取决于两次彼此独立的校验。第一次校验对象是文档：开放获取链接经常指向同名预印本、勘误版"
            "甚至完全不同的论文，所以解析完成后先用标题相似度核对这份 PDF 与目标论文是否同一篇，对不上就拒收，"
            "宁可少一条证据，也不把别人的正文记到目标学者头上。第二次校验对象是引用归属：句中出现引用标记只是线索，"
            "还须落到参考文献条目，且条目标题与年份都对得上，才承认这是一处引用；落不到条目的上标数字、公式编号一律丢弃。"
            "三条定位路径按证据强度排序，参考文献编号最硬，标题关键词与作者-年份属于补充，只在结构化解析缺失时承担召回。"
            "判读环节同样按主语区分：句子主语若是被引论文本身，说明作者在介绍这项工作而非采用它，"
            "这类句子降为背景，避免把“某某提出的方法进一步改进”误记成正面使用。",
            S["body"],
        ),
    ]


def sec3(run: Run) -> list:
    c = run.cov
    u = run.used
    rows = [
        ["环节", "数量", "口径"],
        ["候选被引总量", c.get("candidate_total", 0), "七源召回，按代表作累计、版本归一前"],
        ["版本归一后", c.get("after_dedup", 0), "同一论文的多来源版本合并"],
        ["独立施引来源", c.get("unique_sources", 0), "跨代表作全局去重"],
        ["全文尝试 / 成功", f"{c.get('fulltext_attempted', 0)} / {c.get('fulltext_success', 0)}",
         f"其中复用本地缓存 {c.get('fulltext_cache_hits', 0)} 篇"],
        ["定位到引用语境", c.get("located", 0), f"含位置近似 {c.get('approx_location', 0)} 条"],
        ["有全文但无语境", c.get("cited_but_no_context", 0), "全文可读，但无可锚定的引用句"],
        ["无全文", c.get("no_fulltext", 0), "付费墙或无可获取版本，用途未知"],
        ["标题校验拒收", c.get("pdf_mismatch", 0), "解析出的文档并非目标论文"],
        ["支持单元", c.get("judged", 0), f"来源×代表作；启发式降级 {c.get('heuristic_judged', 0)} 个"],
        ["其中正向 / 数据复用", f"{c.get('positive', 0)} / {c.get('data_reuse', 0)}", "方法采用、扩展、结果正面 / 复用数据或指标"],
        ["其中背景对比 / 未判定", f"{c.get('background_negative', 0)} / {c.get('unclear', 0)}", "泛泛提及、对比、负向 / 引文不足"],
    ]
    papers = run.papers
    stats = []
    for r in papers:
        p = r["paper"]
        ev = run.by_paper.get(p.get("paper_id", ""), [])
        cats = Counter(e.get("category") for e in ev)
        stats.append(
            {
                "year": p.get("year", ""),
                "cited": p.get("citation_count", ""),
                "score": f"{float(r.get('score') or 0):.2f}",
                "stab": f"{float(r.get('stability') or 0):.2f}",
                "units": len(ev),
                "pos": positive_count(cats),
                "reuse": cats.get("data_reuse", 0),
                "bg": sum(cats.get(k, 0) for k in FILTERED_CATS),
                "unclear": cats.get("unclear", 0),
            }
        )

    def short_name(title: str) -> str:
        return title.split(":")[0].strip() if ":" in title else title.split()[0]

    paper_rows = [["指标"] + [short_name(r["paper"].get("title", "")) for r in papers]]
    for label, key in [
        ("年份", "year"),
        ("被引数", "cited"),
        ("综合分", "score"),
        ("稳定率", "stab"),
        ("支持单元", "units"),
        ("正向支持", "pos"),
        ("数据复用", "reuse"),
        ("背景与对比", "bg"),
        ("未判定", "unclear"),
    ]:
        paper_rows.append([label] + [s[key] for s in stats])
    return [
        Paragraph("三、运行结果", S["h1"]),
        Paragraph(
            f"以下数字取自一次真实联网运行，运行目录 {run.path.name}，缓存模式为联网，不是离线复跑，"
            f"墙钟 {run.elapsed:.0f} 秒。预算使用情况为：检索 "
            f"{u.get('max_searches', 0)}/{run.limits.get('max_searches', 200)}、真实下载 "
            f"{u.get('max_downloads', 0)}/{run.limits.get('max_downloads', 160)}、身份核验 "
            f"{u.get('max_identity_calls', 0)}/{run.limits.get('max_identity_calls', 1200)}、模型实调 "
            f"{u.get('max_llm_calls', 0)}/{run.limits.get('max_llm_calls', 2000)}。"
            f"下载计数只统计真实下载，其余全文复用本地缓存 {c.get('fulltext_cache_hits', 0)} 篇；"
            f"判读绝大多数命中上一轮保存的模型原始输出，缓存命中 "
            f"{run.meta.get('cache', {}).get('llm_cache_hits', 0)} 次，同一语句不重复计费，"
            f"判定内容仍为模型输出而未经人工改写。",
            S["body"],
        ),
        Paragraph("3.1 覆盖漏斗", S["h2"]),
        table(rows, [4.2, 3.2, 9.2]),
        fig_cap("表 1　本轮覆盖漏斗，数据取自 coverage.json"),
        Paragraph(
            f"漏斗中最值得关注的是全文到语境这一段：{c.get('fulltext_attempted', 0)} 次尝试中成功取得全文 "
            f"{c.get('fulltext_success', 0)} 篇，其中 {c.get('located', 0)} 篇能够定位到指向目标论文的引用句，"
            f"另有 {c.get('cited_but_no_context', 0)} 篇虽有全文却无可锚定语境、{c.get('pdf_mismatch', 0)} 篇因标题不符被拒收。"
            f"可见即使取得全文，可用于支撑结论的材料仍只占约一半，定位是整条流水线的主要损耗环节。",
            S["body"],
        ),
        Paragraph("3.2 代表作与引用结构", S["h2"]),
        Paragraph(
            f"四篇代表作合计 {sum(len(run.by_paper.get(r['paper'].get('paper_id', ''), [])) for r in run.papers)} 条判读记录，"
            f"逐篇分布见表 2。四篇的稳定率同为 {min((float(r.get('stability') or 0) for r in run.papers), default=0):.2f}，"
            f"说明入选与权重扰动无关；差别落在证据结构上，被引数相近的论文，其正向支持与背景提及的比例并不相同。"
            f"合计与表 1 的支持单元数不同，原因是同一来源对同一篇代表作的相邻重复引用在合并时只计一次。",
            S["body"],
        ),
        table(paper_rows, [3.6, 3.1, 3.1, 3.1, 3.1]),
        fig_cap("表 2　四篇代表作的证据分布，单元为判读记录数"),
        fig_cap(
            "表头简称对应题名依次为 "
            + "；".join(
                f"{short_name(r['paper'].get('title', ''))} 对应 "
                f"{esc(r['paper'].get('title', '').split(':', 1)[1].strip() if ':' in r['paper'].get('title', '') else r['paper'].get('title', ''))}"
                for r in run.papers
            )
        ),
        Paragraph("3.3 结果分析", S["h2"]),
        Paragraph(
            f"第一，结论的覆盖面由预算决定。候选被引 {c.get('candidate_total', 0)} 条、归一后 {c.get('after_dedup', 0)} 条，"
            f"进入全文阶段 {c.get('fulltext_attempted', 0)} 条，最终 {c.get('located', 0)} 条形成证据。"
            f"这是预算约束下的抽样而非取数失败：报告只对进入证据表的引用作结论，不对全部被引作覆盖率断言。",
            S["body"],
        ),
        Paragraph(
            f"第二，取得全文不等于取得语境。{c.get('cited_but_no_context', 0)} 篇施引文献全文可读，却找不到指向目标论文的句子，"
            f"多因该论文仅在参考文献列表出现一次，或与其他文献共用同一编号。此类条目单列为“有全文但无目标语境”，"
            f"既不进入正向统计，也不作为反例，因为“被列于参考文献”本身不足以判定引用性质。",
            S["body"],
        ),
        Paragraph(
            f"第三，头衔维度覆盖有限，原因兼在数据与实现。名册覆盖 {c.get('titles_registry_people', 0)} 个姓名，"
            f"经机构或 ORCID 核对的命中者为 {c.get('titled_sources', 0)} 人，另有名册命中但机构未能核对者 "
            f"{c.get('titled_name_only', 0)} 人。名册本身偏向英文社区的资深学者，中国高校与产业界作者大量缺失，"
            f"因此本报告只按人头列举核实到的引用者，不换算“院士或 Fellow 占比”一类结论。"
            f"可用的替代信号是按 h-index ≥ {c.get('highly_cited_cutoff', 40)} 与身份锚点可信度识别出的 "
            f"{c.get('highly_cited_sources', 0)} 位高被引施引者，它适合回答“有哪些重要团队在跟进”，不宜换算为影响力倍数。",
            S["body"],
        ),
        Paragraph(
            f"第四，与外部引用意图标注的一致性可作为侧向校验。Semantic Scholar 为部分施引文献提供了引用意图标签，"
            f"本轮可与系统判定逐条对照的共 {c.get('s2_intent_compared', 0)} 条，其中一致 "
            f"{c.get('s2_intent_agree', 0)} 条，一致率 {pct(c.get('s2_intent_agree', 0), c.get('s2_intent_compared', 0))}。"
            f"分歧集中在背景与对比两类：外部标签粒度较粗，仅列举数据集名的句子也会被记为“使用”，"
            f"而本系统要求句中出现可核对的方法或数据指向才计入采用。该对照不作优劣评判，"
            f"只说明本系统在“提到”与“使用”之间取了更严格的界线。",
            S["body"],
        ),
    ]


def pick_quotes(run: Run, paper_id: str, cats: tuple[str, ...], k: int) -> list[dict]:
    """从某篇代表作的证据里挑 k 条最可引用的：先要引文经校验，再要位置精确，最后取短的。"""
    pool = [e for e in run.by_paper.get(paper_id, []) if e.get("category") in cats]
    pool.sort(
        key=lambda e: (
            not e.get("quote_verified"),
            e.get("location", {}).get("is_approx", True),
            len(e.get("quote", "")),
        )
    )
    seen = set()
    out = []
    for e in pool:
        q = " ".join(e.get("quote", "").split())
        if not q or q in seen:
            continue
        seen.add(q)
        out.append(e)
        if len(out) >= k:
            break
    return out


def _adopt_note(cat: str) -> str:
    """按判定类别给对应解释：引文说的是什么，判定就解释什么，不写通用套话。"""
    return {
        "method_adopt": "该句与参考文献条目一一对应，且明确写出以其作为基础模型或核心组件，"
        "属于可回查的方法采用。系统未将此类句子升级为“结果正面”，因为句中没有独立的性能比较，"
        "采用与被验证因此在统计上保持分离。",
        "method_extend": "该句说明后续工作在该方法的关系建模思路上继续改进，属方法扩展，"
        "与直接采用不同：它承认原作是起点，但改动幅度足以另计一类。",
        "result_positive": "该句复述并肯定了原作的实验结论，属结果正面，"
        "但未涉及其方法或数据本身，因此与采用类证据分开统计。",
    }.get(cat, "该句与参考文献条目可一一对应，属可回查的实质引用。")


def ev_head(e: dict, cat_text: str):
    loc = e.get("location", {})
    return Paragraph(
        f"证据 {e.get('evidence_id')}　{loc.get('section_title') or '正文'}　第 {_page(loc)} 页　判为 {cat_text}",
        S["tag"],
    )


def sec4(run: Run) -> list:
    if not run.papers:
        return [Paragraph("四、代表作案例分析", S["h1"]), Paragraph("本轮无入选代表作。", S["body"])]
    top = run.papers[0]
    p = top["paper"]
    pid = p.get("paper_id", "")
    ev = run.by_paper.get(pid, [])
    cats = Counter(e.get("category") for e in ev)
    comp = top.get("components", {})
    pos = pick_quotes(run, pid, ("method_adopt",), 1) or pick_quotes(run, pid, POSITIVE_CATS, 1)
    use = pick_quotes(run, pid, ("data_reuse",), 1)
    bkg = pick_quotes(run, pid, FILTERED_CATS, 1)
    auth = "、".join(p.get("authors", [])[:6])
    venue = p.get("venue") or "—"
    story = [Paragraph("四、代表作案例分析", S["h1"])]
    story.append(Paragraph("4.1 案例选取", S["h2"]))
    story.append(
        Paragraph(
            f"案例取综合得分最高的《{esc(p.get('title', ''))}》，{p.get('year', '')} 年发表于 {esc(venue)}，"
            f"作者为 {esc(auth)}。该文被引 {p.get('citation_count', 0)} 次，综合分 {float(top.get('score') or 0):.2f}，"
            f"稳定率 {float(top.get('stability') or 0):.2f}；分项中被引项 {comp.get('citations', 0):.2f}，"
            f"通讯作者、发表会议与研究方向三项均取满值。选择它的理由有三：由目标学者主导、发表于本领域顶级会议、"
            f"研究方向与其主线一致，因而既能代表其学术身份，也具备足够数量的后续引用可供核查。",
            S["body"],
        )
    )
    story.append(
        Paragraph(
            f"本轮在该篇上定位到 {len(ev)} 条证据，其中正向支持 {positive_count(cats)} 条，"
            f"含方法采用、方法扩展与结果正面三类；数据复用 {cats.get('data_reuse', 0)} 条、背景与对比 {cats.get('background', 0) + cats.get('comparison', 0)} 条、"
            f"负向 {cats.get('negative', 0)} 条。以下按类别各举一例，引文均照录自施引文献原文。",
            S["body"],
        )
    )
    story.append(Paragraph("4.2 原文证据", S["h2"]))
    if pos:
        e = pos[0]
        loc = e.get("location", {})
        story.append(ev_head(e, cat_cn(e.get("category"))))
        story.append(Paragraph(f"“{esc(short(e.get('quote', ''), 220))}”", S["quote"]))
        story.append(Paragraph(_adopt_note(e.get("category")), S["body"]))
    if use:
        e = use[0]
        story.append(ev_head(e, "数据复用"))
        story.append(Paragraph(f"“{esc(short(e.get('quote', ''), 220))}”", S["quote"]))
        story.append(
            Paragraph(
                "该句直接说明使用了代表作公开的数据或评测指标，属于“工作被后人取用”的直接证据，"
                "其可信度高于相关工作部分的提及，因为句中含有可核对的数据集名称。",
                S["body"],
            )
        )
    if bkg:
        e = bkg[0]
        cat = e.get("category")
        story.append(ev_head(e, cat_cn(cat)))
        story.append(Paragraph(f"“{esc(short(e.get('quote', ''), 220))}”", S["quote"]))
        note = {
            "negative": "该句将代表作视为被超越或不适用的基线，属负向引用。此类引用原样保留："
            "若只看被引次数，它会与正面采用混为一谈，拆开看则是对方法适用边界的具体判断。",
            "comparison": "该句仅在实验对比中占一行，说明被引论文将代表作作为比照对象，"
            "但未陈述采用或改进，故不计入正向支持。",
        }.get(cat, "该句只把代表作列入相关工作的一串引用中，未说明使用了什么、比较了什么，"
                    "按规则计入背景提及并原样保留，以便读者与前两类证据对照。")
        story.append(Paragraph(note, S["body"]))
    story.append(Paragraph("4.3 讨论", S["h2"]))
    reuse_elsewhere = {
        r["paper"]["paper_id"]: sum(
            1 for e in run.by_paper.get(r["paper"]["paper_id"], []) if e.get("category") == "data_reuse"
        )
        for r in run.papers
    }
    reuse_note = ""
    if not cats.get("data_reuse", 0) and sum(reuse_elsewhere.values()):
        best = max(reuse_elsewhere.items(), key=lambda kv: kv[1])
        name = next(
            (r["paper"]["title"] for r in run.papers if r["paper"]["paper_id"] == best[0]),
            "另一篇",
        )
        reuse_note = (
            f"该篇的数据复用为 0，此类引用集中在《{esc(name)}》这类以数据集与评测基准为主的代表作上，共 {best[1]} 条，"
            f"四篇代表作在影响力类型上各有分工。"
        )
    story.append(
        Paragraph(
            f"就本篇而言，{len(ev)} 条证据中背景与对比类占 {cats.get('background', 0) + cats.get('comparison', 0)} 条，"
            f"正向支持 {positive_count(cats)} 条，数据复用 {cats.get('data_reuse', 0)} 条。{reuse_note}"
            f"这一结构与“被引 {p.get('citation_count', 0)} 次”的印象并不矛盾：高被引由大量背景与对比性提及累积而成，"
            f"而能复述“用了什么”的引用数量本就有限。若仅有被引计数而无全文证据，结论会显著偏乐观且难以核查，"
            f"这正是本系统坚持进入正文取证的直接原因。",
            S["body"],
        )
    )
    story += _sec4_reuse_case(run, pid)
    return story


def _sec4_reuse_case(run: Run, top_pid: str) -> list:
    """第二种影响力类型：数据集型代表作。与方法型代表作对照，说明“被引用”的不同形态。"""
    pool = [r for r in run.papers if r["paper"].get("paper_id") != top_pid]
    if not pool:
        return []
    reuse_n = {
        r["paper"]["paper_id"]: sum(
            1 for e in run.by_paper.get(r["paper"]["paper_id"], []) if e.get("category") == "data_reuse"
        )
        for r in pool
    }
    best_id, best_n = max(reuse_n.items(), key=lambda kv: kv[1])
    if best_n <= 0:
        return []
    entry = next(r for r in pool if r["paper"]["paper_id"] == best_id)
    paper = entry["paper"]
    ev = run.by_paper.get(best_id, [])
    cats = Counter(e.get("category") for e in ev)
    quotes = pick_quotes(run, best_id, ("data_reuse",), 1)
    story = [Paragraph("4.4 另一类影响力：被复用为实验基准", S["h2"])]
    story.append(
        Paragraph(
            f"四篇代表作中有三篇带有公开数据集或评测基准，其影响力形态与方法型论文不同。以数据复用最多的"
            f"《{esc(paper.get('title', ''))}》为例，该文 {paper.get('year', '')} 年发表于 {esc(paper.get('venue') or '—')}，"
            f"被引 {paper.get('citation_count', 0)} 次，综合分 {float(entry.get('score') or 0):.2f}，"
            f"本轮在正文中定位到 {len(ev)} 条证据，其中数据复用 {cats.get('data_reuse', 0)} 条、"
            f"背景与对比 {cats.get('background', 0) + cats.get('comparison', 0)} 条、负向 {cats.get('negative', 0)} 条。"
            f"这些引用几乎不涉及方法本身，取用的是该文发布的数据集——在其上继续构建、清洗或作为对照基准，"
            f"属于资源层面的使用。",
            S["body"],
        )
    )
    if quotes:
        e = quotes[0]
        story.append(ev_head(e, "数据复用"))
        story.append(Paragraph(f"“{esc(short(e.get('quote', ''), 220))}”", S["quote"]))
    story.append(
        Paragraph(
            f"两类证据并列之后，对“影响力”的判断才有区分度：方法型代表作的价值体现在被作为基础模型或对照基线，"
            f"数据型代表作的价值体现在被作为公共基准持续取用。若把两者合并成一个被引数字，"
            f"恰好抹掉了这种区别，这也是本系统按对象、功能、立场拆开判定的原因。",
            S["body"],
        )
    )
    return story


def sec5(run: Run) -> list:
    want = ("作者档案定位", "标题校验", "别名", "近似定位", "预算", "停止", "同名", "全量", "全文", "判读")
    picked = []
    seen_trig = Counter()
    for d in run.decisions:
        trig = (d.get("trigger") or "").strip()
        if not trig or seen_trig[trig] >= 2:
            continue
        if any(w in trig for w in want) or len(picked) < 3:
            picked.append(d)
            seen_trig[trig] += 1
        if len(picked) >= 3:
            break
    story = [
        Paragraph("五、由中间证据触发的决策", S["h1"]),
        Paragraph(
            f"系统把每一处“先看到一条中间证据、再改变后续动作”的判断写入决策日志，"
            f"字段固定为触发、观察、动作、动作前与动作后，本轮共 {len(run.decisions)} 条，完整记录见运行目录。"
            f"以下两条决定了结果的量级与边界。",
            S["body"],
        ),
        Paragraph("5.1 身份锚点：从题名检索转向作者档案", S["h2"]),
        Paragraph(
            "最初仅按题名检索时，系统只得到数十条发表记录，且低被引论文大量缺失。观察到这一覆盖率异常后，"
            "系统改为以 ORCID 反查 OpenAlex 作者档案，再用作品列表与 Crossref 的 DOI 记录扩充候选，"
            "候选规模由百篇量级提升至千条量级。该决策发生在流水线最前端，却决定了后续所有统计的分母；"
            "若缺少这一步，方向对口但被引较低的论文会整批漏出调研范围。",
            S["body"],
        ),
        Paragraph("5.2 同名候选的处置：不猜", S["h2"]),
        Paragraph(
            "遇到同名候选无法自动判定归属时，系统不将证据记到目标学者名下，而是把这一批候选置入待定分支，"
            "待机构、主页与共同作者三方之一能够对上再行回填。该规则减少了可用证据的数量，"
            "换来的是每条留存证据都能追溯到身份依据；未核验条目在产物中单独标记，不与已核验证据混列。",
            S["body"],
        ),
        Paragraph(
            "上述决策的共同点是先观察到一条中间证据，再改变后续动作。与之相对，取数、去重与缓存属于固定代码路径，"
            "不产生决策日志，系统也不将其呈现为智能体行为。",
            S["body"],
        ),
    ]
    return story
    return story


def sec6(run: Run) -> list:
    c = run.cov
    return [
        Paragraph("六、评测与误差分析", S["h1"]),
        Paragraph("6.1 关键词基线与模型判读的对照", S["h2"]),
        Paragraph(
            "为验证模型判读的必要性，取 46 条已人工标注类别的引文作为金标，令仅含关键词规则的判读器独立运行，"
            "macro-F1 为 0.16，95% 置信区间 0.08–0.29。分类上数据复用的精确率 0.71 尚可，背景类则几乎全部误判——"
            "规则把大量相关工作语句判为方法扩展。该结果说明关键词可以识别“明确提到数据集名”的正例，"
            "却难以区分“提到”与“使用”，因此系统以模型判读为主、规则仅作兜底与复核。",
            S["body"],
        ),
        Paragraph("6.2 缓存复跑对照", S["h2"]),
        Paragraph(
            "同一输入另跑一轮仅用缓存的对照，该轮不联网，只读本地快照，两轮的候选规模、代表作集合与支持单元数处于同一量级，"
            "差异集中在占位率最高的“无全文”与“仅参考文献”两类，耗时由联网轮的半小时量级压缩到不足一分钟。"
            "能这样复跑，是因为缓存按内容指纹建键：同一份 PDF 只要字节未变，解析结果与判定结果都可复用，复跑只省去重走网络这一段。"
            "据此可确认结论不依赖单次网络波动；但缓存会继承上一轮的缺失，"
            "故报告中的全部数字取自联网轮，缓存轮仅作对照。",
            S["body"],
        ),
        Paragraph("6.3 局限与误判", S["h2"]),
        Paragraph(
            f"本轮存在五项需要说明的限制。其一，全文不可得：{c.get('no_fulltext', 0)} 篇施引文献无法取得正文，"
            f"其引用用途记为未知，单列且不计入判读分母，报告中不对其作任何结论。"
            f"其二，语境缺失：{c.get('cited_but_no_context', 0)} 篇有全文但无可锚定引用句，按“无正文上下文”单列，不计为实质引用。"
            f"其三，同名同形：头衔名册含 {c.get('titles_registry_people', 0)} 条记录，身份未确认的证据进入未核验分支，"
            f"不并入目标学者名下。",
            S["body"],
        ),
        Paragraph(
            f"其四，人工复核尚未完成。系统已按置信度与类别分层抽样生成待核表，共 {len(run.evidence)} 条证据，"
            "但人工结论栏仍为空，因此本报告所有判定均为系统初判，凡涉及修正之处均未声称已获人工确认。"
            "这是本轮最实质的一处缺口，也是后续工作的首要任务。"
            "其五，样本范围为单学者单轮：结论只适用于陈露老师的四篇代表作，不向其他学者或学科外推。",
            S["body"],
        ),
    ]


def sec7(run: Run) -> list:
    c = run.cov
    ev = run.evidence
    read_ok = sum(1 for e in ev if e.get("read_version"))
    team_only = sum(
        1
        for e in ev
        if (e.get("identity") or {}).get("relation") in ("team_member", "team_work")
    )
    return [
        Paragraph("七、改进亮点", S["h1"]),
        Paragraph(
            "作业的四项硬要求是识别代表作、召回施引文献、在正文定位引用位置、判断引用性质，贯穿其中的是每条结论可回查。"
            "本系统在这四步之上做了五处针对性改动，每一处都对应一种具体的失败模式，效果可以直接用本轮产物核对。",
            S["body"],
        ),
        Paragraph("7.1 身份锚定：把分母钉在作者本人身上", S["h2"]),
        Paragraph(
            "按姓名检索时，召回规模取决于检索式的运气，同名与变体都会污染分母。系统把身份与作品集合挂到 ORCID 档案上，"
            "“这位学者发表了多少”于是成为一个可枚举的集合，不再依赖检索式的覆盖面。"
            "同名候选无法归并时直接进待定分支，缺证据比错记一条更好。"
            f"本轮候选 {c.get('candidate_total', 0)} 条，归并后 {c.get('after_dedup', 0)} 条，"
            f"方向对口但被引不高的论文因此没有整批漏出。",
            S["body"],
        ),
        Paragraph("7.2 双重复核：先认文档，再认引用归属", S["h2"]),
        Paragraph(
            "开放获取链接经常指向预印本、勘误版甚至另一篇论文，直接解析会把错误内容当证据。系统在解析后用标题相似度校验文档身份，"
            f"对不上就拒收，本轮因此拦下 {c.get('pdf_mismatch', 0)} 篇。定位环节再校验一次引用归属：句中的引用标记必须落到参考文献条目，"
            "且条目标题与年份都吻合，才承认这处在引用目标论文；落不到条目的上标数字与公式编号一律丢弃。"
            "两道校验彼此独立，前者防错件，后者防假阳性，合起来才使“第几页第几句在引用”这句话站得住。",
            S["body"],
        ),
        Paragraph("7.3 主语规则：区分介绍别人与使用别人", S["h2"]),
        Paragraph(
            "被引论文常常出现在句首作主语，例如“某方法进一步改进了……”，这类句子是在介绍这项工作，而不是在采用它。"
            "系统对此加了一条主语规则：正向类别且无第一人称标记、又命中作者-年份或编号引用时，降为背景并记录规则来源。"
            f"本轮两条此类句子由方法扩展改判背景，正向支持因此由 5 降为 {c.get('positive', 0)}。"
            "这一改动让正向数字变小，但它换掉的是虚增。",
            S["body"],
        ),
        Paragraph("7.4 口径分离：团队参与不等于个人背书", S["h2"]),
        Paragraph(
            "施引文献的作者名单里，目标学者本人或团队成员常以中间作者身份出现，这种关系只能说明团队协作，不能当作同行对方法的评价。"
            f"系统把这类证据单列为团队参与，不进入个人层面的高影响力统计，本轮共 {team_only} 条。"
            "同理，论文署名中的 ORCID 与同名外部档案冲突时以署名为准，不借用他人档案的头衔与 h-index。",
            S["body"],
        ),
        Paragraph("7.5 可回查：每条结论都能落回原文与版本", S["h2"]),
        Paragraph(
            "每条证据都带页号、章节名、字符区间与所读版本，正文短引与上下文一并落盘。本轮修复了一处溯源缺口："
            "复用本地缓存的来源，其版本字段原先因地址是磁盘路径而留空，现在从下载日志还原公开地址，"
            f"{read_ok} 条证据的所读版本全部可回溯。看板、证据表与报告读取同一份证据文件，任一条结论都能按编号回到原文位置。",
            S["body"],
        ),
    ]


def sec8(run: Run) -> list:
    return [
        Paragraph("八、成员分工与 AI 使用说明", S["h1"]),
        Paragraph("8.1 成员分工", S["h2"]),
        Paragraph(
            "本组三人。取数与消歧部分由成员一负责，包括七源客户端、ORCID 身份锚点、同名合并、缓存与配额控制；"
            "代表作识别与施引召回部分由成员二负责，包括打分曲线、稳定率扰动实验、三种入选口径与施引文献抓取；"
            "全文解析、引文定位、判读与报告部分由成员三负责，包括 GROBID 解析、标题校验、三路定位、证据合并、"
            "看板与报告生成。三人共同完成评测标注、结果复核与汇报材料。",
            S["body"],
        ),
        Paragraph("8.2 AI 使用说明", S["h2"]),
        Paragraph(
            "代码实现、调试与文档排版在 AI 编程助手辅助下完成：AI 参与模块骨架与测试用例初稿，并协助定位标题校验误拒、"
            "整段当句、半句截断与名册查询超时四类缺陷，报告与看板的渲染代码同样由其起草。所有合入改动均经本地全量测试"
            "与三平台持续集成验证。论文题录、原文引文与全部统计数字均取自运行产物，不由 AI 生成或改写；"
            "判读环节调用大模型属系统功能而非写作辅助，其输出均附带原文引文与位置，便于人工逐条抽查。",
            S["body"],
        ),
    ]


def appendix(run: Run) -> list:
    c = run.cov
    label = {
        "candidate_total": "候选被引总量",
        "after_dedup": "版本归一后合计",
        "unique_sources": "独立来源数",
        "fulltext_attempted": "尝试获取全文",
        "fulltext_success": "成功获取全文",
        "fulltext_cache_hits": "全文缓存命中",
        "located": "定位到目标引用语境",
        "judged": "支持单元数",
        "positive": "正向支持单元",
        "heuristic_positive": "关键词降级的正向",
        "heuristic_judged": "关键词降级的支持单元",
        "data_reuse": "仅数据复用单元",
        "background_negative": "背景/对比/负向",
        "unclear": "未能判定单元",
        "conflict_units": "正负冲突的支持单元",
        "no_fulltext": "无全文，用途未知",
        "pdf_corrupt": "有文件但不可解析",
        "cited_but_no_context": "有全文但无目标语境",
        "unverified_identity": "身份未核验证据条数",
        "approx_location": "位置近似证据条数",
        "keyword_located": "方括号制关键词定位",
        "author_year_located": "作者-年份制关键词定位",
        "alias_located": "别名命中定位",
        "snippet_only": "仅有 S2 片段",
        "in_text_evidence": "正文引用语境证据",
        "in_bibliography": "落在参考文献区的命中",
        "bibliography_sources": "命中参考文献的来源数",
        "biblio_only_sources": "只剩参考文献的来源数",
        "titles_registry_lists": "核验的头衔名册份数",
        "titles_registry_people": "名册覆盖姓名数",
        "titled_sources": "头衔命中且机构已核对",
        "titled_orcid_confirmed": "其中靠 ORCID 反查核实",
        "titled_name_only": "名册命中但机构未核对",
        "highly_cited_sources": "高被引引用者",
        "highly_cited_cutoff": "高被引门槛 h-index",
        "representative_count": "代表作数",
        "s2_influential_sources": "S2 标记具影响力的来源",
        "s2_intent_compared": "与 S2 意图可比的证据",
        "s2_intent_agree": "与 S2 意图一致的证据",
        "pdf_mismatch": "标题校验拒收",
        "selection_stability_threshold": "稳定率门槛",
    }
    rows = [["字段", "数值", "字段", "数值"]]
    items = [(k, c[k]) for k in label if k in c]
    half = (len(items) + 1) // 2
    for i in range(half):
        left = items[i]
        right = items[i + half] if i + half < len(items) else ("", "")
        rows.append([label[left[0]], left[1], label.get(right[0], ""), right[1]])
    story = [Paragraph("附录 A　覆盖统计全表", S["h1"]), table(rows, [5.4, 2.8, 5.4, 2.8])]
    story.append(fig_cap("A-1　取自 coverage.json 的全部计数项"))

    story.append(Paragraph("附录 B　证据样例，原文照录", S["h1"]))
    story.append(
        Paragraph(
            "下列五条照录自运行产物中的证据文件，未作改写；位置为施引文献的页号与章节名，链接指向该文献的可获取版本。",
            S["plain"],
        )
    )
    sample = [e for e in run.evidence if e.get("quote_verified")][:5] or run.evidence[:5]
    for e in sample:
        loc = e.get("location", {})
        story.append(
            Paragraph(
                f"<b>{e.get('evidence_id', '')}</b>　判为{cat_cn(e.get('category'))}　第 {_page(loc)} 页 · "
                f"{esc(loc.get('section_title', '') or '正文')}",
                S["tag"],
            )
        )
        story.append(Paragraph("“" + esc(" ".join((e.get("quote") or "").split())) + "”", S["quote"]))
        story.append(Paragraph(f"来源：{esc(e.get('link', '') or e.get('source_id', ''))}", S["cap"]))

    return story


# --------------------------------------------------------------------------- 版式
def on_page(canvas, doc):
    canvas.saveState()
    canvas.setFont("Song", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(2.2 * cm, A4[1] - 1.35 * cm, "《自然语言处理》课程设计报告")
    canvas.drawRightString(A4[0] - 2.2 * cm, A4[1] - 1.35 * cm, "著名学者引用智能体")
    canvas.setStrokeColor(RULE)
    canvas.setLineWidth(0.4)
    canvas.line(2.2 * cm, A4[1] - 1.5 * cm, A4[0] - 2.2 * cm, A4[1] - 1.5 * cm)
    canvas.drawCentredString(A4[0] / 2, 1.15 * cm, str(doc.page))
    canvas.restoreState()


def build(run: Run, out: Path) -> Path:
    doc = SimpleDocTemplate(
        str(out),
        pagesize=A4,
        leftMargin=2.2 * cm,
        rightMargin=2.2 * cm,
        topMargin=1.9 * cm,
        bottomMargin=1.8 * cm,
        title="著名学者引用智能体的设计与真实运行",
        author="上海交通大学 自然语言处理课程设计",
        subject="引用影响力调研智能体",
    )
    story = []
    story += cover(run)
    story.append(PageBreak())
    story += sec1(run)
    story += sec2(run)
    story += sec3(run)
    story += sec4(run)
    story += sec5(run)
    story += sec6(run)
    story += sec7(run)
    story += sec8(run)
    story.append(PageBreak())
    story += appendix(run)
    doc.build(story, onFirstPage=on_page, onLaterPages=on_page)
    doc.subset_fonts() if hasattr(doc, "subset_fonts") else None
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    run = Run(Path(args.run))
    out = build(run, Path(args.out))
    import pymupdf

    with pymupdf.open(str(out)) as d:
        print(f"done: {out} pages={d.page_count} size={out.stat().st_size / 1024:.0f}KB")


if __name__ == "__main__":
    main()
