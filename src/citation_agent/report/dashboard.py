"""交互式看板：代表作总览 / 引用者关系图谱 / 引用语境一键溯源 / 生态与评测。

产物是单文件 HTML，不依赖 CDN，离线也能打开；布局在服务端算好，前端只做筛选与悬停。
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


def _card(label: str, value: str, hint: str = "") -> str:
    return (
        f'<div class="kpi"><div class="kpi-label">{_e(label)}</div>'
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
    <div><b>{item.stability:.2f}</b><span>扰动稳定性</span></div>
  </div>
  {_component_bars(item.components)}
</article>"""
        )
    return "\n".join(cards)


def _graph(representatives, evidence) -> str:
    """同心圆布局：代表作在圆心，施引文献按类别分布在外环；高影响力引用者加粗描边。"""
    reps = [r for r in representatives if r.selected]
    if not reps:
        return "<p class='muted'>本轮没有入选代表作，无法绘图。</p>"
    width, height = 880, 460
    cx, cy = width / 2, height / 2
    by_target: dict[str, list] = {r.paper.paper_id: [] for r in reps}
    for item in evidence:
        by_target.setdefault(item.target_paper_id, []).append(item)
    parts = [f'<svg viewBox="0 0 {width} {height}" class="graph" role="img" aria-label="代表作与引用者关系图">']
    radius_c = min(120, 70 + 14 * len(reps))
    reps_pos = []
    for index, item in enumerate(reps):
        angle = -math.pi / 2 + 2 * math.pi * index / len(reps)
        x, y = cx + 0 * math.cos(angle), cy + 0 * math.sin(angle)
        reps_pos.append((x, y, item))
    # 代表作本身按圆环均布，避免重叠
    for index, (x, y, item) in enumerate(reps_pos):
        angle = -math.pi / 2 + 2 * math.pi * index / max(1, len(reps))
        x = cx + radius_c * 0.45 * math.cos(angle) if len(reps) > 1 else cx
        y = cy + radius_c * 0.45 * math.sin(angle) if len(reps) > 1 else cy
        reps_pos[index] = (x, y, item)
    ring = 190
    for r_index, (rx, ry, item) in enumerate(reps_pos):
        paper = item.paper
        items = by_target.get(paper.paper_id, [])
        for j, ev in enumerate(items):
            angle = 2 * math.pi * (j / max(1, len(items))) + r_index * 0.4
            rr = ring + (12 if ev.identity.get("titles") else 0)
            x, y = rx + rr * math.cos(angle), ry + rr * math.sin(angle)
            color = CATEGORY_COLOR.get(ev.category, "#8c959f")
            hot = bool(ev.identity.get("titles"))
            parts.append(
                f'<line x1="{rx:.1f}" y1="{ry:.1f}" x2="{x:.1f}" y2="{y:.1f}" '
                f'stroke="{color}" stroke-opacity="0.25" stroke-width="{2 if hot else 1}"/>'
            )
            parts.append(
                f'<circle class="node" data-cat="{_e(ev.category)}" cx="{x:.1f}" cy="{y:.1f}" '
                f'r="{8 if hot else 5}" fill="{color}" stroke="#fff" stroke-width="1.5">'
                f"<title>{_e(ev.evidence_id)} · {_e(CATEGORY_LABEL.get(ev.category, ev.category))} · "
                f"{_e(', '.join(ev.identity.get('titles') or [])) or '未核验头衔'}</title></circle>"
            )
        parts.append(
            f'<circle class="rep-node" cx="{rx:.1f}" cy="{ry:.1f}" r="26" fill="#0b4f9e" opacity="0.92">'
            f"<title>{_e(paper.title)}</title></circle>"
        )
        label = paper.title.split(":")[0][:18]
        parts.append(
            f'<text x="{rx:.1f}" y="{ry + 4:.1f}" text-anchor="middle" fill="#fff" '
            f'font-size="9" font-weight="600">{_e(label)}</text>'
        )
    parts.append("</svg>")
    legend = "".join(
        f'<span class="chip"><i style="background:{color}"></i>{_e(CATEGORY_LABEL[cat])}</span>'
        for cat, color in CATEGORY_COLOR.items()
    )
    return "\n".join(parts) + f'<div class="legend">{legend}</div>'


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
            f"""<article class="ev" data-rep="{_e(item.target_paper_id)}" data-cat="{_e(item.category)}">
  <div class="ev-head">
    <span class="chip" style="--c:{color}">{_e(CATEGORY_LABEL.get(item.category, item.category))}</span>
    <span class="ev-rep">{_e(titles.get(item.target_paper_id, ""))}</span>
    <span class="ev-id">{_e(item.evidence_id)}</span>
  </div>
  <blockquote>{body}</blockquote>
  <div class="ev-meta">
    <span>{_e(source_titles.get(item.source_id, item.source_id))}</span>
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
            f"<p class='muted'>产业界引用：有机构信息的来源 {industry['sources_with_affiliation']} 条，"
            f"其中 {industry['industry_sources']} 条来自公司（{industry['share']:.0%}）。"
            f"{_e(industry.get('note'))}</p>"
        )
    return "\n".join(out)


def _eval_block(eval_results) -> str:
    if not eval_results:
        return "<p class='muted'>未加载评测报告。</p>"
    first = eval_results[0] if isinstance(eval_results, list) else eval_results
    rows = [
        ("macro-F1", f"{first.get('macro_f1', 0):.4f}"),
        ("95% 区间", "–".join(f"{v:.3f}" for v in (first.get("macro_f1_ci95") or [])) or "—"),
        ("短引忠实度", f"{first.get('quote_fidelity'):.4f}" if first.get("quote_fidelity") is not None else "—"),
        ("样本量", str(first.get("n", "—"))),
    ]
    cells = "".join(f"<div class='kpi small'><div class='kpi-label'>{_e(k)}</div>"
                    f"<div class='kpi-value'>{_e(v)}</div></div>" for k, v in rows)
    labels = first.get("label_accuracy") or {}
    bars = "".join(
        f"<div class='bar'><span>{_e(dim)}</span>"
        f"<div class='bar-track'><i style='width:{float(value) * 100:.0f}%'></i></div>"
        f"<b>{float(value):.2f}</b></div>"
        for dim, value in labels.items()
    )
    return f"<div class='kpis'>{cells}</div>{bars}"


CSS = """
:root{--ink:#1f2328;--muted:#6e7781;--line:#d0d7de;--bg:#f6f8fa;--blue:#0b4f9e}
*{box-sizing:border-box}
body{margin:0;font-family:"Noto Sans SC","PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink);background:#fff}
header.top{border-bottom:1px solid var(--line);padding:28px 32px 18px;background:linear-gradient(180deg,#f6f9ff,#fff)}
h1{margin:0 0 6px;font-size:24px}
.sub{color:var(--muted);font-size:13px}
main{padding:8px 32px 60px;max-width:1180px;margin:0 auto}
section{margin:30px 0}
h2{font-size:18px;border-left:4px solid var(--blue);padding-left:10px;margin:0 0 14px}
h3{font-size:15px;margin:0}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.kpi{border:1px solid var(--line);border-radius:10px;padding:12px 14px;background:#fff}
.kpi-label{font-size:12px;color:var(--muted)}
.kpi-value{font-size:24px;font-weight:700;margin-top:4px}
.kpi-hint{font-size:11px;color:var(--muted)}
.kpi.small .kpi-value{font-size:18px}
.reps{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.rep{border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.rep header{display:flex;gap:8px;align-items:flex-start}
.badge{background:#eef4ff;color:var(--blue);border-radius:6px;padding:1px 6px;font-size:12px}
.rep-metrics{display:flex;gap:18px;margin:12px 0 6px}
.rep-metrics b{display:block;font-size:20px}
.rep-metrics span{font-size:11px;color:var(--muted)}
.rep-basis{font-size:12px;color:var(--muted);margin:0}
.bars{display:grid;gap:4px;margin-top:6px}
.bar-row{display:grid;grid-template-columns:96px 1fr 52px;align-items:center;gap:8px;font-size:11px;color:var(--muted)}
.bar-name{text-align:right;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bar-track{height:6px;background:#eef1f4;border-radius:3px;overflow:hidden}
.bar-track i{display:block;height:100%;border-radius:3px}
.bar-track i.pos{background:#1a7f37}
.bar-track i.neg{background:#cf222e}
.bar-val{font-variant-numeric:tabular-nums;color:var(--fg,#1f2328)}
.graph{width:100%;height:auto;background:var(--bg);border-radius:12px}
.legend{display:flex;flex-wrap:wrap;gap:10px;font-size:12px;color:var(--muted);margin-top:8px}
.chip{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);border-radius:999px;padding:2px 9px;font-size:12px;background:#fff}
.chip i{width:9px;height:9px;border-radius:50%;display:inline-block}
.chip[style*="--c"]{border-color:var(--c);color:var(--c)}
.filters{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.filters input,.filters select{padding:6px 10px;border:1px solid var(--line);border-radius:8px;font-size:13px}
.ev{border:1px solid var(--line);border-left:4px solid var(--c,#d0d7de);border-radius:10px;padding:12px 14px;margin-bottom:12px}
.ev-head{display:flex;gap:10px;align-items:center;font-size:12px;color:var(--muted)}
.ev-id{margin-left:auto;font-weight:600;color:var(--ink)}
.ev-rep{color:var(--blue)}
.ev blockquote{margin:10px 0;padding:8px 12px;background:var(--bg);border-radius:8px;font-size:13px;line-height:1.7}
.ev mark{background:#fff1a8;padding:0 2px;border-radius:3px}
.ev-meta{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
.ev-meta a{color:var(--blue);text-decoration:none}
.table{width:100%;border-collapse:collapse;font-size:13px}
.table th,.table td{border:1px solid var(--line);padding:7px 9px;text-align:left}
.table th{background:var(--bg)}
.repos{margin:8px 0 0;padding-left:20px;font-size:13px}
.repos a{color:var(--blue);text-decoration:none}
.muted{color:var(--muted);font-size:12px}
.bar{display:flex;align-items:center;gap:10px;margin:6px 0;font-size:12px}
.bar span{width:64px;color:var(--muted)}
.bar-track{flex:1;height:8px;background:var(--bg);border-radius:999px;overflow:hidden}
.bar-track i{display:block;height:100%;background:#2da44e}
footer{padding:20px 32px;border-top:1px solid var(--line);color:var(--muted);font-size:12px}
.cache-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:10px 0}
.cache-card{border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:12px}
.cache-card b{display:block;font-size:18px;margin:2px 0}
.cache-card code{display:block;color:var(--muted);font-size:11px;word-break:break-all;margin-top:4px}
.cbtn{padding:6px 12px;border:1px solid var(--line);border-radius:8px;background:#fff;font-size:13px;cursor:pointer}
.cbtn:hover{border-color:var(--blue);color:var(--blue)}
.cbtn:disabled{opacity:.5;cursor:not-allowed}
pre.cache-log{background:var(--bg);border-radius:8px;padding:10px 12px;font-size:12px;line-height:1.6;white-space:pre-wrap;margin:10px 0 0}
"""

JS = """
const q = document.getElementById('q');
const repSel = document.getElementById('rep');
const catSel = document.getElementById('cat');
function apply(){
  const text = (q.value || '').toLowerCase();
  document.querySelectorAll('.ev').forEach(el => {
    const okText = !text || el.textContent.toLowerCase().includes(text);
    const okRep = !repSel.value || el.dataset.rep === repSel.value;
    const okCat = !catSel.value || el.dataset.cat === catSel.value;
    el.style.display = (okText && okRep && okCat) ? '' : 'none';
  });
  document.querySelectorAll('.graph .node').forEach(n => {
    const okCat = !catSel.value || n.dataset.cat === catSel.value;
    n.style.opacity = okCat ? 1 : 0.15;
  });
}
[q, repSel, catSel].forEach(el => el && el.addEventListener('input', apply));

// ---- 本地缓存管理（需通过本地服务打开，file:// 下只读提示）----
const cacheLog = document.getElementById('cache-log');
const cacheGrid = document.getElementById('cache-grid');
function cLog(text){ if(cacheLog) cacheLog.textContent = text; }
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
    cLog('策略：' + d.policy);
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
            _card("入选代表作", str(len(selected)), "按打分与扰动稳定性筛出"),
            _card("独立施引来源", str(coverage.get("unique_sources", 0)), "跨代表作去重后"),
            _card("正文证据", str(coverage.get("in_text_evidence", len(evidence))), "命中并核验的短引"),
            _card("正向支持单元", str(coverage.get("positive", 0)), f"阳性证据 {positive} 条"),
            _card(
                "S2 具影响力引用",
                str(coverage.get("s2_influential_sources", 0)),
                "第三方标记，用于排序不是结论",
            ),
            _card(
                "高被引引用者",
                str(coverage.get("highly_cited_sources", 0)),
                f"h-index ≥ {coverage.get('highly_cited_cutoff', 40)} 且锚点 ≥ medium",
            ),
            _card(
                "S2 意图一致率",
                (
                    f"{coverage.get('s2_intent_agree', 0)}/{coverage.get('s2_intent_compared', 0)}"
                    if coverage.get("s2_intent_compared")
                    else "—"
                ),
                "与第三方意图标签交叉核验",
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
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(profile.get('name'))} 代表作影响力看板</title>
<style>{CSS}</style></head>
<body>
<header class="top">
  <h1>{_e(profile.get('name'))} 代表作影响力看板</h1>
  <div class="sub">{_e(profile.get('affiliation'))} · 生成于 {date.today().isoformat()} ·
  数据来源：运行时抓取的 OpenAlex / Semantic Scholar / ORCID / Crossref / GitHub</div>
</header>
<main>
  <section><div class="kpis">{kpis}</div></section>

  <section><h2>代表作总览</h2><div class="reps">{_rep_cards(representatives)}</div></section>

  <section><h2>引用者关系图谱</h2>{_graph(representatives, evidence)}
    <p class="muted">圆心是代表作，外环是核查过的施引文献；颜色表示引用性质，加粗描边的节点是已核验头衔的高影响力引用者。</p>
  </section>

  <section><h2>引用语境与一键溯源</h2>
    <div class="filters">
      <input id="q" placeholder="搜索短引 / 来源 / 头衔">
      <select id="rep"><option value="">全部代表作</option>{rep_options}</select>
      <select id="cat"><option value="">全部性质</option>{cat_options}</select>
    </div>
    {_evidence_cards(representatives, evidence, sources)}
  </section>

  <section><h2>未读正文的候选线索（不计入证据）</h2>
    <p class="muted">这些来源的全文五跳均失败，只有 S2 返回的引用片段。片段可以提示方向，但不能当作正文证据，因此不计入正向统计。</p>
    {_snippet_leads_block(snippet_leads or [])}
  </section>

  <section><h2>论文之外的影响力：开源生态与产业界</h2>{_ecosystem_block(ecosystem or {})}</section>

  <section><h2>系统评测</h2>{_eval_block(eval_results)}</section>

  <section id="cache-section"><h2>本地缓存管理（只用来看护下载物，不替代智能体）</h2>
    <p class="muted">缓存保存的是程序自己抓到的接口响应与耗时较长的论文原文 PDF，避免每轮重复下载。
    候选检索、引用语境定位与性质判定仍由程序在运行时联网完成，缓存不提供任何结论。
    通过 open_dashboard.bat 启动本地服务后，可在本页查看、裁剪、清空缓存，或用本次快照 + 已下载 PDF 再跑一遍分析。</p>
    <div id="cache-grid" class="cache-grid"></div>
    <div class="filters">
      <button class="cbtn" id="cache-refresh" type="button">刷新缓存状态</button>
      <button class="cbtn" id="cache-prune" type="button">裁剪到 200 MB</button>
      <button class="cbtn" id="cache-clear-http" type="button">清空接口缓存</button>
      <button class="cbtn" id="cache-analyse" type="button">重放快照再分析（最快）</button>
      <button class="cbtn" id="cache-analyse-online" type="button">在线增量再分析（复用 PDF）</button>
    </div>
    <pre id="cache-log" class="cache-log">正在检查本地服务…</pre>
  </section>
</main>
<footer>看板与 report.html、evidence.json 同源：所有数字都由同一次运行的产物生成，未做手工调整。</footer>
<script>{JS}</script>
</body></html>"""