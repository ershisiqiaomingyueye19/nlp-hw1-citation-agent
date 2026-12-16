"""交互式看板：代表作总览 / 引用者关系图谱 / 引用语境一键溯源 / 生态与评测。

产物是单文件 HTML，不依赖 CDN，离线也能打开；布局在服务端算好，前端只做筛选、缩放与悬停。
口径与实现细节写在 README / docs/methodology.md，页面只讲"这是什么、能点哪里"。
"""

from __future__ import annotations

import html
import math
from datetime import date

CATEGORY_LABEL = {
    "method_adopt": "方法采用",
    "method_extend": "方法扩展",
    "result_positive": "正面评价",
    "data_reuse": "数据复用",
    "comparison": "对比",
    "background": "背景提及",
    "negative": "负向/局限",
    "unclear": "未能判定",
}
CATEGORY_COLOR = {
    "method_adopt": "#1a7f37",
    "method_extend": "#2da44e",
    "result_positive": "#0969da",
    "data_reuse": "#8250df",
    "comparison": "#bf8700",
    "background": "#8c959f",
    "negative": "#cf222e",
    "unclear": "#6e7781",
}


def _e(value: object) -> str:
    return html.escape(str(value or ""))


def _card(label: str, value: str, hint: str = "", tone: str = "blue") -> str:
    return (
        f'<div class="kpi tone-{_e(tone)}"><div class="kpi-label">{_e(label)}</div>'
        f'<div class="kpi-value">{_e(value)}</div>'
        f'<div class="kpi-hint">{_e(hint)}</div></div>'
    )


def _component_bars(components: dict) -> str:
    """打分分项画成横向条形：权重是常数，条长按各项绝对值归一到最大项，正负用颜色区分。"""
    if not components:
        return ""
    values = {str(k): float(v or 0) for k, v in components.items()}
    peak = max((abs(v) for v in values.values()), default=0) or 1
    rows = ['<div class="bars">']
    for name, value in sorted(values.items(), key=lambda kv: -abs(kv[1])):
        width = abs(value) / peak * 100
        tone = "pos" if value >= 0 else "neg"
        rows.append(
            f'<div class="bar-row"><span class="bar-name">{_e(name)}</span>'
            f'<span class="bar-track"><i class="{tone}" style="width:{width:.1f}%"></i></span>'
            f'<span class="bar-val">{value:+.2f}</span></div>'
        )
    rows.append("</div>")
    return "".join(rows)


def _rep_cards(representatives) -> str:
    cards = []
    for item in representatives:
        if not item.selected:
            continue
        paper = item.paper
        cards.append(
            f"""<article class="rep" data-rep="{_e(paper.paper_id)}">
  <header><span class="badge">{_e(paper.year)}</span><h3>{_e(paper.title)}</h3></header>
  <div class="rep-metrics">
    <div><b>{paper.citation_count}</b><span>被引</span></div>
    <div><b>{item.score:.2f}</b><span>得分</span></div>
    <div><b>{item.stability:.2f}</b><span>稳定性</span></div>
  </div>
  {_component_bars(item.components)}
</article>"""
        )
    return "\n".join(cards)


def _short_title(title: str, limit: int = 22) -> str:
    head = (title or "").split(":")[0].strip() or (title or "")
    return head if len(head) <= limit else head[: limit - 1] + "…"


def _author_short(authors) -> str:
    """作者串取第一作者姓 + 等；接口给的是 "Given Family" 或单串姓名。"""
    names = [a for a in (authors or []) if a]
    if not names:
        return ""
    first = names[0].replace(",", " ").split()
    surname = first[-1] if first else names[0]
    return surname + (" 等" if len(names) > 1 else "")


def _graph(representatives, evidence, sources=None) -> str:
    """代表作在内环、施引文献在外环。每个节点都带可读标签与完整元数据。"""
    reps = [r for r in representatives if r.selected]
    if not reps:
        return "<p class='muted'>本轮没有入选代表作，无法绘图。</p>"
    meta = {s.source_id: s for s in (sources or [])}
    width, height = 980, 720
    cx, cy = width / 2, height / 2
    by_target: dict[str, list] = {r.paper.paper_id: [] for r in reps}
    seen: set[tuple[str, str]] = set()
    for item in evidence:
        key = (item.target_paper_id, item.source_id)
        if key in seen:
            continue
        seen.add(key)
        by_target.setdefault(item.target_paper_id, []).append(item)

    def weight(ev) -> tuple:
        identity = ev.identity or {}
        return (
            2 if identity.get("titles") else 0,
            1 if (meta.get(ev.source_id) and meta[ev.source_id].s2_influential) else 0,
            int(identity.get("h_index") or 0),
            ev.category in {"method_adopt", "method_extend", "result_positive", "negative"},
        )

    n = len(reps)
    span = 2 * math.pi / max(1, n)
    rep_r = 104 if n > 1 else 0
    parts = [
        f'<svg id="graph-svg" viewBox="0 0 {width} {height}" class="graph" role="img" '
        'aria-label="代表作与施引文献关系图">',
        "<defs><pattern id='dots' width='26' height='26' patternUnits='userSpaceOnUse'>"
        "<circle cx='1.4' cy='1.4' r='1.4' fill='#dfe5ec'/></pattern></defs>",
        f'<rect width="{width}" height="{height}" fill="url(#dots)" opacity="0.55"/>',
        '<g id="gviewport">',
    ]
    if n > 1:
        parts.append(
            f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rep_r}" fill="none" stroke="#cfd8e3" '
            'stroke-dasharray="4 6" stroke-width="1"/>'
        )
    labels: list[tuple[float, float, str, str, float, float, str]] = []
    cat_count = {cat: 0 for cat in CATEGORY_LABEL}
    for index, item in enumerate(reps):
        paper = item.paper
        base = -math.pi / 2 + index * span if n > 1 else -math.pi / 2
        rx = cx + rep_r * math.cos(base) if n > 1 else cx
        ry = cy + rep_r * math.sin(base) if n > 1 else cy
        items = sorted(by_target.get(paper.paper_id, []), key=weight, reverse=True)
        parts.append(
            f'<circle class="rep-halo" cx="{rx:.1f}" cy="{ry:.1f}" r="52" fill="#0b4f9e" opacity="0.06"/>'
        )
        for k, ev in enumerate(items):
            extra = 0 if len(items) == 1 else (k / (len(items) - 1) - 0.5)
            angle = base + extra * span * 0.92
            hot_title = bool((ev.identity or {}).get("titles"))
            src = meta.get(ev.source_id)
            influential = bool(src and src.s2_influential)
            frac = 0.5 if len(items) == 1 else k / (len(items) - 1)
            radius = 168 + 118 * math.sqrt(frac) + (11 if hot_title else 0) + (5 if influential else 0)
            x, y = rx + radius * math.cos(angle), ry + radius * math.sin(angle)
            color = CATEGORY_COLOR.get(ev.category, "#8c959f")
            cat_count[ev.category] = cat_count.get(ev.category, 0) + 1
            node_r = 5.4 + (2.6 if hot_title else 0) + (1.6 if influential else 0)
            href = ev.link or (src.url if src else "")
            authors_full = ", ".join((src.authors or [])[:3]) if src else ""
            if src and len(src.authors or []) > 3:
                authors_full += " 等"
            titles = ", ".join(ev.identity.get("titles") or [])
            short_authors = _author_short(src.authors if src else [])
            year = str(src.year) if (src and src.year) else ""
            quote = (ev.context or ev.quote or "").replace("\n", " ").strip()
            parts.append(
                f'<line x1="{rx:.1f}" y1="{ry:.1f}" x2="{x:.1f}" y2="{y:.1f}" '
                f'stroke="{color}" stroke-opacity="{0.5 if hot_title else 0.22}" '
                f'stroke-width="{2.2 if hot_title else 1}"/>'
            )
            parts.append(
                f'<g class="gnode" data-src="{_e(ev.source_id)}" data-cat="{_e(ev.category)}" '
                f'data-rep="{_e(paper.paper_id)}" data-title="{_e(src.title if src else ev.source_id)}" '
                f'data-year="{_e(year)}" data-venue="{_e(src.venue if src else "")}" '
                f'data-authors="{_e(authors_full)}" data-titles="{_e(titles)}" '
                f'data-h="{_e((ev.identity or {}).get("h_index") or "")}" '
                f'data-quote="{_e(quote[:280])}" data-link="{_e(href)}" '
                f'data-label="{_e(CATEGORY_LABEL.get(ev.category, ev.category))}" tabindex="0">'
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{node_r:.1f}" fill="{color}" '
                f'stroke="#fff" stroke-width="{2 if hot_title else 1.2}"/>'
                f"</g>"
            )
            text = " ".join(b for b in (short_authors, year) if b) or _short_title(
                src.title if src else ev.source_id, 14
            )
            labels.append((y, x, ("start" if math.cos(angle) >= 0 else "end"), text, x, y, color))
        parts.append(
            f'<g class="rep-node" data-rep="{_e(paper.paper_id)}" tabindex="0">'
            f'<circle cx="{rx:.1f}" cy="{ry:.1f}" r="36" fill="#0b4f9e" opacity="0.93"/>'
            f'<text x="{rx:.1f}" y="{ry - 3:.1f}" text-anchor="middle" fill="#fff" '
            f'font-size="11" font-weight="700">{_e(_short_title(paper.title, 13))}</text>'
            f'<text x="{rx:.1f}" y="{ry + 13:.1f}" text-anchor="middle" fill="#c9dcff" '
            f'font-size="9.5">{paper.citation_count} 被引 · {paper.year}</text>'
            f"</g>"
        )
    # 标签放到左右两侧的固定栏位：按节点纵坐标排序后等距排布，避免压住图形
    for side, lanchor in ((0, "start"), (1, "end")):
        column = sorted([lb for lb in labels if (lb[2] == "start") == (side == 0)], key=lambda lb: lb[0])
        if not column:
            continue
        gap = (height - 108) / max(1, len(column) - 1) if len(column) > 1 else 0
        gap = min(24.0, gap)
        total = gap * (len(column) - 1)
        top = 54 + (height - 108 - total) / 2
        text_x = 16 if side == 0 else width - 16
        text_anchor = "start" if side == 0 else "end"
        for i, (_y0, _lx, _lanchor, text, nx, ny, _color) in enumerate(column):
            ty = top + i * gap
            edge_x = 104 if side == 0 else width - 104
            parts.append(
                f'<path d="M{nx:.1f} {ny:.1f} L{edge_x:.1f} {ty - 3.5:.1f} L{text_x + (10 if side == 0 else -10):.1f} {ty - 3.5:.1f}" '
                f'fill="none" stroke="#d5dde7" stroke-width="0.7" opacity="0.75"/>'
            )
            parts.append(
                f'<text class="nlabel" x="{text_x}" y="{ty:.1f}" text-anchor="{text_anchor}" '
                f'font-size="13" fill="#33404f">{_e(text)}</text>'
            )
    parts.append("</g></svg>")
    legend = "".join(
        f'<button class="chip legend-chip" type="button" data-cat="{cat}">'
        f'<i style="background:{color}"></i>{_e(CATEGORY_LABEL[cat])}'
        f'<b>{cat_count.get(cat, 0)}</b></button>'
        for cat, color in CATEGORY_COLOR.items()
    )
    total = sum(len(v) for v in by_target.values())
    ranked: dict[str, dict] = {}
    for item in evidence:
        src = meta.get(item.source_id)
        slot = ranked.setdefault(
            item.source_id,
            {
                "title": (src.title if src else item.source_id),
                "year": (src.year if src else ""),
                "venue": (src.venue if src else ""),
                "cat": item.category,
                "h": int((item.identity or {}).get("h_index") or 0),
                "titles": (item.identity or {}).get("titles") or [],
                "influential": bool(src and src.s2_influential),
                "count": 0,
            },
        )
        slot["count"] += 1
    top = sorted(
        ranked.items(),
        key=lambda kv: (
            len(kv[1]["titles"]) > 0,
            kv[1]["influential"],
            kv[1]["h"],
            kv[1]["count"],
        ),
        reverse=True,
    )[:10]
    rows = []
    for rank, (sid, info) in enumerate(top, 1):
        color = CATEGORY_COLOR.get(info["cat"], "#8c959f")
        marks = []
        if info["titles"]:
            marks.append("已核验头衔")
        if info["influential"]:
            marks.append("S2 具影响力")
        venue = _short_title(info["venue"], 34) if info["venue"] else ""
        bits = [b for b in (str(info["year"]), venue) if b]
        detail = " · ".join(bits + ([f"h-index {info['h']}"] if info["h"] else []))
        rows.append(
            f'<button class="gl-item" type="button" data-src="{_e(sid)}" '
            f'data-title="{_e(info["title"])}">'
            f'<span class="gl-rank">{rank}</span>'
            f'<span class="gl-body"><span class="gl-title">{_e(_short_title(info["title"], 34))}</span>'
            f'<span class="gl-meta"><i style="background:{color}"></i>'
            f'{_e(CATEGORY_LABEL.get(info["cat"], info["cat"]))}'
            f'{" · " + _e(detail) if detail else ""}'
            f'{" · " + _e(" / ".join(marks)) if marks else ""}</span></span>'
            "</button>"
        )
    sidebar = (
        '<aside class="graph-side"><div class="side-head">高影响力引用者'
        '<span>按已核验头衔、S2 影响力、h-index 排序</span></div>'
        f'<div class="gl">{("".join(rows)) or "<p class=muted>本轮没有可排序的施引来源。</p>"}</div>'
        '<p class="side-foot">点任一条，只看它名下的证据。</p></aside>'
    )
    toolbar = (
        '<div class="gtools">'
        '<button class="gbtn" type="button" data-graph="reset">重置视图</button>'
        '<button class="gbtn" type="button" data-graph="labels">显示/隐藏标签</button>'
        f'<span class="gmuted">{total} 篇已取得引用语境'
        f'{f" / 共 {len(sources)} 篇施引来源" if sources else ""} · 悬停看标题、作者与短引</span>'
        "</div>"
    )
    return (
        '<div class="graph-panel">'
        f'<div class="graph-main"><div class="graph-wrap">{toolbar}{"".join(parts)}'
        f'<div id="gtip" class="gtip" hidden></div></div>'
        f'<div class="legend" role="group" aria-label="按引用性质筛选">{legend}'
        '<span class="legend-tip">点图例只看某一类</span></div></div>'
        f'{sidebar}</div>'
    )


def _evidence_cards(representatives, evidence, sources) -> str:
    titles = {r.paper.paper_id: r.paper.title.split(":")[0] for r in representatives}
    source_titles = {s.source_id: s.title for s in sources}
    rows = []
    for item in evidence:
        color = CATEGORY_COLOR.get(item.category, "#8c959f")
        context = item.context or item.quote
        # 语境高亮：把已核验的短引包进 <mark>，其余按原文输出
        if item.quote and item.quote in context:
            before, _, after = context.partition(item.quote)
            body = f"{_e(before)}<mark>{_e(item.quote)}</mark>{_e(after)}"
        else:
            body = _e(context)
        link = item.link or ""
        link_html = f'<a href="{_e(link)}" target="_blank" rel="noreferrer">溯源到原文</a>' if link else ""
        rows.append(
            f"""<article class="ev" id="ev-{_e(item.evidence_id)}" data-rep="{_e(item.target_paper_id)}"
  data-cat="{_e(item.category)}" data-src="{_e(item.source_id)}" style="--c:{color}">
  <div class="ev-head">
    <span class="chip cat" style="--c:{color}">{_e(CATEGORY_LABEL.get(item.category, item.category))}</span>
    <span class="ev-rep">{_e(titles.get(item.target_paper_id, ""))}</span>
    <span class="ev-id">{_e(item.evidence_id)}</span>
  </div>
  <blockquote>{body}</blockquote>
  <div class="ev-meta">
    <span class="ev-src">{_e(source_titles.get(item.source_id, item.source_id))}</span>
    <span>{_e(item.location.get("section") or "")}</span>
    <span>{_e(item.verification_source)}</span>
    <span>{_e(", ".join(item.identity.get("titles") or [])) or "头衔未核验"}</span>
    {_eminence_chip(item)}
    {link_html}
  </div>
</article>"""
        )
    return "\n".join(rows) or "<p class='muted'>本轮没有可展示的证据条目。</p>"


def _eminence_chip(item) -> str:
    """高被引计量单独标注：它不是头衔，不能与 Fellow/院士混在一栏。"""
    identity = item.identity or {}
    h_index = int(identity.get("h_index") or 0)
    if h_index < 40 or identity.get("confidence") not in {"high", "medium"}:
        return ""
    return (
        f'<span class="chip eminence">高被引 h-index {h_index}'
        f'（{_e(identity.get("metric_source") or "S2")}）</span>'
    )


def _snippet_leads_block(leads: list[dict]) -> str:
    """未取得正文但有 S2 引用片段的来源：明确标注"不计证"，只作线索。"""
    if not leads:
        return "<p class='muted'>本轮没有仅片段、未读正文的来源。</p>"
    rows = ["<table class='table'><thead><tr><th>施引文献</th><th>年份</th><th>S2 意图</th>"
            "<th>引用片段（未读正文，不计证）</th><th>失败原因</th></tr></thead><tbody>"]
    for lead in leads[:80]:
        snippets = "".join(f"<div class='snippet'>{_e(text)}</div>" for text in lead.get("snippets") or [])
        rows.append(
            f"<tr><td><a href='{_e(lead.get('url'))}' target='_blank' rel='noreferrer'>{_e(lead.get('title'))}</a></td>"
            f"<td>{_e(lead.get('year'))}</td><td>{_e('、'.join(lead.get('intents') or []) or '—')}</td>"
            f"<td>{snippets or '<span class=muted>—</span>'}</td>"
            f"<td><code>{_e(', '.join(lead.get('reason_codes') or []))}</code></td></tr>"
        )
    rows.append("</tbody></table>")
    return "".join(rows)


def _ecosystem_block(ecosystem: dict) -> str:
    if not ecosystem:
        return "<p class='muted'>本轮未采集论文之外的影响力。</p>"
    out = ["<table class='table'><thead><tr><th>代表作</th><th>检索词</th><th>GitHub 仓库</th>"
           "<th>前列累计星标</th><th>模型/数据集</th></tr></thead><tbody>"]
    for rep in ecosystem.get("representatives", []):
        gh = rep.get("github") or {}
        host = rep.get("hosting") or {}
        repo_cell = (
            f"{gh.get('total_count', 0)} 个"
            if gh.get("status") == "ok"
            else f"<span class='muted'>{_e(gh.get('reason') or '不可用')}</span>"
        )
        stars = f"★ {gh.get('stars', 0)}" if gh.get("status") == "ok" else "—"
        if host.get("status") == "ok":
            models = host.get("models") or []
            datasets = host.get("datasets") or []
            if models or datasets:
                host_cell = f"模型 {len(models)} / 数据集 {len(datasets)}"
            else:
                host_cell = "<span class='muted'>0（该关键词下无托管）</span>"
        else:
            host_cell = f"<span class='muted'>{_e(host.get('reason') or '不可用')}</span>"
        out.append(
            f"<tr><td>{_e(rep.get('title'))}</td><td><code>{_e(rep.get('keyword'))}</code></td>"
            f"<td>{repo_cell}</td><td>{stars}</td><td>{host_cell}</td></tr>"
        )
    out.append("</tbody></table>")
    tops = [
        repo
        for rep in ecosystem.get("representatives", [])
        for repo in (rep.get("github") or {}).get("top", [])[:3]
    ]
    if tops:
        out.append("<h4>代表性开源项目（按星标）</h4><ul class='repos'>")
        for repo in sorted(tops, key=lambda r: -r.get("stars", 0))[:6]:
            out.append(
                f'<li><a href="{_e(repo["url"])}" target="_blank" rel="noreferrer">{_e(repo["name"])}</a>'
                f' <span class="muted">★{repo["stars"]} · 最近推送 {_e(repo["pushed_at"])}</span></li>'
            )
        out.append("</ul>")
    industry = ecosystem.get("industry") or {}
    if industry.get("share") is not None:
        out.append(
            f"<p class='footnote'>产业界引用：有机构信息的来源 {industry['sources_with_affiliation']} 条，"
            f"其中 {industry['industry_sources']} 条来自公司（{industry['share']:.0%}）。</p>"
        )
    return "\n".join(out)


def _eval_block(eval_results) -> str:
    if not eval_results:
        return "<p class='muted'>未加载评测报告。</p>"
    first = eval_results[0] if isinstance(eval_results, list) else eval_results
    rows = [
        ("macro-F1", f"{first.get('macro_f1', 0):.3f}"),
        ("95% 区间", "–".join(f"{v:.3f}" for v in (first.get("macro_f1_ci95") or [])) or "—"),
        ("短引忠实度", f"{first.get('quote_fidelity'):.0%}" if first.get("quote_fidelity") is not None else "—"),
        ("标注条数", str(first.get("n", "—"))),
    ]
    cells = "".join(f"<div class='kpi small'><div class='kpi-label'>{_e(k)}</div>"
                    f"<div class='kpi-value'>{_e(v)}</div></div>" for k, v in rows)
    dim_names = {"object": "研究对象", "function": "引用功能", "stance": "立场倾向"}
    labels = first.get("label_accuracy") or {}
    bars = "".join(
        f"<div class='bar'><span>{_e(dim_names.get(dim, dim))}</span>"
        f"<div class='bar-track'><i style='width:{float(value) * 100:.0f}%'></i></div>"
        f"<b>{float(value):.0%}</b></div>"
        for dim, value in labels.items()
    )
    per_class = first.get("per_class") or []
    table = ""
    if per_class:
        def cell(row, key):
            # 该类别没有标注样本时不是"判错"，只是没测到，显示为 —
            if int(row.get("support") or 0) == 0:
                return "<span class='muted'>—</span>"
            return f"{float(row.get(key) or 0):.2f}"

        body = "".join(
            f"<tr><td>{_e(CATEGORY_LABEL.get(row.get('label'), row.get('label')))}</td>"
            f"<td>{cell(row, 'precision')}</td>"
            f"<td>{cell(row, 'recall')}</td>"
            f"<td><b>{cell(row, 'f1')}</b></td>"
            f"<td>{int(row.get('support') or 0)}</td></tr>"
            for row in per_class
        )
        table = (
            "<table class='table eval-table'><thead><tr><th>引用性质</th><th>精确率</th>"
            "<th>召回率</th><th>F1</th><th>标注条数</th></tr></thead><tbody>"
            f"{body}</tbody></table>"
        )
    mode = "模型判定" if first.get("mode") == "llm" else "关键词基线"
    return (
        f"<p class='eval-tag'><span class='pill'>{_e(mode)}</span>八类引用性质的判定结果，"
        "混淆矩阵与逐条错误见报告</p>"
        f"<div class='kpis kpis-4'>{cells}</div>"
        f"<div class='eval-dims'>{bars}</div>"
        f"{table}"
        "<p class='footnote'>评测集是 <b>"
        f"{_e(first.get('n', '—'))} 条来自真实论文正文的人工标注语境</b>；八类样本量不均，"
        "宏 F1 的区间较宽，个别类别仅 1–2 条，单看某一类不足以说明整体水平。</p>"
    )


CSS = """
:root{
  --ink:#1f2328; --muted:#6b7480; --line:#e3e8ef; --line-strong:#d3dae5;
  --bg:#f7f9fc; --blue:#0b4f9e; --blue-soft:#eaf1fb;
  --font:"Inter","Segoe UI","Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans SC",system-ui,sans-serif;
  --mono:"JetBrains Mono","Cascadia Mono","Consolas","SFMono-Regular",monospace;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;font-family:var(--font);font-size:14px;line-height:1.65;color:var(--ink);background:#fff;
  -webkit-font-smoothing:antialiased;font-feature-settings:"tnum" 0}
a{color:var(--blue)}
header.top{padding:26px 32px 20px;background:linear-gradient(135deg,#eef4ff 0%,#fbfdff 55%,#fff 100%);
  border-bottom:1px solid var(--line)}
.top-inner{max-width:1180px;margin:0 auto}
.kicker{font-size:12px;letter-spacing:.14em;text-transform:uppercase;color:#5a6b83;font-weight:600}
h1{margin:6px 0 8px;font-size:26px;line-height:1.35;letter-spacing:-.01em}
.sub{color:var(--muted);font-size:13px}
.sub .sep{margin:0 8px;color:#c3ccd8}
.meta-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}
.pill{display:inline-flex;align-items:center;gap:6px;background:#fff;border:1px solid var(--line);
  border-radius:999px;padding:3px 10px;font-size:12px;color:#425466}
main{padding:6px 32px 64px;max-width:1180px;margin:0 auto}
section{margin:34px 0}
.sec-head{display:flex;align-items:baseline;gap:10px;margin:0 0 14px}
.sec-head h2{display:flex;align-items:center;gap:9px}
.sec-head h2::before{content:"";width:3px;height:15px;border-radius:2px;background:var(--blue)}
h2{font-size:18px;margin:0;letter-spacing:-.01em}
.sec-head .hint{font-size:12.5px;color:var(--muted)}
h3{font-size:15px;margin:0;line-height:1.45}
h4{font-size:14px;margin:16px 0 8px}
.kpis{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));gap:10px}
.kpi{border:1px solid var(--line);border-radius:12px;padding:12px 13px;background:#fff;
  box-shadow:0 1px 2px rgba(16,24,40,.03)}
.kpi-label{font-size:12px;color:var(--muted);white-space:nowrap}
.kpi-value{font-size:22px;font-weight:700;margin-top:3px;letter-spacing:-.02em;
  font-variant-numeric:tabular-nums}
.kpi-hint{font-size:11.5px;color:#8a94a3;margin-top:2px}
.kpi.small .kpi-value{font-size:19px}
.kpi.tone-blue{border-top:3px solid #0b4f9e}
.kpi.tone-green{border-top:3px solid #1a7f37}
.kpi.tone-purple{border-top:3px solid #8250df}
.kpi.tone-amber{border-top:3px solid #bf8700}
.kpi.tone-gray{border-top:3px solid #8c959f}
.warn{border:1px solid #f0c36d;background:#fffaf0;border-radius:12px;padding:14px 16px;margin-bottom:16px}
.warn h2{color:#8a5a00}
.warn p{margin:8px 0 0;font-size:13px;color:#6b4b0a;line-height:1.7}
.reps{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.rep{border:1px solid var(--line);border-radius:14px;padding:16px 18px;background:#fff;
  box-shadow:0 1px 3px rgba(16,24,40,.04);transition:box-shadow .18s,transform .18s}
.rep:hover{box-shadow:0 6px 20px rgba(16,24,40,.08);transform:translateY(-1px)}
.rep header{display:flex;gap:9px;align-items:flex-start}
.rep h3{font-size:14.5px;font-weight:650}
.badge{background:var(--blue-soft);color:var(--blue);border-radius:7px;padding:2px 7px;font-size:12px;
  font-weight:600;white-space:nowrap}
.rep-metrics{display:flex;gap:22px;margin:14px 0 6px}
.rep-metrics b{display:block;font-size:21px;font-weight:700;font-variant-numeric:tabular-nums}
.rep-metrics span{font-size:11.5px;color:var(--muted)}
.bars{display:grid;gap:5px;margin-top:8px}
.bar-row{display:grid;grid-template-columns:92px 1fr 54px;align-items:center;gap:8px;font-size:11.5px;
  color:var(--muted)}
.bar-name{text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar-track{height:6px;background:#eef1f6;border-radius:4px;overflow:hidden}
.bar-track i{display:block;height:100%;border-radius:4px}
.bar-track i.pos{background:#1a7f37}
.bar-track i.neg{background:#cf222e}
.bar-val{font-variant-numeric:tabular-nums;color:var(--ink);font-family:var(--mono);font-size:11px}
.graph-wrap{position:relative;border:1px solid var(--line);border-radius:14px;background:#fff;
  padding:8px 8px 0;box-shadow:0 1px 3px rgba(16,24,40,.04)}
.graph{width:100%;height:auto;border-radius:10px;cursor:grab;touch-action:none}
.graph.dragging{cursor:grabbing}
.graph.hide-labels .nlabel{display:none}
.nlabel{paint-order:stroke;stroke:#fff;stroke-width:3px;stroke-linejoin:round;pointer-events:none}
.gnode{cursor:pointer;outline:none}
.graph-panel{display:grid;grid-template-columns:minmax(0,1fr) 268px;gap:14px;align-items:start}
.graph-main{min-width:0}
.graph-side{border:1px solid var(--line);border-radius:12px;background:#fff;padding:12px 12px 10px;
  box-shadow:0 1px 2px rgba(16,24,40,.04)}
.side-head{font-size:12.5px;font-weight:700;color:#1f2b3d}
.side-head span{display:block;font-weight:400;font-size:11.5px;color:var(--muted);margin-top:2px}
.gl{display:grid;gap:2px;margin-top:10px;max-height:430px;overflow:auto}
.gl-item{display:grid;grid-template-columns:18px minmax(0,1fr);gap:7px;align-items:start;width:100%;
  text-align:left;background:none;border:none;border-radius:8px;padding:6px 6px;cursor:pointer;font:inherit}
.gl-item:hover{background:var(--blue-soft)}
.gl-item.on{background:#e8f0fe;box-shadow:inset 2px 0 0 var(--blue)}
.gl-rank{font-size:11px;color:#94a3b8;font-variant-numeric:tabular-nums;padding-top:2px}
.gl-body{min-width:0}
.gl-title{display:block;font-size:12.3px;color:#1f2b3d;line-height:1.45}
.gl-meta{display:block;font-size:11px;color:var(--muted);margin-top:2px;line-height:1.4}
.gl-meta i{display:inline-block;width:6px;height:6px;border-radius:50%;margin-right:5px;vertical-align:.5px}
.side-foot{margin:8px 0 0;font-size:11px;color:#94a3b8}
@media (max-width:1080px){
  .graph-panel{grid-template-columns:1fr}
  .gl{max-height:none}
}
.gnode:hover circle,.gnode:focus circle{stroke:#0b4f9e;stroke-width:3}
.gnode.dim{opacity:.16}
.rep-node{cursor:pointer}
.rep-node:hover circle{fill:#063a75}
.gtools{display:flex;flex-wrap:wrap;gap:8px;align-items:center;padding:6px 8px 8px}
.gbtn{padding:5px 11px;border:1px solid var(--line-strong);border-radius:8px;background:#fff;
  font-size:12.5px;cursor:pointer;color:#37424f;font-family:inherit}
.gbtn:hover{border-color:var(--blue);color:var(--blue);background:#fbfdff}
.gmuted{font-size:12px;color:#8a94a3;margin-left:auto}
.gtip{position:fixed;z-index:50;max-width:340px;background:#101828;color:#f4f7fb;border-radius:10px;
  padding:10px 12px;font-size:12.5px;line-height:1.55;box-shadow:0 10px 30px rgba(16,24,40,.28);
  pointer-events:none}
.gtip b{display:block;font-size:13px;margin-bottom:4px;font-weight:600}
.gtip .row{color:#c6d0dd}
.gtip .quote{margin-top:8px;padding:7px 9px;border-radius:8px;background:rgba(255,255,255,.09);
  color:#e7edf6;font-size:12px;line-height:1.6;max-height:118px;overflow:hidden}
.gtip .tag{display:inline-block;border-radius:5px;padding:0 6px;font-size:11px;margin-right:6px;
  background:rgba(255,255,255,.14)}
.legend{display:flex;flex-wrap:wrap;gap:7px;font-size:12px;color:var(--muted);margin-top:10px;
  align-items:center}
.legend-chip{font:inherit;cursor:pointer;background:#fff;transition:border-color .15s,background .15s}
.legend-chip b{font-weight:600;color:#8a94a3;font-variant-numeric:tabular-nums}
.legend-chip:hover{border-color:var(--blue);color:var(--blue)}
.legend-chip.on{border-color:var(--blue);background:var(--blue-soft);color:var(--blue);font-weight:600}
.legend-chip.on b{color:var(--blue)}
.legend-tip{font-size:11.5px;color:#9aa5b4}
.chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);
  border-radius:999px;padding:2px 9px;font-size:12px;background:#fff;color:#425466}
.chip i{width:9px;height:9px;border-radius:50%;display:inline-block}
.chip.cat{border-color:var(--c);color:var(--c);background:#fff}
.chip.eminence{border-color:#bf8700;color:#8a5a00;background:#fff8e6}
.filters{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px;align-items:center}
.filters input,.filters select{padding:7px 11px;border:1px solid var(--line-strong);border-radius:9px;
  font-size:13px;font-family:inherit;background:#fff;color:var(--ink)}
.filters input{min-width:260px}
.filters input:focus,.filters select:focus{outline:none;border-color:var(--blue);
  box-shadow:0 0 0 3px rgba(11,79,158,.12)}
.active-src{display:none;align-items:center;gap:8px;font-size:12.5px;color:#37424f;
  background:var(--blue-soft);border:1px solid #cddffa;border-radius:999px;padding:3px 10px}
.active-src.on{display:inline-flex}
.active-src button{border:none;background:none;color:var(--blue);cursor:pointer;font-size:14px;
  line-height:1;padding:0}
.ev{border:1px solid var(--line);border-left:4px solid var(--c,#d0d7de);border-radius:12px;
  padding:13px 16px;margin-bottom:12px;background:#fff}
.ev:hover{box-shadow:0 4px 14px rgba(16,24,40,.06)}
.ev.target{box-shadow:0 0 0 3px rgba(11,79,158,.14)}
.ev-head{display:flex;gap:10px;align-items:center;font-size:12px;color:var(--muted)}
.ev-id{margin-left:auto;font-weight:650;color:#5a6572;font-family:var(--mono);font-size:11.5px}
.ev-rep{color:var(--blue);font-weight:600}
.ev blockquote{margin:10px 0;padding:10px 13px;background:var(--bg);border-radius:9px;font-size:13.5px;
  line-height:1.75}
.ev mark{background:#fff1a8;padding:0 2px;border-radius:3px}
.ev-meta{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
.ev-meta a{color:var(--blue);text-decoration:none;font-weight:500}
.ev-src{color:#37424f;font-weight:500}
.table{width:100%;border-collapse:separate;border-spacing:0;font-size:12.8px;
  border:1px solid var(--line);border-radius:10px;overflow:hidden}
.table th,.table td{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left;vertical-align:top}
.table th{background:#f7f9fc;font-size:12px;color:#5a6572;font-weight:600;white-space:nowrap}
.table tr:last-child td{border-bottom:none}
.table tbody tr:hover{background:#fbfdff}
.snippet{color:#42505f;margin:2px 0;font-size:12px}
.repos{margin:8px 0 0;padding-left:18px;font-size:13px;line-height:1.9}
.repos a{text-decoration:none}
.muted{color:var(--muted);font-size:12.5px}
.footnote{color:#8a94a3;font-size:12px;line-height:1.7;margin:10px 0 0}
.bar{display:flex;align-items:center;gap:10px;margin:7px 0;font-size:12px}
.bar span{width:64px;color:var(--muted)}
.kpis-4{grid-template-columns:repeat(4,minmax(0,1fr))}
.eval-dims{margin:16px 0 14px;max-width:520px}
.eval-table{max-width:640px;margin-bottom:4px}
.clink{font-size:12.5px;color:var(--blue);text-decoration:none;margin-left:auto;align-self:center}
.clink:hover{text-decoration:underline}
.bar-track{flex:1;height:8px;background:#eef1f6;border-radius:999px;overflow:hidden}
.bar-track i{display:block;height:100%;background:#2da44e}
.bar b{font-variant-numeric:tabular-nums}
footer{padding:22px 32px 30px;border-top:1px solid var(--line);color:var(--muted);font-size:12.5px;
  background:#fbfcfe}
footer .foot-inner{max-width:1180px;margin:0 auto;display:flex;flex-wrap:wrap;gap:8px 18px}
.cache-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:12px;margin:10px 0}
.cache-card{border:1px solid var(--line);border-radius:11px;padding:11px 13px;font-size:12.5px;background:#fff}
.cache-card b{display:block;font-size:19px;margin:3px 0;font-variant-numeric:tabular-nums}
.cache-card code{display:block;color:#8a94a3;font-size:11px;word-break:break-all;margin-top:4px;
  font-family:var(--mono)}
.cbtn{padding:6px 12px;border:1px solid var(--line-strong);border-radius:9px;background:#fff;font-size:13px;
  cursor:pointer;font-family:inherit;color:#37424f}
.cbtn:hover{border-color:var(--blue);color:var(--blue);background:#fbfdff}
.cbtn:disabled{opacity:.5;cursor:not-allowed}
pre.cache-log{background:var(--bg);border:1px solid var(--line);border-radius:9px;padding:10px 12px;
  font-size:12.5px;line-height:1.7;white-space:pre-wrap;margin:10px 0 0;font-family:var(--font);
  color:#42505f;max-height:240px;overflow:auto}
#cache-log[hidden]{display:none}
@media (max-width:1180px){
  .kpis{grid-template-columns:repeat(4,minmax(0,1fr))}
}
@media (max-width:760px){
  .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
  header.top{padding:20px 18px 16px}
  main{padding:4px 18px 48px}
  h1{font-size:21px}
  .filters input{min-width:0;width:100%}
  .gmuted{margin-left:0;width:100%}
}
"""

JS = r"""
const q = document.getElementById('q');
const repSel = document.getElementById('rep');
const catSel = document.getElementById('cat');
const srcChip = document.getElementById('active-src');
const srcName = document.getElementById('active-src-name');
let activeSource = '';
function apply(){
  const text = (q.value || '').toLowerCase();
  document.querySelectorAll('.ev').forEach(el => {
    const okText = !text || el.textContent.toLowerCase().includes(text);
    const okRep = !repSel.value || el.dataset.rep === repSel.value;
    const okCat = !catSel.value || el.dataset.cat === catSel.value;
    const okSrc = !activeSource || el.dataset.src === activeSource;
    el.style.display = (okText && okRep && okCat && okSrc) ? '' : 'none';
  });
  document.querySelectorAll('.gnode').forEach(n => {
    const okCat = !catSel.value || n.dataset.cat === catSel.value;
    const okRep = !repSel.value || n.dataset.rep === repSel.value;
    const okSrc = !activeSource || n.dataset.src === activeSource;
    n.classList.toggle('dim', !(okCat && okRep && okSrc));
  });
  if(srcChip){ srcChip.classList.toggle('on', !!activeSource); }
  document.querySelectorAll('.gl-item').forEach(it => {
    it.classList.toggle('on', !!activeSource && it.dataset.src === activeSource);
  });
  document.querySelectorAll('.legend-chip').forEach(ch => {
    ch.classList.toggle('on', !!catSel.value && ch.dataset.cat === catSel.value);
  });
}
[q, repSel, catSel].forEach(el => el && el.addEventListener('input', apply));
document.querySelectorAll('.legend-chip').forEach(ch => {
  ch.addEventListener('click', () => {
    catSel.value = (catSel.value === ch.dataset.cat) ? '' : ch.dataset.cat;
    apply();
  });
});

// ---- 关系图：缩放 / 拖动 / 悬停详情 / 点选来源 ----
const svg = document.getElementById('graph-svg');
const vp = document.getElementById('gviewport');
const tip = document.getElementById('gtip');
if(svg && vp){
  let scale = 1, tx = 0, ty = 0, drag = null;
  const vb = (svg.getAttribute('viewBox') || '0 0 980 720').split(/\s+/).map(Number);
  const W = vb[2] || 980, H = vb[3] || 720;
  function paint(){ vp.setAttribute('transform', `translate(${tx} ${ty}) scale(${scale})`); }
  function resetView(){ scale = 1; tx = 0; ty = 0; paint(); }
  svg.addEventListener('wheel', e => {
    e.preventDefault();
    const rect = svg.getBoundingClientRect();
    const px = (e.clientX - rect.left) / rect.width * W;
    const py = (e.clientY - rect.top) / rect.height * H;
    const k = e.deltaY < 0 ? 1.12 : 0.89;
    const next = Math.min(3.2, Math.max(0.55, scale * k));
    const ratio = next / scale;
    tx = px - (px - tx) * ratio;
    ty = py - (py - ty) * ratio;
    scale = next;
    paint();
  }, {passive: false});
  svg.addEventListener('pointerdown', e => {
    drag = {x: e.clientX, y: e.clientY, tx: tx, ty: ty};
    svg.classList.add('dragging');
    svg.setPointerCapture(e.pointerId);
  });
  svg.addEventListener('pointermove', e => {
    if(!drag) return;
    const rect = svg.getBoundingClientRect();
    tx = drag.tx + (e.clientX - drag.x) * (W / rect.width);
    ty = drag.ty + (e.clientY - drag.y) * (H / rect.height);
    paint();
  });
  svg.addEventListener('pointerup', () => { drag = null; svg.classList.remove('dragging'); });
  svg.addEventListener('pointercancel', () => { drag = null; svg.classList.remove('dragging'); });

  function showTip(node, e){
    if(!tip) return;
    const d = node.dataset;
    const bits = [];
    if(d.authors) bits.push(d.authors);
    if(d.year) bits.push(d.year + (d.venue ? ' · ' + d.venue : ''));
    if(d.titles) bits.push('已核验头衔：' + d.titles);
    else if(d.h) bits.push('h-index ' + d.h + '（高被引计量）');
    tip.innerHTML = '<b>' + (d.title || '') + '</b>' +
      '<div style="margin-bottom:6px"><span class="tag" style="background:' +
      node.querySelector('circle').getAttribute('fill') + '"></span>' + (d.label || '') + '</div>' +
      (bits.length ? '<div class="row">' + bits.join('<br>') + '</div>' : '') +
      (d.quote ? '<div class="quote">“' + d.quote + '”</div>' : '') +
      '<div class="row" style="margin-top:8px;color:#9fb0c6">点击只看该来源的证据' +
      (d.link ? ' · 原文待跳转' : '') + '</div>';
    tip.hidden = false;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    let left = e.clientX + 16, top = e.clientY + 16;
    if(left + w > window.innerWidth - 12) left = e.clientX - w - 16;
    if(top + h > window.innerHeight - 12) top = e.clientY - h - 16;
    tip.style.left = left + 'px';
    tip.style.top = top + 'px';
  }
  function hideTip(){ if(tip) tip.hidden = true; }
  svg.querySelectorAll('.gnode').forEach(node => {
    node.addEventListener('pointerenter', e => showTip(node, e));
    node.addEventListener('pointermove', e => showTip(node, e));
    node.addEventListener('pointerleave', hideTip);
    node.addEventListener('click', e => {
      e.stopPropagation();
      activeSource = (activeSource === node.dataset.src) ? '' : node.dataset.src;
      if(srcName) srcName.textContent = node.dataset.title || node.dataset.src;
      apply();
      document.getElementById('evidence').scrollIntoView({behavior:'smooth', block:'start'});
    });
  });
  svg.querySelectorAll('.rep-node').forEach(node => {
    node.addEventListener('click', e => {
      e.stopPropagation();
      if(repSel){ repSel.value = node.dataset.rep; apply(); }
      document.getElementById('evidence').scrollIntoView({behavior:'smooth', block:'start'});
    });
  });
  document.querySelectorAll('[data-graph]').forEach(btn => {
    btn.addEventListener('click', () => {
      if(btn.dataset.graph === 'reset'){
        resetView();
        if(q) q.value = '';
        if(repSel) repSel.value = '';
        if(catSel) catSel.value = '';
        activeSource = '';
        hideTip();
        apply();
      }else{
        svg.classList.toggle('hide-labels');
      }
    });
  });
  const clearBtn = document.getElementById('active-src-clear');
  if(clearBtn) clearBtn.addEventListener('click', () => { activeSource = ''; apply(); });
  document.querySelectorAll('.gl-item').forEach(item => {
    item.addEventListener('click', () => {
      activeSource = (activeSource === item.dataset.src) ? '' : item.dataset.src;
      if(srcName) srcName.textContent = item.dataset.title || item.dataset.src;
      apply();
      document.getElementById('evidence').scrollIntoView({behavior:'smooth', block:'start'});
    });
  });
  resetView();
}

// ---- 本地缓存管理（需通过本地服务打开，file:// 下只读提示）----
const cacheLog = document.getElementById('cache-log');
const cacheGrid = document.getElementById('cache-grid');
function cLog(text){ if(cacheLog){ cacheLog.hidden = false; cacheLog.textContent = text; } }
function fmt(item){
  return `<div class="cache-card">${item.title}<b>${item.files} 个 / ${item.mb} MB</b>` +
         `<code>${item.path}</code></div>`;
}
async function refreshCache(){
  if(!cacheGrid) return;
  try{
    const r = await fetch('/api/cache');
    if(!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    cacheGrid.innerHTML = [
      {title:'接口响应缓存', ...d.http_cache},
      {title:'模型判定缓存', ...d.llm_cache},
      {title:'论文原文 PDF', ...d.fulltext},
      {title:'本次运行快照', ...d.snapshot},
    ].map(fmt).join('');
    const pol = document.getElementById('cache-policy');
    if(pol) pol.textContent = d.policy;
    if(cacheLog) cacheLog.hidden = true;
  }catch(e){
    cLog('未能连接本地服务（' + e.message + '）。请用 open_dashboard.bat 或 citation-dashboard 启动，再用 http://127.0.0.1 打开本页。');
  }
}
async function post(url, body){
  const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body||{})});
  return await r.json();
}
const btnRefresh = document.getElementById('cache-refresh');
const btnPrune = document.getElementById('cache-prune');
const btnClearHttp = document.getElementById('cache-clear-http');
const btnAnalyse = document.getElementById('cache-analyse');
if(btnRefresh) btnRefresh.addEventListener('click', refreshCache);
if(btnPrune) btnPrune.addEventListener('click', async () => {
  cLog('裁剪中…');
  try{ const d = await post('/api/cache/prune', {mb:200}); cLog('已裁剪到 200 MB：' + JSON.stringify(d.removed)); refreshCache(); }
  catch(e){ cLog('裁剪失败：' + e.message); }
});
if(btnClearHttp) btnClearHttp.addEventListener('click', async () => {
  if(!confirm('清空接口响应缓存后，下一轮需要重新抓取全部接口（不会删除已下载的 PDF）。继续？')) return;
  try{ const d = await post('/api/cache/clear', {namespace:'http'}); cLog('已清空接口缓存 ' + d.removed + ' 个文件。'); refreshCache(); }
  catch(e){ cLog('清空失败：' + e.message); }
});
if(btnAnalyse) btnAnalyse.addEventListener('click', () => startAnalyse('replay'));
const btnAnalyseOnline = document.getElementById('cache-analyse-online');
if(btnAnalyseOnline) btnAnalyseOnline.addEventListener('click', () => startAnalyse('online'));

async function startAnalyse(mode){
  const why = mode === 'replay'
    ? '重放本次运行写下的接口响应快照，引用性质仍由模型重新判定；缺失快照会直接报错。'
    : '正常联网重跑，命中已下载且标题核对一致的 PDF 时不再重复下载。';
  if(!confirm('用缓存再分析：' + why + '\n继续？')) return;
  cLog('已提交再分析任务（' + mode + '），进度见下方轮询…');
  try{
    const d = await post('/api/analyse', {config:'configs/chenlu.yaml', mode:mode});
    cLog('再分析已启动（pid ' + d.pid + '，模式 ' + d.mode + '）\n输出目录：' + d.out_dir + '\n日志：' + d.log);
    pollAnalyse();
  }catch(e){ cLog('启动失败：' + e.message); }
}
async function pollAnalyse(){
  try{
    const r = await fetch('/api/analyse');
    const d = await r.json();
    const job = (d.jobs || []).slice(-1)[0];
    if(!job){ return; }
    if(job.running){
      cLog('分析进行中…（' + job.mode + '，启动于 ' + job.started + '）');
      setTimeout(pollAnalyse, 5000);
      return;
    }
    if(job.exit_code === 0 && job.has_dashboard){
      cLog('完成（' + job.mode + '）。新看板：' + job.out_dir +
           '\n打开：citation-dashboard --run "' + job.out_dir + '"');
    }else{
      cLog('分析结束但未产出看板（exit ' + job.exit_code + '）。' +
           (job.mode === 'replay' ? '\n可改用“在线增量再分析（复用 PDF）”。' : '') +
           '\n--- 日志末尾 ---\n' + (job.log_tail || '（无日志）'));
    }
  }catch(e){ cLog('查询进度失败：' + e.message); }
}
if(location.protocol.startsWith('http')){ refreshCache(); }
else if(cacheLog){ cLog('当前是 file:// 打开，缓存管理不可用。请运行 open_dashboard.bat（或 citation-dashboard）后用本地服务地址打开，即可查看、裁剪缓存并用缓存再分析。'); }
"""


def render_dashboard(
    *,
    profile: dict,
    representatives,
    evidence,
    sources,
    coverage: dict,
    ecosystem: dict | None = None,
    eval_results=None,
    snippet_leads: list[dict] | None = None,
) -> str:
    selected = [r for r in representatives if r.selected]
    positive = sum(
        1 for e in evidence if e.category in {"method_adopt", "method_extend", "result_positive"}
    )
    kpis = "".join(
        [
            _card("代表作", str(len(selected)), "按打分与稳定性筛出", "blue"),
            _card("施引来源", str(coverage.get("unique_sources", 0)), "跨代表作去重", "gray"),
            _card("正文证据", str(coverage.get("in_text_evidence", len(evidence))), "已核验短引", "purple"),
            _card("正向支持", str(coverage.get("positive", 0)), f"阳性证据 {positive} 条", "green"),
            _card("具影响力引用", str(coverage.get("s2_influential_sources", 0)), "第三方标记", "amber"),
            _card(
                "高被引引用者",
                str(coverage.get("highly_cited_sources", 0)),
                f"h-index ≥ {coverage.get('highly_cited_cutoff', 40)}",
                "amber",
            ),
            _card(
                "S2 意图一致",
                (
                    f"{coverage.get('s2_intent_agree', 0)}/{coverage.get('s2_intent_compared', 0)}"
                    if coverage.get("s2_intent_compared")
                    else "—"
                ),
                "交叉核验",
                "gray",
            ),
        ]
    )
    rep_options = "".join(
        f'<option value="{_e(r.paper.paper_id)}">{_e(r.paper.title.split(":")[0])}</option>'
        for r in selected
    )
    cat_options = "".join(
        f'<option value="{cat}">{_e(label)}</option>' for cat, label in CATEGORY_LABEL.items()
    )
    empty_banner = (
        ""
        if selected
        else """
  <section class="warn">
    <h2>本轮没有确证的代表作</h2>
    <p>候选池里没有论文能同时对上“姓名 + 机构”并稳定进入排序，因此没有可核查的引用证据。
    这不是程序故障：系统不会用同名者的论文或本地资料来凑数。</p>
    <p>建议按以下顺序补充线索后重跑：① 填 ORCID（最可靠）；② 填教师主页／学院页 URL（可从页面解析代表性论文题名）；
    ③ 把机构写成接口里的英文名（如 Tsinghua University）；④ 在“其他署名词形”里补上拼写变体（如 Wei Zhang / W. Zhang）。</p>
  </section>"""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(profile.get('name'))} 代表作影响力看板</title>
<style>{CSS}</style></head>
<body>
<header class="top"><div class="top-inner">
  <div class="kicker">Citation Agent · 代表作影响力</div>
  <h1>{_e(profile.get('name'))} 代表作影响力看板</h1>
  <div class="sub">{_e(profile.get('affiliation')) or '机构未填写'}<span class="sep">·</span>{date.today().isoformat()}
    <span class="sep">·</span>数据由程序运行时抓取，无本地预置语料</div>
  <div class="meta-row">
    <span class="pill">代表作 {len(selected)} 篇</span>
    <span class="pill">证据 {coverage.get('in_text_evidence', len(evidence))} 条</span>
    <span class="pill">施引来源 {coverage.get('unique_sources', 0)}</span>
    <span class="pill">OpenAlex · Semantic Scholar · ORCID · Crossref · GitHub</span>
  </div>
</div></header>
<main>
  {empty_banner}
  <section><div class="kpis">{kpis}</div></section>

  <section>
    <div class="sec-head"><h2>代表作</h2><span class="hint">被引、得分与稳定性</span></div>
    <div class="reps">{_rep_cards(representatives)}</div>
  </section>

  <section>
    <div class="sec-head"><h2>引用者关系图</h2><span class="hint">滚轮缩放 · 拖动平移 · 悬停看详情 · 点击节点筛选证据</span></div>
    {_graph(representatives, evidence, sources)}
  </section>

  <section id="evidence">
    <div class="sec-head"><h2>引用语境与溯源</h2><span class="hint">黄色高亮是已核验短引，点“溯源到原文”回查</span></div>
    <div class="filters">
      <input id="q" placeholder="搜索短引 / 来源 / 头衔">
      <select id="rep"><option value="">全部代表作</option>{rep_options}</select>
      <select id="cat"><option value="">全部性质</option>{cat_options}</select>
      <span class="active-src" id="active-src">正在看：<b id="active-src-name"></b>
        <button type="button" id="active-src-clear" title="取消">✕</button></span>
    </div>
    {_evidence_cards(representatives, evidence, sources)}
  </section>

  <section>
    <div class="sec-head"><h2>未读正文的线索</h2><span class="hint">只有片段、未读正文，不计入证据</span></div>
    {_snippet_leads_block(snippet_leads or [])}
  </section>

  <section>
    <div class="sec-head"><h2>论文之外的影响力</h2><span class="hint">开源仓库、托管模型与产业界引用</span></div>
    {_ecosystem_block(ecosystem or {})}
  </section>

  <section>
    <div class="sec-head"><h2>系统评测</h2><span class="hint">人工标注的真实 PDF 语境，与模型判定逐条对照</span></div>
    {_eval_block(eval_results)}
  </section>

  <section id="cache-section">
    <div class="sec-head"><h2>运行缓存</h2><span class="hint">只存下载物，不参与任何结论</span></div>
    <div id="cache-grid" class="cache-grid"></div>
    <div class="filters">
      <button class="cbtn" id="cache-refresh" type="button">刷新状态</button>
      <button class="cbtn" id="cache-prune" type="button">裁剪到 200 MB</button>
      <button class="cbtn" id="cache-clear-http" type="button">清空接口缓存</button>
      <button class="cbtn" id="cache-analyse" type="button">重放本次快照</button>
      <button class="cbtn" id="cache-analyse-online" type="button">在线增量重跑</button>
      <a class="clink" href="/docs/methodology.md" target="_blank" rel="noopener">缓存与判定口径 →</a>
    </div>
    <pre id="cache-log" class="cache-log" hidden></pre>
    <p class="footnote" id="cache-policy"></p>
  </section>
</main>
<footer><div class="foot-inner">
  <span>数字均由同一次运行的产物生成，未做手工调整。</span>
  <a href="/launcher.html">回到启动台换学者</a>
  <span>口径与实现细节见 <a href="/docs/methodology.md" target="_blank" rel="noopener">docs/methodology.md</a></span>
</div></footer>
<script>{JS}</script>
</body></html>"""