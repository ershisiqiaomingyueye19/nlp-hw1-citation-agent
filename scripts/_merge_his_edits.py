"""One-off: merge collaborator (文艺凯) 21:10-21:18 text edits into the polished deck.

Base = my polished deck (correct layout), only his paragraph wording is carried over.
"""
import json
import sys
from pathlib import Path

from pptx import Presentation

BASE = Path(r"D:\homework\自然语言处理\ppt_backup")
MINE = BASE / "著名学者引用智能体_汇报_深海金芒版_我修版_20261219-2132.pptx"
OUT = Path(r"D:\homework\自然语言处理\ppt_backup\深海金芒_合并版_20261219.pptx")

# (old, new) applied on any slide; old strings come from the pre-fix snapshot text diff
EDITS = [
    ("四步都吃同一份证据文件：", "四步都和同一份证据文件关联："),
    ("四步各挡一类错，242 条单元才落得到原句。", "四个步骤各自按标准筛选，242 条单元才落得到原句。"),
    ("认文档　解析完先比标题相似度，对不上直接拒收，本轮 25 篇。",
     "认文档　解析完先看标题前 8 个词在不在文首，对不上直接拒收，本轮 25 篇。"),
    ("认条目　引用标记要落进参考文献条目，编号与年份都对得上。",
     "认条目　引用标记要落进参考文献条目，条目标题与年份都对得上。"),
    ("三条路径　编号最硬，标题关键词与作者-年份只补召回。",
     "三条路径　标记落进书目条目是主路；结构化缺失或零命中再退化到关键词、作者-年份兜底，且记为近似。"),
    ("为什么先认文档", "为什么先确认文档"),
    ("开放链接常指向预印本、勘误版甚至别的论文；先认文档，能省掉对错文档的无效定位，也避免把别人的正文记到目标学者头上。",
     "开放链接常指向预印本、勘误版甚至别的论文；先确认文档，能省掉对错文档的无效定位，也能避免把别人的文章误记到目标学者名下。"),
    ("误拒 25 篇是承认下来的保守代价，可复查；错认一条，整段结论就作废。",
     "哪怕只错误判断了一条，也会导致整段结论的错误。因此误拒 25 篇是必要的、可接受的代价，可以后续人工复查。"),
]


def replace_in_paragraph(par, old, new):
    runs = par.runs
    full = "".join(r.text for r in runs)
    if old not in full:
        return False
    start = full.index(old)
    end = start + len(old)
    # locate run span covering [start, end)
    pos = 0
    span = []
    for i, r in enumerate(runs):
        nxt = pos + len(r.text)
        if nxt > start and pos < end:
            span.append((i, pos))
        pos = nxt
    if not span:
        return False
    first, first_start = span[0]
    last = span[-1][0]
    head = runs[first].text[: start - first_start]
    tail_pos = pos
    last_start = span[-1][1]
    last_text = runs[last].text
    tail = last_text[end - last_start:]
    runs[first].text = head + new + tail
    for i in range(first + 1, last + 1):
        runs[i].text = ""
    return True


def main():
    prs = Presentation(str(MINE))
    applied = []
    for idx, slide in enumerate(prs.slides, start=1):
        for shape in slide.shapes:
            if not shape.has_text_frame:
                continue
            for par in shape.text_frame.paragraphs:
                for old, new in EDITS:
                    if replace_in_paragraph(par, old, new):
                        applied.append({"slide": idx, "shape": shape.name, "old": old[:24]})
    prs.save(str(OUT))
    print(json.dumps({"out": str(OUT), "applied": applied}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
