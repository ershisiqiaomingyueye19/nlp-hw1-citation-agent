"""对比两份 PPTX 的逐页文本，输出差异（用于核对在线协作改动）。"""
from __future__ import annotations

import sys
from pathlib import Path

from pptx import Presentation


def slide_texts(path: Path) -> list[str]:
    prs = Presentation(str(path))
    out: list[str] = []
    for slide in prs.slides:
        lines: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                txt = shape.text_frame.text.strip()
                if txt:
                    lines.append(" ".join(txt.split()))
            if shape.has_table:  # type: ignore[attr-defined]
                for row in shape.table.rows:  # type: ignore[attr-defined]
                    cells = [" ".join(c.text.split()) for c in row.cells]
                    lines.append("|".join(cells))
        out.append("\n".join(lines))
    return out


def main() -> int:
    a_path, b_path = Path(sys.argv[1]), Path(sys.argv[2])
    a, b = slide_texts(a_path), slide_texts(b_path)
    print(f"A={a_path.name} slides={len(a)}")
    print(f"B={b_path.name} slides={len(b)}")
    for i in range(max(len(a), len(b))):
        ta = a[i] if i < len(a) else "<缺页>"
        tb = b[i] if i < len(b) else "<缺页>"
        if ta == tb:
            continue
        print(f"\n===== 第 {i + 1} 页差异 =====")
        la, lb = ta.split("\n"), tb.split("\n")
        sa, sb = set(la), set(lb)
        for line in la:
            if line not in sb:
                print(f"  - {line}")
        for line in lb:
            if line not in sa:
                print(f"  + {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
