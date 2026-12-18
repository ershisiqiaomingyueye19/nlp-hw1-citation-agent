"""运行进度：给后台进程和页面共用的一份进度快照。

为什么不做成回调直接推给页面：一次运行是独立子进程，页面只通过 `/api/job`
轮询。子进程把自己走到哪一步写进 `outputs/<run>/progress.json`，页面读这份
文件即可，进程挂了也不会留下"永远 40%"的假象（退出码由任务表判定）。

写盘用"临时文件 + 原子替换"，页面不会读到写了一半的 JSON。
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

# (key, 页面显示的中文名, 权重)。权重按实测墙钟占比估：读全文+判读最长。
STAGES: list[tuple[str, str, float]] = [
    ("prepare", "取数：作者档案与候选论文", 16),
    ("select", "选代表作：打分与入选", 5),
    ("collect", "召回：逐篇代表作找施引文献", 18),
    ("read", "读全文：下载、定位、判读", 46),
    ("aggregate", "聚合：覆盖统计与冲突口径", 5),
    ("publish", "出产物：报告、看板、证据表", 10),
]

STAGE_LABEL = {key: label for key, label, _ in STAGES}
STAGE_INDEX = {key: i + 1 for i, (key, _, _) in enumerate(STAGES)}
_TOTAL_WEIGHT = sum(w for _, _, w in STAGES)


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


class Progress:
    """一次运行的进度记录器。

    - `stage(key)` 换阶段：立刻落盘并打印一行阶段横幅（进 run.log）；
    - `advance(n, message)` 在当前阶段内推进计数；页面按 done/total 画条；
    - 写盘节流 0.4 秒，避免每个来源都敲一次磁盘；
    - 所有异常都不外抛：进度坏了不能把一轮运行拖死。
    """

    def __init__(self, out_dir: str | Path, *, interval: float = 0.4, echo: bool = True):
        self.path = Path(out_dir) / "progress.json"
        self.interval = interval
        self.echo = echo
        self.started = time.monotonic()
        self.started_at = time.time()
        self.records: list[dict] = []  # 已完成阶段的用时，供页面展示"每步耗时"
        self.state = {
            "status": "running",
            "stage_key": "",
            "stage_label": "",
            "stage_index": 0,
            "stage_total": len(STAGES),
            "done": 0,
            "total": 0,
            "message": "",
            "note": "",
            "counters": {},
        }
        self._last_flush = 0.0
        self._last_stage = ""
        self._lock = threading.RLock()
        self._closed = False
        # 上一轮进程被 kill 时，progress.json 会永远停在 "running 40%"。
        # 新一轮启动先把这种情况标成 interrupted，页面才不会把死进程当在跑。
        self._mark_stale()
        self._beat = threading.Thread(target=self._heartbeat, daemon=True)
        self._beat.start()

    def _mark_stale(self) -> None:
        """上一份进度是 running 且不是本进程写的 → 标成中断，保留现场。"""
        try:
            if not self.path.is_file():
                return
            previous = json.loads(self.path.read_text(encoding="utf-8"))
            if previous.get("status") != "running":
                return
            if int(previous.get("pid") or 0) == os.getpid():
                return
            previous.update(
                status="interrupted",
                message="上一次运行未正常结束（进程已退出），进度标记为中断",
                updated_at=time.time(),
            )
            self.path.write_text(
                json.dumps(previous, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except Exception:  # 进度文件坏了不能拦住运行
            pass

    def _heartbeat(self) -> None:
        """每 90 秒落一次盘：外呼卡住时 earliest 页面也能看出"还活着、卡在哪一步"。"""
        while not self._closed:
            time.sleep(90)
            if self._closed:
                return
            try:
                with self._lock:
                    if self.state.get("status") == "running":
                        self._flush(force=True)
            except Exception:
                return

    # ---------------------------------------------------------------- 内部
    def _percent(self) -> float:
        # 终态优先：最后一个阶段没有分母（出产物就是一步）时，按权重算会停在 90，
        # 页面就会出现"已完成但条子差一截"。
        if self.state["status"] == "done":
            return 100.0
        weight_before = 0.0
        for key, _, weight in STAGES:
            if key == self.state["stage_key"]:
                fraction = 0.0
                if self.state["total"]:
                    fraction = min(1.0, self.state["done"] / self.state["total"])
                return _clamp((weight_before + weight * fraction) / _TOTAL_WEIGHT * 100)
            weight_before += weight
        return 0.0

    def _snapshot(self) -> dict:
        percent = self._percent()
        elapsed = time.monotonic() - self.started
        eta = None
        if self.state["status"] == "running" and percent >= 3 and elapsed > 5:
            eta = elapsed * (100 - percent) / percent
        return {
            **self.state,
            "percent": round(percent, 1),
            "elapsed_seconds": round(elapsed, 1),
            "eta_seconds": round(eta, 1) if eta and eta < 24 * 3600 else None,
            "stage_eta_seconds": self._stage_eta(elapsed, percent),
            "stages": [{"key": k, "label": lb, "weight": w} for k, lb, w in STAGES],
            "records": self.records[-8:],
            "started_at": self.started_at,
            "pid": os.getpid(),
            "updated_at": time.time(),
        }

    def _stage_eta(self, elapsed: float, percent: float) -> float | None:
        """当前阶段还剩多少秒：只用本阶段已花时间与本阶段完成比例估。"""
        if not self.state["total"] or self.state["done"] <= 0:
            return None
        spent = sum(r["seconds"] for r in self.records)
        current = max(0.0, elapsed - spent)
        rate = current / max(1, self.state["done"])
        left = (self.state["total"] - self.state["done"]) * rate
        return round(left, 1) if left > 0 else None

    def _flush(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_flush < self.interval:
            return
        self._last_flush = now
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".json.tmp")
                tmp.write_text(
                    json.dumps(self._snapshot(), ensure_ascii=False, indent=2), encoding="utf-8"
                )
                os.replace(tmp, self.path)
        except OSError:
            pass

    def _say(self, line: str) -> None:
        if not self.echo:
            return
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass

    # ---------------------------------------------------------------- 对外
    def stage(self, key: str, message: str = "", total: int = 0, note: str = "") -> None:
        if key not in STAGE_LABEL:
            raise KeyError(f"未知阶段：{key}")
        if self._last_stage:
            self.records.append(
                {
                    "stage": self._last_stage,
                    "seconds": round(time.monotonic() - self._stage_started, 1),
                }
            )
        self._stage_started = time.monotonic()
        self._last_stage = key
        self.state.update(
            stage_key=key,
            stage_label=STAGE_LABEL[key],
            stage_index=STAGE_INDEX[key],
            done=0,
            total=int(total or 0),
            message=message,
            note=note,
        )
        mark = f"[{STAGE_INDEX[key]}/{len(STAGES)}]"
        self._say(f"▸ {mark} {STAGE_LABEL[key]}" + (f" — {message}" if message else ""))
        self._flush(force=True)

    def advance(self, step: int = 1, message: str | None = None, *, counters: dict | None = None,
                note: str | None = None, total: int | None = None) -> None:
        self.state["done"] += step
        if total is not None:
            self.state["total"] = int(total)
        if self.state["total"]:
            self.state["done"] = min(self.state["done"], self.state["total"])
        if message is not None:
            self.state["message"] = message
        if note is not None:
            self.state["note"] = note
        if counters:
            self.state["counters"] = {**self.state["counters"], **counters}
        self._flush()

    def tick(self, message: str | None = None, *, counters: dict | None = None,
             note: str | None = None, total: int | None = None, done: int | None = None) -> None:
        """阶段内没有稳定分母时用：只更新说明与计数。"""
        if message is not None:
            self.state["message"] = message
        if note is not None:
            self.state["note"] = note
        if counters:
            self.state["counters"] = {**self.state["counters"], **counters}
        if total is not None:
            self.state["total"] = int(total)
        if done is not None:
            self.state["done"] = int(done)
        self._flush()

    def finish(self, message: str = "已完成") -> None:
        self._closed = True
        if self._last_stage:
            self.records.append(
                {"stage": self._last_stage, "seconds": round(time.monotonic() - self._stage_started, 1)}
            )
            self._last_stage = ""
        self.state.update(status="done", message=message, done=self.state["total"] or self.state["done"])
        self._say(f"✓ 完成，用时 {time.monotonic() - self.started:.0f} 秒")
        self._flush(force=True)

    def fail(self, message: str) -> None:
        self._closed = True
        self.state.update(status="failed", message=str(message)[:300])
        self._say(f"✗ 中止：{message}")
        self._flush(force=True)
