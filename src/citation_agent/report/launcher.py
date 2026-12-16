"""启动台页面：先出面板，再由面板填参数、起分析。

页面本身只是表单与轮询壳子：真正的抓取、定位、判定都由 `citation-agent run` 在后台跑，
页面不预先假定学者、不预置任何论文数据。默认值只作为可一键填入的提示，未点"开始分析"
之前不会触发任何网络请求。
"""

from __future__ import annotations

import html
import json
from datetime import datetime

CSS = """
:root{
  --ink:#0f172a; --muted:#64748b; --line:#e2e8f0; --line-strong:#cbd5e1;
  --bg:#f6f8fc; --card:#ffffff; --brand:#1d4ed8; --brand-dark:#173a8a;
  --brand-soft:#eef3ff; --ok:#047857; --ok-soft:#ecfdf5; --warn:#b45309;
  --warn-soft:#fffbeb; --danger:#b91c1c; --danger-soft:#fef2f2;
  --font:"Inter","Segoe UI","Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans SC",system-ui,sans-serif;
  --mono:"JetBrains Mono","Cascadia Mono",Consolas,"SFMono-Regular",monospace;
  --radius:16px; --shadow:0 1px 2px rgba(16,24,40,.05),0 10px 28px rgba(16,24,40,.06);
}
*{box-sizing:border-box}
html,body{margin:0}
body{font-family:var(--font);color:var(--ink);background:var(--bg);line-height:1.6;
  -webkit-font-smoothing:antialiased}
a{color:var(--brand);text-decoration:none}
a:hover{text-decoration:underline}

/* 顶部导航 */
.nav{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.86);backdrop-filter:blur(10px);
  border-bottom:1px solid var(--line)}
.nav-inner{max-width:1180px;margin:0 auto;padding:11px 28px;display:flex;align-items:center;gap:14px}
.brand{display:flex;align-items:center;gap:10px;font-weight:700;font-size:15px;letter-spacing:-.01em}
.brand .mark{width:28px;height:28px;border-radius:9px;background:linear-gradient(135deg,#1d4ed8,#3b82f6);
  color:#fff;display:inline-flex;align-items:center;justify-content:center;font-size:13px;font-weight:800}
.nav-links{margin-left:auto;display:flex;gap:18px;font-size:13px;color:#475569}
.nav-links a{color:#475569}
.nav-links a:hover{color:var(--brand)}

/* 首屏 */
header.hero{position:relative;overflow:hidden;background:
  radial-gradient(900px 420px at 12% -10%,#dbeafe 0%,transparent 60%),
  radial-gradient(700px 380px at 92% 0%,#ede9fe 0%,transparent 55%),
  linear-gradient(180deg,#f8fbff,#ffffff);
  border-bottom:1px solid var(--line);padding:40px 28px 34px}
.hero-inner{max-width:1180px;margin:0 auto;display:grid;grid-template-columns:minmax(0,1.35fr) minmax(0,1fr);
  gap:32px;align-items:center}
.kicker{font-size:12px;letter-spacing:.16em;text-transform:uppercase;color:#5b6b85;font-weight:700}
.hero h1{margin:8px 0 10px;font-size:32px;line-height:1.25;letter-spacing:-.02em}
.hero h1 em{font-style:normal;background:linear-gradient(90deg,#1d4ed8,#7c3aed);
  -webkit-background-clip:text;background-clip:text;color:transparent}
.hero .sub{color:#475569;font-size:14px;max-width:640px}
.hero .badges{display:flex;gap:8px;flex-wrap:wrap;margin-top:16px}
.badge{display:inline-flex;align-items:center;gap:6px;border-radius:999px;padding:4px 11px;
  font-size:12px;background:#fff;color:#42526b;border:1px solid var(--line-strong)}
.badge.ok{background:var(--ok-soft);border-color:#a7f3d0;color:var(--ok)}
.badge.warn{background:var(--warn-soft);border-color:#fde68a;color:var(--warn)}
.badge .dot{width:6px;height:6px;border-radius:50%;background:currentColor}
.hero-card{background:#fff;border:1px solid var(--line);border-radius:var(--radius);padding:18px 20px;
  box-shadow:var(--shadow)}
.hero-card h3{margin:0 0 10px;font-size:13px;color:#64748b;font-weight:700;letter-spacing:.04em;
  text-transform:uppercase}
.flow{display:grid;gap:10px}
.flow li{display:grid;grid-template-columns:26px 1fr;gap:10px;font-size:13px;color:#334155;
  list-style:none;align-items:start}
.flow{margin:0;padding:0}
.flow .n{width:22px;height:22px;border-radius:50%;background:var(--brand-soft);color:var(--brand);
  font-size:12px;font-weight:700;display:flex;align-items:center;justify-content:center}
.flow b{display:block;font-size:13px;color:#0f172a;font-weight:650}
.flow span{color:#64748b;font-size:12.5px}

/* 主体 */
main{max-width:1180px;margin:0 auto;padding:24px 28px 72px}
.layout{display:grid;grid-template-columns:minmax(0,1.28fr) minmax(0,1fr);gap:20px;align-items:start}
.layout .card + .card{margin-top:0}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
  box-shadow:var(--shadow);padding:24px 26px}
.card + .card{margin-top:20px}
.card > h2{font-size:17px;margin:0 0 6px;display:flex;align-items:center;gap:10px;letter-spacing:-.01em}
.step{width:25px;height:25px;border-radius:50%;background:var(--brand-soft);color:var(--brand);
  font-size:13px;font-weight:700;display:inline-flex;align-items:center;justify-content:center;flex:0 0 auto}
.card .lead{color:var(--muted);font-size:12.8px;margin:0 0 18px}

form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px 18px}
.field{display:flex;flex-direction:column;gap:6px;min-width:0}
.field.wide{grid-column:1/-1}
label{font-size:12.5px;color:#334155;font-weight:600}
label .opt{font-weight:400;color:#94a3b8}
input{width:100%;padding:10px 12px;border:1px solid var(--line-strong);border-radius:10px;
  font-size:14px;color:var(--ink);background:#fff;font-family:inherit;
  transition:border-color .15s,box-shadow .15s}
input::placeholder{color:#a3aebd}
input:hover{border-color:#b6c2d2}
input:focus{outline:none;border-color:var(--brand);box-shadow:0 0 0 4px rgba(29,78,216,.12)}
input.invalid{border-color:var(--danger);box-shadow:0 0 0 4px rgba(185,28,28,.1)}
.field .tip{font-size:11.5px;color:#8b98a9}
details.advanced{grid-column:1/-1;border-top:1px dashed var(--line);padding-top:14px;margin-top:2px}
details.advanced summary{cursor:pointer;font-size:13px;color:var(--brand);font-weight:600;outline:none}
details.advanced summary::marker{color:#94a3b8}
details.advanced .inner{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:15px 18px;margin-top:14px}

.actions{grid-column:1/-1;display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:8px}
button{display:inline-flex;align-items:center;justify-content:center;gap:8px;padding:10px 18px;
  border-radius:11px;border:1px solid transparent;font-size:14px;font-weight:600;cursor:pointer;
  font-family:inherit;transition:background .15s,box-shadow .15s,transform .05s}
button.primary{background:linear-gradient(180deg,#2563eb,#1d4ed8);color:#fff;
  box-shadow:0 2px 6px rgba(29,78,216,.32)}
button.primary:hover{background:linear-gradient(180deg,#1d4ed8,#1e40af)}
button.primary:active{transform:translateY(1px)}
button.ghost{background:#fff;color:var(--brand);border-color:#c7d2fe}
button.ghost:hover{background:var(--brand-soft)}
button:disabled{opacity:.6;cursor:not-allowed;box-shadow:none}
button .spinner{width:14px;height:14px;border-radius:50%;border:2px solid rgba(255,255,255,.45);
  border-top-color:#fff;animation:spin .8s linear infinite;display:none}
button.loading .spinner{display:inline-block}
@keyframes spin{to{transform:rotate(360deg)}}

.alert{margin-top:16px;padding:11px 14px;border-radius:11px;font-size:13px;
  border:1px solid var(--line);background:#f8fafc;color:#334155}
.alert.error{background:var(--danger-soft);border-color:#fecaca;color:var(--danger)}
.alert.ok{background:var(--ok-soft);border-color:#a7f3d0;color:var(--ok)}
.alert.warn{background:var(--warn-soft);border-color:#fde68a;color:var(--warn)}

.progress-head{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.pill{display:inline-flex;align-items:center;gap:7px;border-radius:999px;padding:4px 12px;
  font-size:12.5px;font-weight:600;background:#f1f5f9;color:#334155;border:1px solid var(--line)}
.pill.running{background:var(--brand-soft);color:var(--brand);border-color:#c7d2fe}
.pill.done{background:var(--ok-soft);color:var(--ok);border-color:#a7f3d0}
.pill.fail{background:var(--danger-soft);color:var(--danger);border-color:#fecaca}
.pill .dot{width:7px;height:7px;border-radius:50%;background:currentColor}
.pill.running .dot{animation:pulse 1.2s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:.35}50%{opacity:1}}
.elapsed{font-size:12.5px;color:var(--muted)}

.bar{height:6px;border-radius:999px;background:#eef1f6;overflow:hidden;margin:2px 0 16px}
.bar > i{display:block;height:100%;width:0;border-radius:999px;
  background:linear-gradient(90deg,#60a5fa,#1d4ed8);transition:width .6s ease}
.bar.indeterminate > i{width:35%;animation:slide 1.4s ease-in-out infinite}
@keyframes slide{0%{margin-left:-35%}100%{margin-left:100%}}

.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px}
.metric{border:1px solid var(--line);border-radius:12px;padding:11px 13px;background:#fbfdff}
.metric .k{font-size:12px;color:var(--muted)}
.metric .v{font-size:22px;font-weight:700;margin-top:2px;font-variant-numeric:tabular-nums;
  letter-spacing:-.02em}
.metric .u{font-size:12px;color:var(--muted);margin-left:2px;font-weight:400}

details.log-box{margin-top:14px;border:1px solid #1e293b;border-radius:12px;overflow:hidden;background:#0b1220}
details.log-box summary{cursor:pointer;padding:9px 13px;font-size:12.5px;color:#cbd5e1;background:#111827;
  border-bottom:1px solid #1e293b;list-style:none;display:flex;justify-content:space-between}
details.log-box summary::-webkit-details-marker{display:none}
pre.log{margin:0;padding:13px 14px;color:#cbd5e1;font-size:12px;line-height:1.65;max-height:300px;
  overflow:auto;white-space:pre-wrap;word-break:break-all;font-family:var(--mono)}
.result{margin-top:12px;font-size:13px;display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.btn-link{display:inline-flex;align-items:center;gap:6px;padding:8px 14px;border-radius:10px;
  background:var(--brand-soft);color:var(--brand);font-size:13px;font-weight:600;border:1px solid #c7d2fe}
.btn-link:hover{background:#e0e7ff;text-decoration:none}

.table-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px}
table.runs{width:100%;border-collapse:separate;border-spacing:0;font-size:13px}
.runs th,.runs td{padding:11px 13px;text-align:left;border-bottom:1px solid var(--line)}
.runs th{font-size:12px;color:var(--muted);font-weight:600;background:#f8fafc;white-space:nowrap}
.runs tr:last-child td{border-bottom:none}
.runs tbody tr:hover{background:#f8fbff}
.runs td.mono{font-family:var(--mono);font-size:12.3px;color:#334155}
.count{display:inline-block;min-width:34px;text-align:center;border-radius:999px;padding:1px 9px;
  background:#f1f5f9;font-variant-numeric:tabular-nums}
.count.hot{background:var(--ok-soft);color:var(--ok)}
.muted{color:var(--muted);font-size:12.5px}
.artifacts{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:10px}
.artifact{display:flex;flex-direction:column;gap:2px;border:1px solid var(--line);border-radius:11px;
  padding:9px 12px;background:#fbfdff}
.artifact b{font-family:var(--mono);font-size:12.5px;color:#1e293b;font-weight:600}
.artifact span{font-size:12px;color:#64748b}
footer{max-width:1180px;margin:0 auto;padding:0 28px 44px;color:#8b98a9;font-size:12px}
footer a{color:#64748b}

@media (max-width:960px){
  .hero-inner,.layout{grid-template-columns:1fr}
  .hero h1{font-size:26px}
}
@media (max-width:760px){
  header.hero{padding:28px 18px 24px}
  .nav-inner{padding:10px 16px}
  .nav-links{display:none}
  main{padding:16px 16px 48px}
  .card{padding:18px 16px}
  form{grid-template-columns:1fr}
  details.advanced .inner{grid-template-columns:1fr}
  .actions button{flex:1 1 46%}
}
"""

JS = """
const $ = (id) => document.getElementById(id);
let job = null, timer = null, startedAt = null, elapsedTimer = null;

function fmtTime(v){
  if(!v) return '—';
  const d = new Date(v * 1000);
  const p = (n) => String(n).padStart(2, '0');
  return (d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes());
}

function setHint(msg, kind){
  const box = $('hint-box');
  box.textContent = msg || '';
  box.className = 'alert' + (kind ? ' ' + kind : '');
  box.style.display = msg ? 'block' : 'none';
}

function markInvalid(id, bad){
  const el = $(id);
  if(el){ el.classList.toggle('invalid', !!bad); }
}

function setPill(kind, text){
  const pill = $('st-pill');
  pill.className = 'pill' + (kind ? ' ' + kind : '');
  pill.innerHTML = '<span class="dot"></span>' + text;
}

function setBusy(busy){
  const btn = $('start');
  btn.disabled = busy;
  btn.classList.toggle('loading', busy);
  $('start-label').textContent = busy ? '正在运行' : '开始分析';
}

function tickElapsed(){
  if(!startedAt){ return; }
  const s = Math.max(0, Math.round((Date.now() - startedAt) / 1000));
  const m = Math.floor(s / 60), r = s % 60;
  $('st-elapsed').textContent = '已运行 ' + m + ' 分 ' + String(r).padStart(2, '0') + ' 秒';
}

function fillDefault(){
  const d = DEFAULT_SCHOLAR;
  $('name').value = d.name || '';
  $('affiliation').value = d.affiliation || '';
  $('homepage').value = d.homepage || '';
  $('orcid').value = d.orcid || '';
  $('year_from').value = d.year_from || '';
  $('year_to').value = d.year_to || '';
  $('focus').value = (d.focus_terms || []).join(', ');
  $('variants').value = (d.name_variants || []).join(', ');
  $('hindex').value = d.highly_cited_h_index || 40;
  ['name','homepage','orcid','year_from','year_to'].forEach(x => markInvalid(x, false));
  setHint('已填入默认学者（' + d.name + '）。改任一字段即可换成别的学者；换成别人后请补机构或主页/ORCID，程序会据此消歧。', 'ok');
}

function collect(){
  const num = (id) => $(id).value ? parseInt($(id).value, 10) : null;
  return {
    name: $('name').value.trim(),
    affiliation: $('affiliation').value.trim(),
    homepage: $('homepage').value.trim(),
    orcid: $('orcid').value.trim(),
    year_from: num('year_from'),
    year_to: num('year_to'),
    focus_terms: $('focus').value.split(/[,，;；]/).map(s => s.trim()).filter(Boolean),
    name_variants: $('variants').value.split(/[,，;；]/).map(s => s.trim()).filter(Boolean),
    highly_cited_h_index: num('hindex'),
  };
}

function validate(p){
  ['name','homepage','orcid','year_from','year_to'].forEach(x => markInvalid(x, false));
  if(!p.name){ markInvalid('name', true); return '请先填学者姓名。'; }
  const isDefault = DEFAULT_SCHOLAR && p.name === DEFAULT_SCHOLAR.name && !p.homepage && !p.orcid;
  if(!isDefault && !p.homepage && !p.orcid && !p.affiliation){
    markInvalid('homepage', true); markInvalid('orcid', true);
    return '换成其他学者时，请至少给机构、主页或 ORCID 之一，否则无法排除同名作者。';
  }
  const now = new Date().getFullYear();
  if(p.year_from && (p.year_from < 1950 || p.year_from > now + 1)){
    markInvalid('year_from', true); return '起始年份需在 1950 到 ' + (now + 1) + ' 之间。';
  }
  if(p.year_to && (p.year_to < 1950 || p.year_to > now + 1)){
    markInvalid('year_to', true); return '截止年份需在 1950 到 ' + (now + 1) + ' 之间。';
  }
  if(p.year_from && p.year_to && p.year_from > p.year_to){
    markInvalid('year_from', true); markInvalid('year_to', true);
    return '起始年份不能晚于截止年份。';
  }
  if(p.highly_cited_h_index != null && (p.highly_cited_h_index < 0 || p.highly_cited_h_index > 300)){
    return '高被引门槛需在 0 到 300 之间。';
  }
  return '';
}

async function start(){
  const payload = collect();
  const bad = validate(payload);
  if(bad){ setHint(bad, 'error'); return; }

  setBusy(true);
  setHint('已提交，正在启动后台任务…', 'warn');
  setPill('running', '启动中');
  $('st-range').textContent = (payload.year_from || '不限') + ' – ' + (payload.year_to || '不限');
  $('bar').className = 'bar indeterminate';
  try{
    const r = await fetch('/api/start', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
    const d = await r.json();
    if(d.error){ throw new Error(d.error); }
    job = d;
    startedAt = Date.now();
    if(elapsedTimer){ clearInterval(elapsedTimer); }
    elapsedTimer = setInterval(tickElapsed, 1000);
    tickElapsed();
    setHint('任务已启动：' + d.out_dir + '。后台联网抓取中，可保持页面打开看进度。', 'ok');
    $('result').innerHTML = '';
    $('log').textContent = '任务启动，等待日志…';
    poll();
  }catch(e){
    setBusy(false);
    setPill('fail', '启动失败');
    $('bar').className = 'bar';
    setHint('启动失败：' + e.message, 'error');
  }
}

function finishPill(ok){
  setBusy(false);
  if(elapsedTimer){ clearInterval(elapsedTimer); elapsedTimer = null; }
  $('bar').className = 'bar';
  $('bar').firstElementChild.style.width = '100%';
  setPill(ok ? 'done' : 'fail', ok ? '已完成' : '已退出');
}

async function poll(){
  if(!job) return;
  try{
    const r = await fetch('/api/job?id=' + encodeURIComponent(job.out_dir));
    const d = await r.json();
    $('log').textContent = d.log_tail || '(暂无输出)';
    $('st-decisions').textContent = d.decisions ?? 0;
    $('st-evidence').textContent = d.evidence ?? 0;
    if(d.running){
      setPill('running', '抓取与判定中');
      $('bar').className = 'bar indeterminate';
      $('elapsed').style.display = '';
    }else{
      const ok = d.exit_code === 0;
      finishPill(ok);
      $('elapsed').style.display = 'none';
      if(ok && d.dashboard_url){
        $('result').innerHTML =
          '<a class="btn-link" href="' + d.dashboard_url + '" target="_blank">打开交互看板 →</a>' +
          (d.report_url ? '<a class="btn-link" href="' + d.report_url + '" target="_blank">查看报告</a>' : '');
        setHint('已完成。看板与报告都由本次运行的产物生成，可直接用于展示。', 'ok');
      }else if(ok){
        setHint('任务退出但没找到看板，先看日志末尾定位原因。', 'warn');
      }else{
        setHint('任务异常退出（exit ' + d.exit_code + '），日志末尾已显示原因。', 'error');
      }
      return;
    }
  }catch(e){
    $('log').textContent = '查询进度失败：' + e.message;
  }
  timer = setTimeout(poll, 4000);
}

async function refreshRuns(){
  try{
    const r = await fetch('/api/runs');
    const d = await r.json();
    const rows = (d.runs || []).slice(0, 12).map(x =>
      '<tr><td class="mono">' + x.name + '</td><td>' + fmtTime(x.mtime) + '</td>' +
      '<td><span class="count' + ((x.evidence||0) > 0 ? ' hot' : '') + '">' + (x.evidence||0) + '</span></td>' +
      '<td><a class="btn-link" href="/runs/' + encodeURIComponent(x.name) + '/dashboard.html" target="_blank">看板</a></td></tr>').join('');
    $('runs-body').innerHTML = rows || '<tr><td colspan="4" class="muted">还没有运行结果。第一次跑完会出现在这里。</td></tr>';
  }catch(e){ /* 页面未通过本地服务打开时静默 */ }
}

$('start').addEventListener('click', start);
$('fill').addEventListener('click', fillDefault);
$('clear').addEventListener('click', () => {
  ['name','affiliation','homepage','orcid','year_from','year_to','focus','variants'].forEach(x => { $(x).value = ''; markInvalid(x, false); });
  $('hindex').value = 40;
  setHint('已清空。填姓名 + 机构即可开跑；有主页或 ORCID 会更准。', '');
});
document.querySelector('form').addEventListener('keydown', (e) => {
  if(e.key === 'Enter'){ e.preventDefault(); $('start').click(); }
});
$('hindex').value = 40;
refreshRuns();
setInterval(refreshRuns, 15000);
"""


def _when(value) -> str:
    """秒级时间戳 → 本地 MM-DD HH:MM，用于历史运行列表。"""
    if not value:
        return "—"
    try:
        return datetime.fromtimestamp(float(value)).strftime("%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "—"


def render_launcher(default_scholar: dict, runs: list[dict], env: dict | None = None) -> str:
    """启动台 HTML。`default_scholar` 只作为"一键填入"的提示，不预先发起任何抓取。"""
    env = env or {}
    default_json = json.dumps(default_scholar, ensure_ascii=False).replace("</", "<\\/")
    llm_state = (
        '<span class="badge ok"><span class="dot"></span>LLM 已配置</span>'
        if env.get("llm_configured")
        else '<span class="badge warn"><span class="dot"></span>LLM 未配置：判定会退化为关键词基线</span>'
    )
    rows = "".join(
        f'<tr><td class="mono">{html.escape(r["name"])}</td><td>{_when(r.get("mtime"))}</td>'
        f'<td><span class="count{" hot" if int(r.get("evidence") or 0) else ""}">'
        f'{int(r.get("evidence") or 0)}</span></td>'
        f'<td><a class="btn-link" href="/runs/{html.escape(r["name"])}/dashboard.html" '
        f'target="_blank">看板</a></td></tr>'
        for r in runs[:12]
    ) or '<tr><td colspan="4" class="muted">还没有运行结果。第一次跑完会出现在这里。</td></tr>'
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>著名学者引用智能体 · 启动台</title>
<style>{CSS}</style></head>
<body>
<nav class="nav"><div class="nav-inner">
  <span class="brand"><span class="mark">CA</span>Citation Agent</span>
  <span class="nav-links">
    <a href="#form-card">开始分析</a>
    <a href="#progress-card">运行进度</a>
    <a href="#runs-card">历史运行</a>
    <a href="/docs/methodology.md">口径说明</a>
  </span>
</div></nav>
<header class="hero">
  <div class="hero-inner">
    <div>
      <div class="kicker">NLP · 著名学者引用智能体</div>
      <h1>看清一位学者的代表作<br><em>被谁、怎样</em>引用</h1>
      <div class="sub">填学者与调查范围，智能体在运行时联网抓论文、逐条定位引用语境、判定引用性质，
      并在看板上把每条结论溯源回原文。不使用任何本地预置语料。</div>
      <div class="badges">
        {llm_state}
        <span class="badge"><span class="dot"></span>OpenAlex · Semantic Scholar · ORCID · Crossref · GitHub</span>
      </div>
    </div>
    <aside class="hero-card">
      <h3>运行方式</h3>
      <ul class="flow">
        <li><span class="n">1</span><span><b>填范围</b><span>姓名必填；机构 / 主页 / ORCID 至少一项</span></span></li>
        <li><span class="n">2</span><span><b>智能体抓取</b><span>候选论文、全文、引用点全部运行时获取</span></span></li>
        <li><span class="n">3</span><span><b>看板溯源</b><span>关系图点节点，直接跳到对应证据</span></span></li>
      </ul>
    </aside>
  </div>
</header>
<main>
<div class="layout">
  <section class="card" id="form-card">
    <h2><span class="step">1</span>学者与调查范围</h2>
    <p class="lead">姓名必填。换成其他学者时，机构 / 主页 / ORCID 至少给一项；给得越具体，同名消歧越稳。</p>
    <form onsubmit="return false">
      <div class="field">
        <label for="name">学者姓名 <span class="opt">必填</span></label>
        <input id="name" placeholder="例如 陈露 / Geoffrey Hinton / 张三">
        <span class="tip">中文、英文、带中间名都可以</span>
      </div>
      <div class="field">
        <label for="affiliation">机构</label>
        <input id="affiliation" placeholder="例如 上海交通大学 / SJTU">
        <span class="tip">用于排除同名作者，可写中英文</span>
      </div>
      <div class="field">
        <label for="homepage">主页 / 学院教师页 <span class="opt">可选</span></label>
        <input id="homepage" placeholder="https://...">
        <span class="tip">有教师页或个人主页时，作品列表召回更全</span>
      </div>
      <div class="field">
        <label for="orcid">ORCID <span class="opt">可选</span></label>
        <input id="orcid" placeholder="0000-0000-0000-0000">
        <span class="tip">最硬的身份锚点，能显著降低同名混淆</span>
      </div>
      <div class="field">
        <label for="year_from">起始年份</label>
        <input id="year_from" type="number" min="1950" max="2030" placeholder="2015">
      </div>
      <div class="field">
        <label for="year_to">截止年份</label>
        <input id="year_to" type="number" min="1950" max="2030" placeholder="2026">
      </div>

      <details class="advanced">
        <summary>高级选项（可选）：署名词形、研究主题、高被引门槛</summary>
        <div class="inner">
          <div class="field">
            <label for="variants">其他署名词形 <span class="opt">逗号分隔</span></label>
            <input id="variants" placeholder="Lu Chen, L. Chen">
            <span class="tip">中文名常有英文署名，补上可减少漏检</span>
          </div>
          <div class="field">
            <label for="hindex">高被引门槛（h-index）</label>
            <input id="hindex" type="number" min="0" max="300" placeholder="40">
            <span class="tip">只影响"高被引引用者"标注，不改变结论；跨学科可调</span>
          </div>
          <div class="field wide">
            <label for="focus">研究主题关键词 <span class="opt">逗号分隔；留空则不启用主题过滤</span></label>
            <input id="focus" placeholder="language, dialogue, SQL, reasoning">
            <span class="tip">关键词只用于同名论文的题目过滤，不参与代表作排序</span>
          </div>
        </div>
      </details>

      <div class="actions">
        <button id="start" class="primary" type="button">
          <span class="spinner"></span><span id="start-label">开始分析</span>
        </button>
        <button id="fill" class="ghost" type="button">填入默认学者</button>
        <button id="clear" class="ghost" type="button">清空</button>
      </div>
    </form>
    <div id="hint-box" class="alert" style="display:none"></div>
  </section>

  <section class="card" id="progress-card">
    <h2><span class="step">2</span>运行进度</h2>
    <p class="lead">后台任务的标准输出与关键计数；完成后在这里直接打开看板与报告。</p>
    <div class="progress-head">
      <span id="st-pill" class="pill"><span class="dot"></span>未开始</span>
      <span class="elapsed" id="elapsed" style="display:none"><span id="st-elapsed"></span></span>
    </div>
    <div class="bar" id="bar"><i></i></div>
    <div class="metrics">
      <div class="metric"><div class="k">候选判定</div><div class="v"><span id="st-decisions">0</span><span class="u">条</span></div></div>
      <div class="metric"><div class="k">正文证据</div><div class="v"><span id="st-evidence">0</span><span class="u">条</span></div></div>
      <div class="metric"><div class="k">调查范围</div><div class="v" id="st-range" style="font-size:15px">—</div></div>
    </div>
    <div id="result" class="result"></div>
    <details class="log-box" open>
      <summary><span>运行日志（末尾 4000 字符）</span><span class="muted" style="color:#94a3b8">点击折叠</span></summary>
      <pre class="log" id="log">等待开始。这里会显示后台任务的标准输出与日志末尾。</pre>
    </details>
  </section>
</div>

  <section class="card">
    <h2><span class="step">i</span>一轮跑完会得到什么</h2>
    <p class="lead">同一目录下四份产物，看板与报告都由这一轮的抓取结果生成。</p>
    <div class="artifacts">
      <div class="artifact"><b>dashboard.html</b><span>关系图、代表作打分、证据原文与筛选</span></div>
      <div class="artifact"><b>report.md / .html</b><span>结论文字版，适合直接贴进报告</span></div>
      <div class="artifact"><b>evidence.json</b><span>每条证据的结构化记录，可复核</span></div>
      <div class="artifact"><b>decisions.jsonl</b><span>筛选与判定的过程留痕</span></div>
    </div>
  </section>

  <section class="card" id="runs-card">
    <h2><span class="step">3</span>历史运行</h2>
    <p class="lead">按该轮产出时间排序；看板与报告都由同一次运行的产物生成。</p>
    <div class="table-wrap">
      <table class="runs"><thead><tr><th>运行目录</th><th>时间</th><th>证据</th><th>页面</th></tr></thead>
        <tbody id="runs-body">{rows}</tbody></table>
    </div>
  </section>
</main>
<footer>缓存只保存程序自己抓到的接口响应与耗时较长的论文原文；候选检索、语境定位、性质判定每轮都在运行时重新完成。
　·　口径与实现见 <a href="/docs/methodology.md">docs/methodology.md</a></footer>
<script>const DEFAULT_SCHOLAR = {default_json};</script>
<script>{JS}</script>
</body></html>"""