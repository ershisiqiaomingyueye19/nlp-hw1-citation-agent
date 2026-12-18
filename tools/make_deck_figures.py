# -*- coding: utf-8 -*-
"""从本轮运行产物生成汇报用的真实图表。

用法：
    python tools/make_deck_figures.py --run outputs/live_1218_network_verify --out-dir <dir>
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import rcParams

NAVY = "#004098"
GOLD = "#BFA25A"
GREY = "#6E6E6E"
LIGHT = "#D9DDE3"

rcParams["font.family"] = "Microsoft YaHei"
rcParams["axes.unicode_minus"] = False
rcParams["figure.facecolor"] = "white"
rcParams["savefig.facecolor"] = "white"

SHORT = {
    "LGESQL": "LGESQL",
    "SciEval": "SciEval",
    "Schema-Guided": "Schema-Guided",
    "WebSRC": "WebSRC",
}

# 证据类别 → 展示用的五类
BUCKETS = [
    ("background", "背景提及", "#E3E8EF"),
    ("comparison", "背景对比", "#C9D3E0"),
    ("data_reuse", "数据复用", GOLD),
    ("positive", "方法采用", NAVY),
    ("negative", "负向", "#8A94A0"),
    ("unclear", "未判定", "#F0F1F3"),
]


def short_name(title: str) -> str:
    for key, val in SHORT.items():
        if title.startswith(key):
            return val
    head = title.split(":")[0]
    return head if len(head) <= 14 else head[:12] + "…"


def read_ranking(run: Path):
    with open(run / "ranking.csv", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    out = [{
        "title": r["论文"],
        "score": float(r["基准分"]),
        "selected": r["是否入选"].strip().lower() == "true",
    } for r in rows]
    out.sort(key=lambda x: x["score"], reverse=True)
    return out


def fig_score_curve(rows, out: Path):
    xs = list(range(1, len(rows) + 1))
    ys = [r["score"] for r in rows]
    fig, ax = plt.subplots(figsize=(7.0, 3.2), dpi=300)
    ax.fill_between(xs, ys, 4.9, color=NAVY, alpha=0.06, zorder=1)
    ax.plot(xs, ys, color=NAVY, lw=1.5, zorder=2)
    ax.axhline(6.0, color=GOLD, lw=1.0, ls=(0, (4, 3)), zorder=3)
    ax.text(len(rows) * 0.62, 6.10, "入选线 6.00", color=GOLD, fontsize=8, ha="left")

    picked = [(i + 1, r) for i, r in enumerate(rows) if r["selected"]]
    ax.scatter([i for i, _ in picked], [r["score"] for _, r in picked],
               s=42, color=GOLD, edgecolor="white", lw=0.9, zorder=6)
    top = max(ys)
    for k, (i, r) in enumerate(picked):
        ax.annotate(f"{short_name(r['title'])} {r['score']:.2f}", xy=(i, r["score"]),
                    xytext=(11.5, top + 0.16 - 0.30 * k), textcoords="data",
                    fontsize=7.4, color=NAVY, va="center",
                    arrowprops=dict(arrowstyle="-", color=LIGHT, lw=0.7,
                                    shrinkA=2, shrinkB=3))
    ax.set_xlabel("候选排序（综合分降序，共 46 篇）", fontsize=8, color=GREY)
    ax.set_ylabel("综合分", fontsize=8, color=GREY)
    ax.set_xlim(0.4, len(rows) + 0.6)
    ax.set_ylim(min(ys) - 0.2, max(ys) + 0.32)
    ax.tick_params(colors=GREY, labelsize=7)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color(LIGHT)
    ax.grid(axis="y", color=LIGHT, lw=0.5)
    ax.set_axisbelow(True)
    fig.tight_layout(pad=0.3)
    fig.savefig(out, dpi=300)
    plt.close(fig)


def fig_funnel(out: Path):
    steps = [
        ("尝试取全文", 414, "解析失败 60"),
        ("解析成功", 354, "标题不符 25"),
        ("认文档通过", 329, "有全文无语境 81"),
        ("定位到语境", 248, ""),
        ("支持单元", 242, ""),
    ]
    fig, ax = plt.subplots(figsize=(6.6, 3.2), dpi=300)
    maxv = steps[0][1]
    for idx, (label, val, drop) in enumerate(steps):
        y = len(steps) - 1 - idx
        w = val / maxv
        left = (1 - w) / 2
        ax.barh(y, w, left=left, height=0.66, color=GOLD if idx == len(steps) - 1 else NAVY,
                alpha=0.95 if idx == len(steps) - 1 else 0.85)
        ax.text(0.5, y, str(val), va="center", ha="center", fontsize=9.6,
                color="white", fontweight="bold")
        ax.text(0.0, y, label, va="center", ha="right", fontsize=8.2, color="#262626")
        if drop:
            ax.text(1.02, y, drop, va="center", ha="left", fontsize=7.2, color=GREY)
    ax.set_xlim(-0.28, 1.42)
    ax.set_ylim(-0.6, len(steps) - 0.34)
    ax.axis("off")
    fig.tight_layout(pad=0.1)
    fig.savefig(out, dpi=300)
    plt.close(fig)


POSITIVE = {"method_adopt", "method_extend", "result_positive"}


def fig_composition(run: Path, out: Path):
    reps = json.load(open(run / "representatives.json", encoding="utf-8"))
    ev = json.load(open(run / "evidence.json", encoding="utf-8"))

    meta = {}
    order = []
    for r in reps:
        pid = r["paper"]["paper_id"]
        name = short_name(r["paper"]["title"])
        meta[pid] = name
        order.append(pid)

    buckets = defaultdict(Counter)
    for e in ev:
        pid = e["target_paper_id"]
        cat = e["category"]
        key = "positive" if cat in POSITIVE else cat
        buckets[pid][key] += 1

    fig, ax = plt.subplots(figsize=(7.0, 2.9), dpi=300)
    rows = list(reversed(order))
    pos_by_pid = {}
    for yi, pid in enumerate(rows):
        left = 0
        total = sum(buckets[pid].values())
        for key, label, color in BUCKETS:
            val = buckets[pid].get(key, 0)
            if not val:
                continue
            ax.barh(yi, val / total, left=left / total, height=0.52, color=color,
                    edgecolor="white", lw=0.8)
            if val / total > 0.075:
                ax.text((left + val / 2) / total, yi, str(val), ha="center", va="center",
                        fontsize=7.6, color="white" if key in ("positive", "negative") else "#262626")
            if key == "positive" and val:
                pos_by_pid[pid] = ((left + val / 2) / total, yi, val)
            left += val
        ax.text(1.015, yi, f"{total}", va="center", fontsize=8.2, color=GREY)
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([meta[p] for p in rows], fontsize=8.6, color="#262626")
    ax.set_xlim(0, 1.09)
    ax.set_xticks([])
    ax.spines[:].set_visible(False)
    ax.tick_params(axis="y", length=0)

    lg = order[0]
    if lg in pos_by_pid:
        x, y, val = pos_by_pid[lg]
        ax.annotate(f"方法采用 {val}", xy=(x, y + 0.30), xytext=(x - 0.16, y + 0.86),
                    fontsize=7.4, color=NAVY, ha="left",
                    arrowprops=dict(arrowstyle="->", color=NAVY, lw=0.7,
                                    shrinkA=1, shrinkB=1))

    handles = [plt.Rectangle((0, 0), 1, 1, color=c) for _, _, c in BUCKETS]
    ax.legend(handles, [l for _, l, _ in BUCKETS], loc="upper center",
              bbox_to_anchor=(0.46, -0.06), ncol=6, frameon=False, fontsize=7.4,
              handlelength=0.9, handleheight=0.9, columnspacing=1.0)
    fig.tight_layout(pad=0.2)
    fig.savefig(out, dpi=300)
    plt.close(fig)


def build(run: Path, out_dir: Path):
    out_dir.mkdir(parents=True, exist_ok=True)
    fig_score_curve(read_ranking(run), out_dir / "fig_score_curve.png")
    fig_funnel(out_dir / "fig_funnel.png")
    fig_composition(run, out_dir / "fig_composition.png")
    print("figs ok ->", out_dir)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    build(Path(args.run), Path(args.out_dir))


if __name__ == "__main__":
    main()
