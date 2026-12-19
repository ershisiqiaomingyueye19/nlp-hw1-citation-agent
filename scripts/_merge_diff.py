"""One-off: diff slide text between three deck snapshots (his / mine / pre-fix)."""
import json
import sys
from pathlib import Path

from pptx import Presentation

BASE = Path(r"D:\homework\自然语言处理\ppt_backup")
FILES = {
    "his": BASE / "深海金芒_文艺凯版_20261219-2118.pptx",
    "mine": BASE / "著名学者引用智能体_汇报_深海金芒版_我修版_20261219-2132.pptx",
    "prefix": BASE / "著名学者引用智能体_汇报_深海金芒版_修版前_20261219.pptx",
}


def dump(path):
    prs = Presentation(str(path))
    slides = []
    for s in prs.slides:
        shapes = []
        for sh in s.shapes:
            if not sh.has_text_frame:
                continue
            paras = [p.text for p in sh.text_frame.paragraphs]
            if not any(t.strip() for t in paras):
                continue
            shapes.append({"name": sh.name, "paras": paras})
        slides.append(shapes)
    return slides


data = {k: dump(v) for k, v in FILES.items()}
Path("_merge_dump.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

n = min(len(data["his"]), len(data["mine"]), len(data["prefix"]))
for i in range(n):
    h, m, p = data["his"][i], data["mine"][i], data["prefix"][i]
    his_diff = json.dumps(h, ensure_ascii=False) != json.dumps(p, ensure_ascii=False)
    my_diff = json.dumps(m, ensure_ascii=False) != json.dumps(p, ensure_ascii=False)
    if his_diff or my_diff:
        print(f"--- slide {i + 1}: his_changed={his_diff} mine_changed={my_diff}")
        hp = [x["paras"] for x in h]
        pp = [x["paras"] for x in p]
        for sh in range(max(len(hp), len(pp))):
            a = hp[sh] if sh < len(hp) else None
            b = pp[sh] if sh < len(pp) else None
            if a != b:
                print("  HIS vs PRE:", json.dumps({"pre": b, "his": a}, ensure_ascii=False)[:1200])
print("slides:", len(data["his"]), len(data["mine"]), len(data["prefix"]))
