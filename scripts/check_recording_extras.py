"""临时核验脚本：在真实运行的看板页上验窗录 + 片尾结果页 + 日志条 + 定长副本。

只读已有运行目录的页面与日志，写到 outputs/_rec_check_* 里，不动交付用的那一轮。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

SRC = ROOT / "outputs" / "live_chenlu_1219-192500"
OUT = ROOT / "outputs" / f"_rec_check_{time.strftime('%m%d-%H%M%S')}"
OUT.mkdir(parents=True, exist_ok=True)
for name in ("dashboard.html", "report.html", "progress.json", "run.log", "evidence.csv"):
    src = SRC / name
    if src.is_file():
        shutil.copy2(src, OUT / name)

os.environ["CITATION_RECORD_URL"] = "http://127.0.0.1:8914/launcher.html"

from citation_agent.recording import RunRecorder  # noqa: E402

rec = RunRecorder(
    OUT,
    mode="window",
    fps=2,
    target_seconds=6,
    result_seconds=6,
    window_title="Citation Agent",
    meta={"run_id": OUT.name, "scholar": "陈露", "mode_label": "核验 · 判定 live"},
)
rec.start()
time.sleep(45)
info = rec.stop()
print(json.dumps(info, ensure_ascii=False, indent=2))
print("OUT", OUT)
