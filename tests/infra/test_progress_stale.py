"""进度不能假装还在跑：上一轮进程被杀，progress.json 会永远停在 running。"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.utils.progress import Progress  # noqa: E402


def test_stale_running_is_marked_interrupted(tmp_path):
    stale = {
        "status": "running",
        "stage_key": "judge",
        "stage_label": "判读",
        "percent": 40.0,
        "pid": 1,
        "message": "卡住的那一轮",
    }
    (tmp_path / "progress.json").write_text(
        json.dumps(stale, ensure_ascii=False), encoding="utf-8"
    )

    progress = Progress(tmp_path, echo=False)
    try:
        current = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
        assert current["status"] == "interrupted"
        assert "未正常结束" in current["message"]
        assert current["percent"] == 40.0  # 现场保留，不抹掉卡在哪一步
    finally:
        progress.finish()


def test_fresh_progress_keeps_running(tmp_path):
    progress = Progress(tmp_path, echo=False)
    try:
        progress.stage("collect", "开始采集")
        current = json.loads((tmp_path / "progress.json").read_text(encoding="utf-8"))
        assert progress.state["status"] == "running"
        assert current.get("pid")
    finally:
        progress.finish()
