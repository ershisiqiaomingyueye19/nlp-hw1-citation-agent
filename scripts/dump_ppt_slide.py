"""打印指定页的形状结构（名称、位置、字号、文本），便于精确改写。"""
from __future__ import annotations

import sys
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu


def describe(shape, indent: int = 0) -> None:
    pad = " " * indent
    left = Emu(shape.left).inches if shape.left is not None else 0
    top = Emu(shape.top).inches if shape.top is not None else 0
    w = Emu(shape.width).inches if shape.width is not None else 0
    h = Emu(shape.height).inches if shape.height is not None else 0
    print(f"{pad}- [{shape.shape_type}] id={shape.shape_id} name={shape.name!r} "
          f"pos=({left:.2f},{top:.2f}) size=({w:.2f}x{h:.2f})")
    if shape.has_text_frame:
        for i, para in enumerate(shape.text_frame.paragraphs):
            runs = [(r.text, r.font.size.pt if r.font.size else None,
                     r.font.bold, r.font.name) for r in para.runs]
            print(f"{pad}    p{i} align={para.alignment} runs={runs}")
    if getattr(shape, "has_table", False) and shape.has_table:
        for row in shape.table.rows:
            print(f"{pad}    row: " + " | ".join(c.text.replace('\n', ' / ') for c in row.cells))


def main() -> int:
    path = Path(sys.argv[1])
    pages = [int(x) for x in sys.argv[2].split(",")]
    prs = Presentation(str(path))
    print(f"slide size = {Emu(prs.slide_width).inches:.2f} x {Emu(prs.slide_height).inches:.2f} in")
    for n in pages:
        slide = prs.slides[n - 1]
        print(f"\n===== slide {n} =====")
        for shape in slide.shapes:
            describe(shape)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
