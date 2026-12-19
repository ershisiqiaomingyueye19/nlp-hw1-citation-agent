# -*- coding: utf-8 -*-
"""把 docx 交给本机 Word 导出 PDF。

报告的唯一排版来源是 docx：Word 负责中文断行（避头点）、表格与页眉页脚，
因此 PDF 由 docx 导出，而不是另写一套 PDF 排版，避免两份文件版式不一致。

用法：
    python tools/docx_to_pdf.py <in.docx> <out.pdf>
"""

from __future__ import annotations

import sys
from pathlib import Path

import win32com.client as win32


def convert(src: Path, dst: Path) -> Path:
    app = win32.DispatchEx("Word.Application")
    app.Visible = False
    app.DisplayAlerts = 0
    doc = None
    try:
        doc = app.Documents.Open(str(src), ReadOnly=True, AddToRecentFiles=False)
        doc.ExportAsFixedFormat(
            OutputFileName=str(dst),
            ExportFormat=17,  # wdExportFormatPDF
            OpenAfterExport=False,
            OptimizeFor=0,
            CreateBookmarks=1,
            DocStructureTags=True,
        )
    finally:
        if doc is not None:
            doc.Close(SaveChanges=0)
        app.Quit()
    return dst


def main() -> None:
    src = Path(sys.argv[1]).resolve()
    dst = Path(sys.argv[2]).resolve()
    convert(src, dst)
    print(f"done: {dst} size={dst.stat().st_size / 1024:.0f}KB")


if __name__ == "__main__":
    main()
