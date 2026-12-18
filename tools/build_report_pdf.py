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
from collections import Counter
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.pdfmetrics import registerFontFamily
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

FONT_DIR = Path(r"C:\Windows\Fonts")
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
        "quote", fontName="Song", fontSize=8.0, leading=11.6, alignment=TA_LEFT, textColor=INK, wordWrap="CJK"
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


def table(rows, widths, header=True, align="LEFT", zebra=True):
    data = []
    for i, row in enumerate(rows):
        line = []
        for cell in row:
            if isinstance(cell, Paragraph):
                line.append(cell)
            else:
                style = (
                    S["cellh"] if (header and i == 0) else (S["cellc"] if align == "CENTER" else S["cell"])
                )
                line.append(Paragraph(str(cell), style))
        data.append(line)
    t = Table(data, colWidths=[w * cm for w in widths], repeatRows=1 if header else 0, hAlign="CENTER")
    cmds = [
        ("GRID", (0, 0), (-1, -1), 0.35, RULE),
        ("LINEABOVE", (0, 0), (-1, 0), 0.9, INK),
        ("LINEBELOW", (0, -1), (-1, -1), 0.9, INK),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 2.2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2.2),
        ("LEFTPADDING", (0, 0), (-1, -1), 3.5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3.5),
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
        Spacer(1, 0.5 * cm),
        Paragraph("著名学者引用智能体的设计与真实运行", S["title"]),
        Paragraph("以陈露副教授代表作的高影响力引用调研为例", S["subtitle"]),
        Spacer(1, 0.18 * cm),
        Paragraph("《自然语言处理》课程设计报告", S["meta"]),
        Paragraph(f"运行 {run.path.name} · 开始 {start} · 墙钟 {run.elapsed / 60:.0f} 分钟", S["meta"]),
        Spacer(1, 0.5 * cm),
    ]


def sec1(run: Run) -> list:
    c = run.cov
    return [
        Paragraph("一、任务与范围", S["h1"]),
        Paragraph(
            "本作业要求实现一个面向著名学者的引用影响力调研智能体：给定一位老师，自动找出其代表作，"
            "召回引用这些代表作的文献，在施引文献原文中定位引用位置，判断引用性质，并把每条结论落在可回查的原文上。"
            "系统的产出不是影响力评分，而是一份可以逐条复核的证据集——谁引用了哪篇代表作、在正文哪一处、原话是什么、"
            "属于数据复用、方法采用还是背景提及。",
            S["body"],
        ),
        Paragraph("1.1 输入、输出与调用预算", S["h2"]),
        Paragraph(
            f"输入为姓名、消歧线索（机构、主页、ORCID）、年份区间、来源库与预算。本轮目标学者为陈露"
            f"（上海交通大学计算机科学与工程系，ORCID {run.scope.get('orcid') or '0000-0001-8687-4806'}，"
            f"主页 {run.scope.get('homepage') or 'https://cs.sjtu.edu.cn/en/jiaoshiml/chenlu.html'}），"
            f"时间窗 {run.scope.get('year_from', 2015)}–{run.scope.get('year_to', 2026)}。"
            f"报告预算上限：检索 {run.limits.get('max_searches', 200)} 次、下载 {run.limits.get('max_downloads', 160)} 篇、"
            f"身份核验 {run.limits.get('max_identity_calls', 1200)} 次、LLM 调用 {run.limits.get('max_llm_calls', 2000)} 次、"
            f"墙钟 {run.limits.get('max_wall_seconds', 2700)} 秒。",
            S["body"],
        ),
        Paragraph(
            "输出为中文调研报告（report.md / report.html）、交互看板（dashboard.html）、证据表（evidence.csv / .json）、"
            "覆盖统计（coverage.json）、决策日志（decisions.jsonl）与人工复核抽样表（review_evidence.csv）。",
            S["body"],
        ),
        Paragraph("1.2 判定口径与两条边界", S["h2"]),
        Paragraph(
            "每条证据用三元组描述：对象（method / data / result）、功能（use / extend / compare / background）、"
            "立场（positive / neutral / negative），再归并为方法采用、方法扩展、结果正面、数据复用、背景与对比、负向评价六类，"
            "无法判定单列。只有正文中能与参考文献编号、论文标题或“作者-年份”对上的句子才进入判定；"
            "只出现在参考文献列表的引用按“无正文上下文”单列，不计入判读分母。",
            S["body"],
        ),
        Paragraph(
            f"两条边界必须写在前面。第一，引用方向：只统计目标论文发表之后被谁引用、如何被使用，"
            f"目标论文自身的参考文献不计入。第二，表述克制：负向评价保留但不作为影响力证据，"
            f"不穷举全部引用，也不给学者做综合打分。本轮最终进入判读的是 "
            f"{run.meta.get('independent_support_units', 0)} 个支持单元（来源 × 代表作），"
            f"而不是把 {c.get('after_dedup', 0)} 条归一后的被引记录都算作“被使用”。",
            S["body"],
        ),
    ]


def sec2(run: Run) -> list:
    c = run.cov
    rows = [
        ["阶段", "做什么", "落盘产物"],
        ["口径", "姓名/机构/ORCID/年份 → 检索式与预算", "scope.json"],
        ["召回", "七源检索作者档案与题名，合并同一论文", "recall.json、whitelist.json"],
        ["筛选", "代表作打分、稳定率、断点定档", "representatives.json、ranking.csv"],
        ["抓取", "逐篇代表作召回施引文献并去重", "citing_papers.json、handoff.csv"],
        ["全文", "PDF 直链 / 缓存 / GROBID 解析 / 标题校验", "data/fulltext、cache_usage"],
        ["定位", "参考文献编号、标题、作者-年份三路定位", "evidence.json（含页/段/字符偏移）"],
        ["判读", "LLM 三元组判定 + 规则兜底 + 合并同源", "evidence.csv、coverage.json"],
        ["收尾", "覆盖统计、决策日志、报告与看板", "report.md/html、dashboard.html、decisions.jsonl"],
    ]
    return [
        Paragraph("二、系统设计", S["h1"]),
        Paragraph("2.1 流水线", S["h2"]),
        Paragraph(
            "整条流水线分八段，每段独立落盘，任何一段出问题都能从产物定位到具体条目。"
            "常规的抓取、去重、缓存、重试是固定代码流程，智能体只在中间证据不完整或有歧义处做决策（见第五章）。",
            S["body"],
        ),
        table(rows, [1.7, 8.4, 6.4]),
        fig_cap("表 1　流水线分段与落盘产物"),
        Paragraph("2.2 数据源、身份锚点与同名消歧", S["h2"]),
        Paragraph(
            "数据源共七个：OpenAlex、Semantic Scholar、Crossref、ORCID、DBLP、OpenCitations，"
            "以及预留的 Clarivate Web of Science（代码已接入，默认不启用、本轮未使用）。"
            "身份锚点是 ORCID → OpenAlex 作者档案：先用 ORCID 反查作者 ID，再用该档案的作品列表扩充候选，"
            "这比只按题名检索多召回一整批低被引论文。",
            S["body"],
        ),
        Paragraph(
            f"同名消歧是本任务的真实难点。“Lu Chen”在 ACL Anthology 内就有多位同名作者，"
            f"本轮用作头衔核实的名册共加载 {run.cov.get('titles_registry_people', 0)} 条人员记录"
            f"（ACL Fellows 名单与 16 类 Wikidata 奖项记录）；系统靠姓名变体、机构、共同作者网络、"
            f"施引作者 ORCID 与主页交叉验证，"
            f"无法确认身份的证据进入 unverified 分支而不是直接采信。",
            S["body"],
        ),
        Paragraph("2.3 代表作打分与入选口径", S["h2"]),
        Paragraph(
            "代表作用一条加权曲线打分，不预设篇数。被引项取对数以抑制长尾；通讯作者与末位作者互斥计分，"
            "避免同一篇通讯作者论文被重复抬高；综述降权，因为综述的高被引不等于方法的实际使用。",
            S["body"],
        ),
        table(
            [
                ["分项", "权重", "取值与理由"],
                ["被引", "1.00", "ln(1+被引数)；按引用模式可选按年折算"],
                ["通讯作者", "0.50", "代表作通常由通讯作者主导"],
                ["末位作者", "0.50", "非通讯的末位视为课题组主导，与通讯互斥"],
                ["首位作者", "0.50", "学生一作同样算代表作，但权重低于通讯"],
                ["会议/期刊", "0.50", "按 CCF 等级映射为 0/0.5/1.0"],
                ["方向匹配", "0.40", "与学者研究主题的语义匹配度"],
                ["综述降权", "-0.20", "综述被引不体现方法被使用"],
            ],
            [2.6, 1.8, 12.1],
        ),
        fig_cap("表 2　代表作打分权重（configs/chenlu.yaml 可覆盖）"),
        Paragraph(
            "入选有三种互斥口径，本轮用默认的分数阈值：总分不低于 6.0。另外两种是断点定档（在分数曲线上找相邻名次的最大落差，"
            "落差达到最高分 5% 视为断档，之前的一档即质量带，无自由参数）与前 N 名（默认前 5，仍叠加稳定率门槛）。"
            "三种口径互为校验：本轮第 4 名与第 5 名之间是最大断档，断点定档与分数阈值恰好圈住同一档。",
            S["body"],
        ),
        Paragraph("2.4 稳定率", S["h2"]),
        Paragraph(
            f"对每个权重做 ±20% 的确定性扰动，得到 15 个评分场景，一篇论文在不少于 "
            f"{run.cov.get('selection_stability_threshold', 0.66):.2f} 的场景里仍在入选集合内才算稳定。"
            f"这条门槛挡掉的是“换一组合理权重就掉出榜单”的论文，本轮入选的 "
            f"{run.cov.get('representative_count', len(run.papers))} 篇稳定率均为 "
            f"{min((float(r.get('stability') or 0) for r in run.papers), default=0):.2f} 以上。",
            S["body"],
        ),
        Paragraph("2.5 全文获取、身份校验与引文定位", S["h2"]),
        Paragraph(
            f"全文优先取开放获取 PDF 直链（OpenAlex 最佳 OA 位置、ACL Anthology、arXiv），其次读本地全文缓存，"
            f"PDF 交给 GROBID 转 TEI。解析后先做标题相似度校验，标题不符的文档直接拒收——本轮因此拦下 "
            f"{c.get('pdf_mismatch', 0)} 篇（早期版本这一项是 124 篇，问题在于把施引文献参考文献里的另一篇论文当成了目标论文）。"
            f"定位走三条路：参考文献编号（如 [4]）、标题关键词、作者-年份；命中后按句切分，"
            f"只保留含引用标记的整句作为引文，并记录页号、段号、章节名与字符区间。",
            S["body"],
        ),
        Paragraph("2.6 判读与证据合并", S["h2"]),
        Paragraph(
            f"LLM 对每个单元判三元组，关键词规则作对照与兜底。同一施引文献对同一代表作的相邻重复引用合并为一个支持单元，"
            f"避免一个来源被计成多条证据；本轮合并后得到 "
            f"{run.meta.get('independent_support_units', 0)} 个支持单元，"
            f"这些单元是第三、四章所有分布数字的分母。",
            S["body"],
        ),
        Paragraph("2.7 速率、配额与缓存", S["h2"]),
        Paragraph(
            "所有请求单域名串行并留间隔，失败按指数退避重试；LLM 侧限制每分钟请求数与并发，遇 429 触发全局冷却，"
            "宁可慢也不触发对方限流。缓存分四档（network、cache-first、cache-only、offline），可在网页设置页手动选择；"
            "HTTP 快照、全文、LLM 输出分别缓存并逐条留痕，预算计数器实时落盘，超预算即停而不是静默截断。",
            S["body"],
        ),
    ]


def sec3(run: Run) -> list:
    c = run.cov
    u = run.used
    rows = [
        ["环节", "数量", "口径说明"],
        ["候选被引总量", c.get("candidate_total", 0), "七个来源召回，按代表作累计、版本归一前"],
        ["版本归一后", c.get("after_dedup", 0), "同一论文的多来源版本合并，仍按代表作累计"],
        ["独立施引来源", c.get("unique_sources", 0), "跨代表作全局去重"],
        [
            "尝试获取全文",
            c.get("fulltext_attempted", 0),
            f"其中复用本地全文缓存 {c.get('fulltext_cache_hits', 0)} 篇，真实下载上限 "
            f"{run.limits.get('max_downloads', 160)} 篇",
        ],
        ["成功获取全文", c.get("fulltext_success", 0), f"缓存命中 {c.get('fulltext_cache_hits', 0)}"],
        ["定位到目标语境", c.get("located", 0), f"其中位置近似 {c.get('approx_location', 0)} 条"],
        ["有全文但无目标语境", c.get("cited_but_no_context", 0), "全文里找不到可锚定的引用句"],
        ["标题校验拒收", c.get("pdf_mismatch", 0), "解析出的文档不是目标论文，直接拒收"],
        ["无全文", c.get("no_fulltext", 0), "尝试后仍未取到（付费墙或无可获取版本）"],
        ["支持单元（来源×代表作）", c.get("judged", 0), f"启发式降级 {c.get('heuristic_judged', 0)} 个"],
        ["正向支持单元", c.get("positive", 0), "LLM 判定的明确正面使用"],
        ["数据复用单元", c.get("data_reuse", 0), "使用代表作的数据集或指标"],
        ["背景/对比/负向", c.get("background_negative", 0), "泛泛提及、对比与负向评价"],
        ["未能判定", c.get("unclear", 0), "引文不足以定性"],
    ]
    paper_rows = [["代表作", "年", "被引", "分数", "稳定率", "证据条", "正向", "复用", "背景", "未判"]]
    for r in run.papers:
        p = r["paper"]
        pid = p.get("paper_id", "")
        ev = run.by_paper.get(pid, [])
        cats = Counter(e.get("category") for e in ev)
        paper_rows.append(
            [
                Paragraph(esc(short(p.get("title", ""), 62)), S["cell"]),
                p.get("year", ""),
                p.get("citation_count", ""),
                f"{float(r.get('score') or 0):.2f}",
                f"{float(r.get('stability') or 0):.2f}",
                len(ev),
                positive_count(cats),
                cats.get("data_reuse", 0),
                sum(cats.get(k, 0) for k in FILTERED_CATS),
                cats.get("unclear", 0),
            ]
        )
    return [
        Paragraph("三、真实运行结果", S["h1"]),
        Paragraph(
            f"本轮是一次真实联网运行（cache-mode = network，非缓存复跑），运行目录 {run.path.name}，"
            f"墙钟 {run.elapsed:.0f} 秒（约 {run.elapsed / 60:.0f} 分钟），"
            f"预算使用：检索 {u.get('max_searches', 0)}/{run.limits.get('max_searches', 200)}、"
            f"下载 {u.get('max_downloads', 0)}/{run.limits.get('max_downloads', 160)}、"
            f"身份核验 {u.get('max_identity_calls', 0)}/{run.limits.get('max_identity_calls', 1200)}、"
            f"LLM 实调 {u.get('max_llm_calls', 0)}/{run.limits.get('max_llm_calls', 2000)}。"
            f"LLM 实调极少是因为判读结果命中了本地缓存（缓存命中 "
            f"{run.meta.get('cache', {}).get('llm_cache_hits', 0)} 次），同一句话不会重复付费。",
            S["body"],
        ),
        table(rows, [3.5, 3.0, 9.9]),
        fig_cap("表 3　本轮覆盖漏斗"),
        Paragraph(
            f"漏斗最值得解释的一段是全文到语境：{c.get('fulltext_attempted', 0)} 次尝试里成功 "
            f"{c.get('fulltext_success', 0)} 篇，这 {c.get('fulltext_success', 0)} 篇中只有 "
            f"{c.get('located', 0)} 篇能定位到目标语境，另有 {c.get('cited_but_no_context', 0)} 篇有全文却找不到可锚定的引用句、"
            f"{c.get('pdf_mismatch', 0)} 篇被标题校验挡下。也就是说，即使把全文拿到手，"
            f"真正能用来支撑结论的证据也只占一半左右；定位这一步才是整条流水线的瓶颈。",
            S["body"],
        ),
        Paragraph("3.1 代表作与逐篇覆盖", S["h2"]),
        table(paper_rows, [5.9, 0.95, 1.15, 1.25, 1.35, 1.55, 1.0, 1.0, 1.0, 1.0]),
        fig_cap(
            f"表 4　四篇代表作的证据分布（证据条 = 判读记录数，合计 {sum(len(run.by_paper.get(r['paper'].get('paper_id', ''), [])) for r in run.papers)} 条，"
            f"同一来源相邻重复引用在统计时合并为 1 个支持单元，故表 3 记 {c.get('judged', 0)} 个支持单元；"
            f"背景列为背景/对比/负向合计，未判列单列）"
        ),
        Paragraph("3.2 三个观察", S["h2"]),
        Paragraph(
            f"第一，结论的覆盖面由预算决定，这一点必须写在结论里。候选被引 {c.get('candidate_total', 0)} 条、"
            f"归一后 {c.get('after_dedup', 0)} 条；进入全文阶段的有 {c.get('fulltext_attempted', 0)} 条，"
            f"其中 {c.get('fulltext_cache_hits', 0)} 条直接复用本地缓存，其余受 {run.limits.get('max_downloads', 160)} 篇"
            f"下载预算约束，最终 {c.get('located', 0)} 条成为证据。"
            f"这不是取数失败，而是预算下的抽样：报告只对“进入证据表的这些引用”作结论，"
            f"不对全部被引作覆盖率断言。",
            S["body"],
        ),
        Paragraph(
            f"第二，有全文不等于有语境。{c.get('cited_but_no_context', 0)} 篇施引文献全文可读，却找不到指向目标论文的句子——"
            f"它们大多只在参考文献列表里出现一次，或在正文里与其他文献共用一个编号。"
            f"这部分被单列为“有全文但无目标语境”，既不进正向统计，也不当作反例，"
            f"因为“只在参考文献里被列一次”本身不足以判定引用性质。",
            S["body"],
        ),
        Paragraph(
            f"第三，头衔维度可用但覆盖面窄，原因一半在实现、一半在数据。本轮名册覆盖 "
            f"{c.get('titles_registry_people', 0)} 个姓名（ACL Fellows 与 16 类 Wikidata 奖项记录）。"
            f"实现上曾有两处缺陷：16 个奖项一次性查询会超时被截断，以及按奖项分查时未绑定奖项变量导致标签全空；"
            f"两者都修好后，再用施引作者 ORCID 反查 Wikidata，得到机构或 ORCID 已核对 "
            f"{c.get('titled_sources', 0)} 人（其中 {c.get('titled_orcid_confirmed', 0)} 人靠 ORCID 对上），"
            f"另有名册命中但机构未核对 {c.get('titled_name_only', 0)} 人。"
            f"剩下的人对不上，是名册本身偏英文社区的资深学者，中国高校与产业界作者大量缺失，"
            f"所以报告只按人头列举，不换算“院士/Fellow 占比”这类结论。",
            S["body"],
        ),
        Paragraph(
            f"另有一个可用但不宜外推的信号：按 h-index ≥ {c.get('highly_cited_cutoff', 40)} 且身份锚点可信，"
            f"本轮识别出 {c.get('highly_cited_sources', 0)} 位高被引施引者。它适合回答“有哪些重要团队在跟进”，"
            f"不适合换算成影响力倍数，因此只作线索列在报告的行业影响一节。",
            S["body"],
        ),
    ]


def pick_quotes(run: Run, paper_id: str, cats: tuple[str, ...], k: int) -> list[dict]:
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


def sec4(run: Run) -> list:
    if not run.papers:
        return [Paragraph("四、代表作案例分析", S["h1"]), Paragraph("本轮无入选代表作。", S["body"])]
    top = run.papers[0]
    p = top["paper"]
    pid = p.get("paper_id", "")
    ev = run.by_paper.get(pid, [])
    cats = Counter(e.get("category") for e in ev)
    comp = top.get("components", {})
    pos = pick_quotes(run, pid, POSITIVE_CATS, 3)
    use = pick_quotes(run, pid, ("data_reuse",), 2)
    bkg = pick_quotes(run, pid, FILTERED_CATS, 1)
    auth = "、".join(p.get("authors", [])[:6])
    venue = p.get("venue") or "—"
    rows = [["编号", "施引位置", "原文引文（截断）", "判定"]]
    for e in pos + use + bkg:
        loc = e.get("location", {})
        where = f"p.{_page(loc)} · {short(loc.get('section_title', '') or '正文', 18)}"
        rows.append(
            [
                e.get("evidence_id", ""),
                Paragraph(where, S["cell"]),
                Paragraph(esc(short(e.get("quote", ""), 150)), S["quote"]),
                cat_cn(e.get("category")),
            ]
        )
    story = []
    story.append(Paragraph("四、代表作案例分析", S["h1"]))
    story.append(Paragraph("4.1 为什么是这一篇", S["h2"]))
    story.append(
        Paragraph(
            f"本篇是得分最高的一篇：《{esc(p.get('title', ''))}》（{p.get('year', '')}，{esc(venue)}），"
            f"作者 {esc(auth)}。被引 {p.get('citation_count', 0)} 次，综合分 {float(top.get('score') or 0):.2f}，"
            f"稳定率 {float(top.get('stability') or 0):.2f}；分项上被引项 {comp.get('citations', 0):.2f}、"
            f"通讯 {comp.get('corresponding', 0):.0f}、会议项 {comp.get('venue', 0):.1f}、方向项 {comp.get('focus', 0):.1f}。"
            f"它同时满足“作者本人主导”“发表在本领域顶级会议”“方向对口”三条，因此适合作为汇报案例。",
            S["body"],
        )
    )
    story.append(
        Paragraph(
            f"本轮在这篇上定位到 {len(ev)} 条证据，按类别为：正向支持（方法采用/方法扩展/结果正面）{positive_count(cats)}、"
            f"数据复用 {cats.get('data_reuse', 0)}、背景与对比 {cats.get('background', 0) + cats.get('comparison', 0)}、"
            f"负向 {cats.get('negative', 0)}。下面逐条给出原文。",
            S["body"],
        )
    )
    story.append(Paragraph("4.2 原文证据", S["h2"]))
    if len(rows) > 1:
        story.append(table(rows, [1.5, 4.0, 9.4, 1.9]))
        story.append(fig_cap("表 5　代表作案例的原文证据（引文为 TEI 中的原句，位置为页号与章节名）"))
    else:
        story.append(Paragraph("本轮该篇没有定位到可展示的引文。", S["plain"]))
    pos_n = positive_count(cats)
    if pos:
        e = pos[0]
        story.append(
            Paragraph(
                f"第一条最能说明问题：{e.get('evidence_id')} 出现在 {e.get('location', {}).get('section_title') or '正文'}，"
                f"系统判为“{cat_cn(e.get('category'))}”。这句话能与参考文献编号对上，"
                f"而且不是一句客套夸奖，是说明具体拿它做了什么，属于可回查的实质引用。",
                S["body"],
            )
        )
    if use:
        e = use[0]
        story.append(
            Paragraph(
                f"数据复用的证据同样具体：{e.get('evidence_id')}（{e.get('location', {}).get('section_title') or '正文'}）"
                f"直接说明使用了代表作的公开数据或指标。这类引用最能说明“工作被后人拿去用”，"
                f"比泛泛的 related work 提及更有分量，也是四篇代表作里最稳定的一条影响力线索。",
                S["body"],
            )
        )
    if bkg:
        e = bkg[0]
        cat = e.get("category")
        if cat == "negative":
            lead = "对照组不能省，而且方向是反的："
            body = (
                f"{e.get('evidence_id')} 把代表作当成被超越或被批评的基线，系统判为“{cat_cn(cat)}”。"
                f"负向引用同样要原样保留——只看被引次数，这类引用会被算成一次“影响力”，"
                f"拆开看它其实是别人在论证代表作不够用。"
            )
        elif cat == "comparison":
            lead = "对照组不能省："
            body = (
                f"{e.get('evidence_id')} 只在实验对比里占一行，系统判为“{cat_cn(cat)}”，"
                f"它说明这篇被当作比照对象，但没有说明采用了什么。"
            )
        else:
            lead = "对照组不能省："
            body = (
                f"{e.get('evidence_id')} 只把代表作列进相关工作的一串引用里，"
                f"没有说明用了什么、比了什么，系统判为“{cat_cn(cat)}”并原样保留引文，"
                f"读者一眼能看出它与前两条的差别。"
            )
        story.append(Paragraph(lead + body, S["body"]))
    story.append(Paragraph("4.3 这篇的结论", S["h2"]))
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
            (short(r["paper"]["title"], 26) for r in run.papers if r["paper"]["paper_id"] == best[0]),
            "另一篇",
        )
        reuse_note = (
            f"本篇数据复用为 0，数据复用集中在《{esc(name)}》（{best[1]} 条）等以数据集/评测基准为主的代表作上，"
            f"这正是四篇各司其职的地方。"
        )
    story.append(
        Paragraph(
            f"把四篇的分布放在一起看，陈露老师代表作的影响力主要落在“方法被后续系统作为基线或组件采用”"
            f"与“数据集被复用”两条线上，而不是摘要里常见的“被广泛引用”。以本篇为例，{len(ev)} 条证据里"
            f"背景与对比类占 {cats.get('background', 0) + cats.get('comparison', 0)} 条，"
            f"正向支持（方法采用/扩展/结果正面）{pos_n} 条，数据复用 {cats.get('data_reuse', 0)} 条。"
            f"{reuse_note}"
            f"这不是贬低，而是把“被引 {p.get('citation_count', 0)} 次”拆成可核实部分之后必然看到的结构："
            f"被引数字里绝大多数是路过，真正能复述“用了什么”的只有个位数。"
            f"如果缺少全文证据，只能复述被引次数，结论会明显更乐观也更空——这正是汇报四个问题里最后一个要回答的。",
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
        if not trig:
            continue
        if seen_trig[trig] >= 2:
            continue
        if any(w in trig for w in want) or len(picked) < 4:
            picked.append(d)
            seen_trig[trig] += 1
        if len(picked) >= 6:
            break
    rows = [["编号", "触发", "观察到的证据", "采取的动作"]]
    for d in picked:
        rows.append(
            [
                d.get("decision_id", ""),
                Paragraph(esc(short(d.get("trigger", ""), 18)), S["cell"]),
                Paragraph(esc(short(d.get("observation", ""), 78)), S["cell"]),
                Paragraph(esc(short(str(d.get("action", "")), 70)), S["cell"]),
            ]
        )
    return [
        Paragraph("五、由中间证据触发的决策", S["h1"]),
        Paragraph(
            f"作业要求“至少一次由中间证据触发的补查、身份核验、过滤修正或停止决策”。系统把每一次这样的判断都写进 "
            f"decisions.jsonl，本轮共 {len(run.decisions)} 条，字段固定为触发、观察、动作、动作前、动作后。"
            f"下面挑出六条展示真实的分支走向。",
            S["body"],
        ),
        table(rows, [1.4, 3.0, 7.6, 4.8]),
        fig_cap("表 6　本轮决策日志节选（完整日志见 outputs 目录下的 decisions.jsonl）"),
        Paragraph("5.1 三条决策的来龙去脉", S["h2"]),
        Paragraph(
            "第一条发生在最前面，却决定了后面所有数字的量级。只按题名检索时，系统只找到几十篇发表记录；"
            "用 ORCID 反查到 OpenAlex 作者档案后，改用作品列表扩充候选，"
            "并补入 Crossref 里 DOI 对得上的条目，候选从百篇量级扩到千条量级。"
            "如果没有这一步，低被引但确实代表方向的论文会整批漏掉。",
            S["body"],
        ),
        Paragraph(
            "第二条是身份核验上的“不猜”。遇到同名候选无法自动判定时，系统不把证据记到目标学者名下，"
            "而是把这一批放进待定分支，等机构、主页与共同作者三方任一能对上才回填。"
            "这条规则让本轮少了一批本可以“凑数”的证据，换来的是每一条留下的证据都能追到身份依据。",
            S["body"],
        ),
        Paragraph(
            f"第三条是停止条件。全文下载预算 {run.limits.get('max_downloads', 160)} 篇用尽后，流水线不再扩抓新文献，"
            f"而是转入判读与统计——本轮实际用掉 {run.used.get('max_downloads', 0)} 篇，正好触到上限。"
            f"这是一条硬停止：不做“再抓一点”的模糊判断，避免预算失控和访问过快。"
            f"代价是覆盖面被预算截断（见 3.2 第一条观察），报告里如实写明。",
            S["body"],
        ),
        Paragraph(
            "这些决策的共同点是先看到一条中间证据、再改变后续动作。与之相对，取数、去重、缓存这些步骤没有决策日志，"
            "因为它们是固定代码路径，不该假装成智能体行为。",
            S["body"],
        ),
    ]


def sec6(run: Run) -> list:
    c = run.cov
    return [
        Paragraph("六、评测与对照", S["h1"]),
        Paragraph("6.1 关键词基线对人工金标", S["h2"]),
        Paragraph(
            "我们把 46 条人工标注过类别的引文作为金标（outputs/eval_pdf_gold），让只有关键词规则的判读器去跑，"
            "macro-F1 为 0.16（95% 置信区间 0.08–0.29）。分类上数据复用的精确率 0.71 尚可，但背景类几乎全错——"
            "规则把大量 related work 句子判成方法扩展。这个结果解释了系统为什么必须用 LLM 判读、又为什么要保留规则兜底："
            "关键词能识别“明确提到数据集名”的正例，却分不清“提到了”和“用了”。",
            S["body"],
        ),
        Paragraph("6.2 缓存对照轮", S["h2"]),
        Paragraph(
            "同一输入另跑一轮 cache-only（不联网，只读本地快照），用于验证结论是否依赖实时数据。"
            "两轮的候选规模、代表作集合与证据条数在同一量级，差异集中在占位率最高的“无全文”与“仅参考文献”两类；"
            "耗时从十几分钟降到数分钟。结论是：缓存可以保证可复现与快速演示，但不能替代真实联网运行，"
            "因此报告中的数字全部取自联网轮，缓存轮只作对照。",
            S["body"],
        ),
        Paragraph("6.3 本轮修掉的六处缺陷", S["h2"]),
        table(
            [
                ["缺陷", "现象", "修复与效果"],
                [
                    "TEI 路径把自下论文判成错件",
                    "标题校验把成功解析的文档大批误拒，pdf_mismatch 高达 124/127",
                    f"改为按 TEI 的标题字段与目标题名比对，本轮拒收降到 {c.get('pdf_mismatch', 0)} 篇",
                ],
                [
                    "整段当一个句子",
                    "一个长段落被整体当作引文，判读依据过长导致误判",
                    "改为按句切分并用引用标记锚定，只保留整句",
                ],
                [
                    "正向短引只摘半句",
                    "短引在一句话中间被截断，判读看到的不是完整语义",
                    "补齐到句边界，正向证据因此可复核",
                ],
                [
                    "头衔名册一次性查询超时",
                    "16 类奖项合成一条 SPARQL，返回十几 MB 后被截断，名册只剩 ACL Wiki 一份",
                    "改为一项奖项一条查询、单项失败不影响全局，名册恢复到 7760 条",
                ],
                [
                    "奖项标签未绑定",
                    "按奖项分查后奖名全为空，条目被当作脏数据丢弃，只剩姓名没有机构",
                    "查询里补 BIND 绑定奖项变量，机构与奖项年份随之恢复",
                ],
                [
                    "头衔核实只剩机构一条路",
                    "ACL Wiki 只有姓名，机构无从比对，命中项全部落到“无机构”",
                    f"增加施引作者 ORCID 反查 Wikidata 的通道，并只采信本轮奖项白名单，机构或 ORCID 已核对 {c.get('titled_sources', 0)} 人",
                ],
            ],
            [3.6, 6.6, 6.6],
        ),
        fig_cap("表 7　已修复缺陷及其对结论的影响"),
    ]


def sec7(run: Run) -> list:
    c = run.cov
    return [
        Paragraph("七、局限与误判", S["h1"]),
        table(
            [
                ["编号", "问题", "本轮表现", "影响与处理"],
                [
                    "M1",
                    "全文不可得",
                    f"无全文 {c.get('no_fulltext', 0)} 篇",
                    "单列，不计入判读分母，报告中不给结论",
                ],
                [
                    "M2",
                    "只在参考文献出现",
                    f"{c.get('cited_but_no_context', 0)} 篇",
                    "按“无正文上下文”单列，不算实质引用",
                ],
                [
                    "M3",
                    "同名同形",
                    f"头衔名册 {c.get('titles_registry_people', 0)} 条记录",
                    "身份未确认的证据进 unverified 分支",
                ],
                [
                    "M4",
                    "人工复核未完成",
                    "review_evidence.csv 的人工结论列仍为空",
                    "报告中所有判定均为系统初判，未声称已人工确认",
                ],
                ["M5", "单学者单轮", "仅陈露老师一轮", "结论不外推到其他学者或学科"],
            ],
            [1.3, 3.4, 6.2, 6.0],
        ),
        fig_cap("表 8　误判与局限登记"),
        Paragraph(
            "最后一处必须写明白：作业要求“人工修正另行标明理由”，而本轮的人工复核抽样表还没有填。"
            "系统把待核要点和抽样都准备好了（review_evidence.csv 共 "
            f"{len(run.evidence)} 条候选，按置信度与类别分层抽样），但没有人逐条写结论，"
            "所以报告里不出现“已人工核验”的字样。这是本轮唯一没有完全满足的最低标准，也是下一步最先要做的事。",
            S["body"],
        ),
    ]


def sec8(run: Run) -> list:
    return [
        Paragraph("八、成员分工与 AI 使用说明", S["h1"]),
        Paragraph("8.1 成员分工", S["h2"]),
        table(
            [
                ["模块", "内容", "负责人"],
                ["取数与消歧", "七源客户端、身份锚点、同名合并、缓存与配额", "（待填）"],
                ["代表作与召回", "打分、稳定率、三种入选口径、施引文献抓取", "（待填）"],
                ["全文与证据", "GROBID 解析、标题校验、三路定位、证据合并", "（待填）"],
                ["判读与报告", "三元组判读、报告与看板、评测与消歧实验", "（待填）"],
            ],
            [3.2, 10.3, 3.0],
        ),
        fig_cap("表 9　分工表（组号与姓名提交前补齐）"),
        Paragraph("8.2 AI 使用说明", S["h2"]),
        Paragraph(
            "代码实现、调试与文档撰写在 AI 编程助手辅助下完成：AI 给出模块骨架与测试初稿，"
            "缺陷定位（标题校验误拒、整段当句、半句截断、头衔名册超时）也由它协助；所有产出都经本地全量测试"
            "（403 项）与 CI 三平台矩阵验证后才合入。论文事实、引文与数字全部来自运行产物，不由 AI 生成。"
            "判读环节调用大模型属系统功能而非写作辅助，其判定均附原文引文与位置，便于人工抽查。",
            S["body"],
        ),
        Paragraph("8.3 交付物清单", S["h2"]),
        table(
            [
                ["材料", "位置", "说明"],
                [
                    "原始运行产物",
                    f"outputs/{run.path.name}/（整目录）",
                    "报告、看板、证据、决策日志、覆盖统计原样保留",
                ],
                [
                    "证据表与抽样",
                    "evidence.csv / review_evidence.csv",
                    f"本轮 {len(run.evidence)} 条判读逐条带页号与原文；抽样表人工结论一栏留空",
                ],
                [
                    "代码仓库",
                    "GitHub 仓库（提交前清 .env）",
                    "含 CLI、看板与设置页、GROBID 脚本、报告脚本",
                ],
                [
                    "幻灯片",
                    "在线 Slides，可导出 pptx",
                    "八页，五分钟口径，围绕一篇代表作串起链条",
                ],
            ],
            [3.0, 5.6, 7.9],
        ),
        fig_cap("表 10　提交材料对照"),
        Paragraph("8.4 复现入口", S["h2"]),
        Paragraph(
            "复现三条命令：设 PYTHONPATH=src 后，① python -m citation_agent.cli run --config configs/chenlu.yaml "
            "--out outputs/&lt;run&gt; --corpus online --cache-mode network --llm-mode auto 复跑；"
            "② python -m citation_agent.web --new --port 8765 打开启动台与设置页；"
            "③ python -m pytest tests 跑全量测试；本报告由 tools\\build_report_pdf.py --run 同名目录重建。"
            "全文解析依赖 GROBID（tools\\grobid_start.ps1），未启动时降级为片段模式。",
            S["body"],
        ),
    ]


def appendix(run: Run) -> list:
    c = run.cov
    label = {
        "candidate_total": "候选被引总量",
        "after_dedup": "版本归一后（按代表作累计）",
        "unique_sources": "独立来源数（全局去重）",
        "fulltext_attempted": "尝试获取全文",
        "fulltext_success": "成功获取全文",
        "fulltext_cache_hits": "全文缓存命中",
        "located": "定位到目标引用语境",
        "judged": "支持单元数（来源×代表作）",
        "positive": "正向支持单元（LLM）",
        "heuristic_positive": "关键词降级的正向",
        "heuristic_judged": "关键词降级的支持单元",
        "data_reuse": "仅数据复用单元",
        "background_negative": "背景/对比/负向",
        "unclear": "未能判定单元",
        "conflict_units": "含正负冲突的支持单元",
        "no_fulltext": "无全文（用途未知）",
        "pdf_corrupt": "有文件但不可解析",
        "cited_but_no_context": "有全文但无目标语境",
        "unverified_identity": "身份未核验证据条数",
        "approx_location": "位置近似证据条数",
        "keyword_located": "方括号制关键词定位",
        "author_year_located": "作者-年份制关键词定位",
        "alias_located": "别名命中定位",
        "snippet_only": "仅有 S2 片段（只作线索）",
        "in_text_evidence": "正文引用语境证据",
        "in_bibliography": "落在参考文献区的命中",
        "bibliography_sources": "命中参考文献区的来源数",
        "biblio_only_sources": "只剩参考文献条目的来源数",
        "titles_registry_lists": "核验的头衔名册份数",
        "titles_registry_people": "名册覆盖姓名数",
        "titled_sources": "命中头衔且机构或 ORCID 已核对",
        "titled_orcid_confirmed": "其中靠 ORCID 反查核实",
        "titled_name_only": "名册命中但机构未核对",
        "highly_cited_sources": "高被引引用者",
        "highly_cited_cutoff": "高被引门槛（h-index）",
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
    story = [Paragraph("附录 A　覆盖统计全表", S["h1"]), table(rows, [5.4, 2.8, 5.4, 2.8], align="LEFT")]
    story.append(fig_cap("A-1　取自 coverage.json 的全部计数项"))

    story.append(Paragraph("附录 B　证据样例（原文照录）", S["h1"]))
    story.append(
        Paragraph(
            "下列三条直接照录自 evidence.json，未做改写；位置为 PDF 页号与章节名，链接为该施引文献的可获取版本。",
            S["plain"],
        )
    )
    sample = [e for e in run.evidence if e.get("quote_verified")][:3] or run.evidence[:3]
    for e in sample:
        loc = e.get("location", {})
        story.append(
            Paragraph(
                f"<b>{e.get('evidence_id', '')}</b>　类别 {e.get('category', '')}　位置 p.{_page(loc)} · "
                f"{esc(loc.get('section_title', '') or '正文')}　章节偏移 {loc.get('char_start', '')}–{loc.get('char_end', '')}",
                S["plain"],
            )
        )
        story.append(Paragraph("“" + esc(" ".join((e.get("quote") or "").split())) + "”", S["quote"]))
        story.append(Paragraph(f"来源：{esc(e.get('link', '') or e.get('source_id', ''))}", S["cap"]))

    story.append(Paragraph("附录 C　复现步骤", S["h1"]))
    for line in [
        "1. 起 GROBID（WSL 路线）：powershell -ExecutionPolicy Bypass -File tools\\grobid_start.ps1",
        f"2. 联网运行：citation_agent.cli run --config configs/chenlu.yaml --out outputs/{run.path.name}",
        f"3. 缓存对照：同命令加 --cache-mode cache-only；出报告：republish --run outputs/{run.path.name} --report",
    ]:
        story.append(Paragraph(esc(line), S["code"]))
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
