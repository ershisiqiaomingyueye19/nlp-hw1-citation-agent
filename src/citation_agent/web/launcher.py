"""启动台页面：先出面板，再由面板填参数、起分析。

页面本身只是表单与轮询壳子：真正的抓取、定位、判定都由 `citation-agent run` 在后台跑，
页面不预先假定学者、不预置任何论文数据。默认值只作为可一键填入的提示，未点"开始分析"
之前不会触发任何网络请求。
"""

from __future__ import annotations

import html
import json
from datetime import datetime

from ..ingestion.sources import SOURCE_LABELS
from .launcher_body import BODY
from .settings import CACHE_LABEL, LLM_LABEL, RECORD_LABEL, load_settings

CSS = r""":root{
  --ink:#1f2328; --muted:#59636e; --line:#d8dee4; --line-soft:#eaeef2;
  --bg:#f6f8fa; --card:#ffffff; --brand:#0969da; --brand-dark:#0a3069;
  --brand-soft:#ddf4ff; --ok:#1a7f37; --ok-soft:#dafbe1; --warn:#9a6700;
  --warn-soft:#fff8c5; --danger:#cf222e; --danger-soft:#ffebe9;
  --font:"Inter","Segoe UI","Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans SC",system-ui,sans-serif;
  --mono:"JetBrains Mono","Cascadia Mono",Consolas,monospace;
  --radius:12px; --shadow:0 1px 0 rgba(31,35,40,.04);
}
*{box-sizing:border-box}
html,body{margin:0}
body{font-family:var(--font);color:var(--ink);background:var(--bg);line-height:1.6;
  -webkit-font-smoothing:antialiased}
a{color:var(--brand);text-decoration:none}
a:hover{text-decoration:underline}
code,pre,.mono{font-family:var(--mono)}

.nav{position:sticky;top:0;z-index:20;background:rgba(255,255,255,.92);backdrop-filter:blur(8px);
  border-bottom:1px solid var(--line)}
.nav-inner{max-width:1160px;margin:0 auto;padding:12px 24px;display:flex;align-items:center;gap:20px}
.brand{display:flex;align-items:center;gap:10px;color:var(--ink);font-weight:650;font-size:15px}
.brand:hover{text-decoration:none}
.brand .mark{width:26px;height:26px;border-radius:7px;background:#24292f;color:#fff;
  display:inline-flex;align-items:center;justify-content:center;font-size:11.5px;font-weight:700;
  letter-spacing:.02em}
.brand em{display:block;font-style:normal;font-size:11px;color:var(--muted);font-weight:400;
  line-height:1.2}
.nav-links{margin-left:auto;display:flex;gap:22px;font-size:13.5px}
.nav-links a{color:var(--muted)}
.nav-links a:hover{color:var(--brand);text-decoration:none}

.hero{background:#fff;border-bottom:1px solid var(--line);padding:44px 24px 36px}
.hero-inner{max-width:1160px;margin:0 auto;display:grid;grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);
  gap:44px;align-items:center}
.kicker{display:inline-flex;align-items:center;gap:8px;font-size:12px;color:var(--muted);
  border:1px solid var(--line);border-radius:999px;padding:3px 10px;background:var(--bg)}
.kicker i{width:6px;height:6px;border-radius:50%;background:var(--ok);display:inline-block}
.hero h1{margin:14px 0 12px;font-size:36px;line-height:1.22;letter-spacing:-.025em;font-weight:750}
.hero h1 span{color:var(--brand)}
.hero .sub{color:var(--muted);font-size:14.5px;max-width:520px}
.badges{display:flex;gap:7px;flex-wrap:wrap;margin:18px 0 20px}
.badge{display:inline-flex;align-items:center;gap:6px;border-radius:6px;padding:2px 8px;
  font-size:12px;background:var(--bg);color:#3d444d;border:1px solid var(--line)}
.badge.ok{background:var(--ok-soft);border-color:#aceebb;color:var(--ok)}
.badge.warn{background:var(--warn-soft);border-color:#f5e6a3;color:var(--warn)}
.badge .dot{width:6px;height:6px;border-radius:50%;background:currentColor}
.hero-actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.btn{display:inline-flex;align-items:center;gap:7px;padding:9px 16px;border-radius:9px;
  font-size:14px;font-weight:600;border:1px solid transparent;cursor:pointer;font-family:inherit}
.btn:hover{text-decoration:none}
.btn.primary{background:var(--ok);color:#fff}
.btn.primary:hover{background:#16733b}
.btn.ghost{background:#f6f8fa;color:#24292f;border-color:var(--line)}
.btn.ghost:hover{background:#eef1f4}

/* 首屏右栏：一轮运行的四个阶段。浅色卡片，不用深色终端，
   也不和下方「运行进度」卡重复——那里只保留实时状态。 */
.hero-steps{background:#fff;border:1px solid var(--line);border-radius:var(--radius);
  box-shadow:var(--shadow);padding:15px 18px 6px;min-width:0}
.hero-steps-head{display:flex;align-items:baseline;gap:8px;font-size:12.6px;font-weight:650;
  color:var(--ink);padding-bottom:10px;border-bottom:1px solid var(--line-soft)}
.hero-steps-head span{margin-left:auto;font-size:11.5px;font-weight:400;color:var(--muted)}
.hero-steps ol{list-style:none;margin:0;padding:0}
.hero-steps li{display:flex;gap:11px;padding:10px 0;border-bottom:1px dashed var(--line-soft)}
.hero-steps li:last-child{border-bottom:none;padding-bottom:8px}
.hero-steps li>b{flex:none;font-size:11px;font-weight:700;color:var(--brand);background:var(--brand-soft);
  border-radius:6px;padding:2px 6px;line-height:1.55;font-variant-numeric:tabular-nums}
.hero-steps h3{margin:0 0 2px;font-size:13px;font-weight:650;letter-spacing:-.01em}
.hero-steps p{margin:0;font-size:12.2px;color:var(--muted);line-height:1.6}

/* 命令行卡片：浅色，放在页面底部 */
.cli-card{margin-top:16px}
.cli{border-radius:12px;border:1px solid var(--line);background:#fbfcfd;overflow:hidden}
.cli-bar{display:flex;align-items:center;gap:8px;padding:8px 12px;background:#f6f8fa;
  border-bottom:1px solid var(--line-soft);font-size:11.8px;color:var(--muted)}
.cli-bar .copy{margin-left:auto;background:#fff;color:#3d444d;border:1px solid var(--line);
  border-radius:6px;font-size:11.5px;padding:2px 9px;cursor:pointer;font-family:inherit}
.cli-bar .copy:hover{background:#eef2f6}
.cli pre{margin:0;padding:13px 15px 15px;font-size:12px;line-height:1.8;color:#3d444d;
  overflow:auto;background:#fbfcfd}
.cli .c{color:#8b949e}

.stats{max-width:1160px;margin:-22px auto 0;padding:0 24px;position:relative}
.stats-inner{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));background:#fff;
  border:1px solid var(--line);border-radius:12px;box-shadow:0 3px 10px rgba(31,35,40,.06);
  overflow:hidden}
.stat{padding:14px 18px;border-right:1px solid var(--line-soft)}
.stat:last-child{border-right:none}
.stat b{display:block;font-size:22px;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.stat span{font-size:12px;color:var(--muted)}

main{max-width:1160px;margin:0 auto;padding:34px 24px 64px}
.section-head{margin:0 0 16px}
.section-head h2{margin:0;font-size:19px;letter-spacing:-.01em}
.section-head p{margin:4px 0 0;color:var(--muted);font-size:13px}

.features{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px;margin-bottom:34px}
.feature{background:#fff;border:1px solid var(--line);border-radius:12px;padding:18px 18px 16px}
.feature .icon{width:30px;height:30px;border-radius:8px;background:var(--brand-soft);color:var(--brand);
  display:flex;align-items:center;justify-content:center;font-size:15px;margin-bottom:10px}
.feature h3{margin:0 0 5px;font-size:14.5px}
.feature p{margin:0;color:var(--muted);font-size:12.8px;line-height:1.65}

.layout{display:grid;grid-template-columns:minmax(0,1.18fr) minmax(0,1fr);gap:18px;align-items:start}
.card{background:#fff;border:1px solid var(--line);border-radius:12px;padding:22px 24px;
  box-shadow:var(--shadow)}
.card + .card{margin-top:18px}
.card > h2{margin:0 0 4px;font-size:16.5px;display:flex;align-items:center;gap:9px;letter-spacing:-.01em}
.step{width:22px;height:22px;border-radius:50%;background:var(--brand-soft);color:var(--brand);
  font-size:12px;font-weight:700;display:inline-flex;align-items:center;justify-content:center}
.card .lead{margin:0 0 16px;color:var(--muted);font-size:12.8px}

form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px 16px}
.field{display:flex;flex-direction:column;gap:5px;min-width:0}
.field.wide{grid-column:1/-1}
label{font-size:12.5px;color:#24292f;font-weight:600}
label .opt{font-weight:400;color:#8b949e}
input{width:100%;padding:8px 11px;border:1px solid var(--line);border-radius:8px;
  font-size:13.5px;color:var(--ink);background:#fff;font-family:inherit;transition:border-color .15s,box-shadow .15s}
input::placeholder{color:#a3aebd}
input:hover{border-color:#afb8c1}
input:focus{outline:none;border-color:var(--brand);box-shadow:0 0 0 3px rgba(9,105,218,.15)}
input.invalid{border-color:var(--danger);box-shadow:0 0 0 3px rgba(207,34,46,.12)}
/* 下拉框之前没写样式，用的是浏览器默认外观：和同一行的输入框不等高，字贴边 */
select{width:100%;padding:8px 30px 8px 11px;border:1px solid var(--line);border-radius:8px;
  font-size:13.5px;color:var(--ink);background:#fff;font-family:inherit;cursor:pointer;
  transition:border-color .15s,box-shadow .15s}
select:hover{border-color:#afb8c1}
select:focus{outline:none;border-color:var(--brand);box-shadow:0 0 0 3px rgba(9,105,218,.15)}
.field .tip{font-size:11.5px;color:#8b949e}
/* 代表作选法提到首屏：三项一起放在浅底卡片里，不再藏进"高级选项"折叠区 */
.pick-group{border:1px solid var(--line-soft);border-radius:10px;background:#f8fafc;padding:12px 14px 14px;gap:0}
.pick-head{display:flex;align-items:baseline;justify-content:space-between;gap:10px;margin-bottom:11px;flex-wrap:wrap}
.pick-head h3{margin:0;font-size:13px;font-weight:650;color:var(--ink)}
.pick-head p{margin:0;font-size:11.5px;color:#8b949e}
.pick-grid{display:grid;grid-template-columns:1.15fr .85fr .85fr;gap:12px 14px;align-items:end}
/* 三项提示合并成底部两行：原来每条贴着输入框时长短不一会把这一块撑成锯齿状 */
.repr-note{display:flex;flex-wrap:wrap;gap:2px 18px;margin:11px 0 0;font-size:11.5px;color:#8b949e;line-height:1.6}
.repr-note span::before{content:"·";margin-right:6px;color:#c3ccd7}
.pick-grid .field{gap:5px}
details.advanced{grid-column:1/-1;border-top:1px solid var(--line-soft);padding-top:13px}details.advanced summary{cursor:pointer;font-size:12.8px;color:var(--brand);font-weight:600;outline:none}
details.advanced .inner{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px 16px;margin-top:13px}
.actions{grid-column:1/-1;display:flex;gap:9px;flex-wrap:wrap;align-items:center;margin-top:4px}
.actions .btn{padding:9px 15px}

button.loading .spinner{display:inline-block}
.spinner{width:13px;height:13px;border-radius:50%;border:2px solid rgba(255,255,255,.45);
  border-top-color:#fff;animation:spin .8s linear infinite;display:none}
@keyframes spin{to{transform:rotate(360deg)}}

.alert{margin-top:14px;padding:10px 13px;border-radius:9px;font-size:12.8px;
  border:1px solid var(--line);background:var(--bg);color:#3d444d}
.alert.error{background:var(--danger-soft);border-color:#ffcecb;color:var(--danger)}
.alert.ok{background:var(--ok-soft);border-color:#aceebb;color:var(--ok)}
.alert.warn{background:var(--warn-soft);border-color:#f5e6a3;color:var(--warn)}

.progress-head{display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.pill{display:inline-flex;align-items:center;gap:7px;border-radius:999px;padding:3px 11px;
  font-size:12px;font-weight:600;background:var(--bg);color:#3d444d;border:1px solid var(--line)}
.pill.running{background:var(--brand-soft);color:var(--brand);border-color:#b6e3ff}
.pill.done{background:var(--ok-soft);color:var(--ok);border-color:#aceebb}
.pill.fail{background:var(--danger-soft);color:var(--danger);border-color:#ffcecb}
.pill.warn{background:var(--warn-soft);color:var(--warn);border-color:#f5e6a3}
.pill .dot{width:7px;height:7px;border-radius:50%;background:currentColor}
.pill.running .dot{animation:pulse 1.2s ease-in-out infinite}
@keyframes pulse{0%,100%{opacity:.35}50%{opacity:1}}
.elapsed{font-size:12px;color:var(--muted)}

.bar{height:5px;border-radius:999px;background:#eaeef2;overflow:hidden;margin:2px 0 8px}
.bar > i{display:block;height:100%;width:0;border-radius:999px;background:var(--brand);transition:width .6s}
.bar.indeterminate > i{width:35%;animation:slide 1.4s ease-in-out infinite}
@keyframes slide{0%{margin-left:-35%}100%{margin-left:100%}}

.stage-line{display:flex;align-items:baseline;gap:8px;margin:0 0 8px;font-size:12.4px;color:var(--muted)}
.stage-line .now{color:#1f2328;font-weight:600}
.stage-line .num{margin-left:auto;font-variant-numeric:tabular-nums;color:var(--muted)}
.steps{list-style:none;display:grid;grid-template-columns:repeat(6,minmax(0,1fr));gap:5px;margin:0 0 12px;padding:0}
.steps li{font-size:11px;line-height:1.25;color:var(--muted);border-top:3px solid #e5e9ee;padding-top:5px;
  transition:color .3s,border-color .3s}
.steps li b{display:none}
.steps li.done{border-color:#9ad6b0;color:#3d5a49}
.steps li.now{border-color:var(--brand);color:#0b2b52;font-weight:600}
.stage-note{margin:0 0 12px;font-size:11.8px;color:var(--muted);line-height:1.6;min-height:1em}
.stage-note b{color:#1f2328;font-weight:600;font-variant-numeric:tabular-nums}

.metrics{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:9px}
.metric{border:1px solid var(--line);border-radius:9px;padding:9px 11px;background:#fbfcfd}
.metric .k{font-size:11.5px;color:var(--muted)}
.metric .v{font-size:20px;font-weight:700;margin-top:1px;font-variant-numeric:tabular-nums;letter-spacing:-.02em}
.metric .u{font-size:11.5px;color:var(--muted);margin-left:2px;font-weight:400}
.result{margin-top:11px;font-size:13px;display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.btn-link{display:inline-flex;align-items:center;gap:6px;padding:7px 12px;border-radius:8px;
  background:var(--brand-soft);color:var(--brand);font-size:12.8px;font-weight:600;border:1px solid #b6e3ff}
.btn-link:hover{background:#cceeff;text-decoration:none}

details.log-box{margin-top:12px;border:1px solid var(--line);border-radius:9px;overflow:hidden;background:#fbfcfd}
details.log-box summary{cursor:pointer;padding:7px 12px;font-size:12px;color:var(--muted);background:#f6f8fa;
  list-style:none;display:flex;justify-content:space-between;align-items:center;gap:10px}
details.log-box summary:hover{background:#eef2f6}
details.log-box summary::-webkit-details-marker{display:none}
details.log-box[open]{background:#fff}
details.log-box[open] summary{border-bottom:1px solid var(--line-soft)}
details.log-box summary .t::after{content:"展开"}
details.log-box[open] summary .t::after{content:"收起"}
pre.log{margin:0;padding:10px 12px;color:#3d444d;background:#fbfcfd;font-size:11.6px;line-height:1.7;
  max-height:220px;overflow:auto;white-space:pre-wrap;word-break:break-all}

.table-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:9px}
table.runs{width:100%;border-collapse:separate;border-spacing:0;font-size:12.8px}
.runs th,.runs td{padding:9px 12px;text-align:left;border-bottom:1px solid var(--line-soft)}
.runs th{font-size:11.5px;color:var(--muted);font-weight:600;background:#f6f8fa;white-space:nowrap}
.runs tr:last-child td{border-bottom:none}
.runs tbody tr:hover{background:#f6faff}
.runs td.mono{font-size:12px;color:#3d444d}
.count{display:inline-block;min-width:32px;text-align:center;border-radius:999px;padding:0 8px;
  background:#eaeef2;font-variant-numeric:tabular-nums;font-size:12px}
.count.hot{background:var(--ok-soft);color:var(--ok)}
.muted{color:var(--muted);font-size:12.5px}
.artifacts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.artifact{display:flex;flex-direction:column;gap:1px;border:1px solid var(--line);border-radius:9px;
  padding:9px 11px;background:#fbfcfd}
.artifact b{font-family:var(--mono);font-size:12px;color:#24292f;font-weight:600}
.artifact span{font-size:11.8px;color:var(--muted)}

footer{max-width:1160px;margin:0 auto;padding:0 24px 48px;color:#8b949e;font-size:12px;
  display:flex;flex-wrap:wrap;gap:6px 18px;align-items:center}
footer a{color:var(--muted)}
footer .sep{color:#d0d7de}

@media (max-width:980px){
  .hero-inner{grid-template-columns:minmax(0,1fr)}
  .grid-a,.grid-b{grid-template-columns:minmax(0,1fr)}
  .layout{grid-template-columns:minmax(0,1fr)}
  .features{grid-template-columns:minmax(0,1fr)}
  .stats-inner{grid-template-columns:repeat(2,minmax(0,1fr))}
  .stat:nth-child(2){border-right:none}
  .hero h1{font-size:28px}
}
@media (max-width:700px){
  .nav-links{display:none}
  .hero{padding:30px 16px 26px}
  main{padding:24px 16px 48px}
  .card{padding:18px 16px}
  form{grid-template-columns:minmax(0,1fr)}
  .pick-grid{grid-template-columns:minmax(0,1fr)}
  .pick-head{flex-direction:column;align-items:flex-start;gap:2px}
  details.advanced .inner{grid-template-columns:minmax(0,1fr)}
  .artifacts{grid-template-columns:minmax(0,1fr)}
  .actions .btn{flex:1 1 46%}
}

/* ---------- 布局 v2：等宽栅格 + 明确的垂直节奏 ----------
   修掉两类问题：① pre 的长行撑破栅格、盖到左栏文字和 KPI 条上；
   ② 用负 margin 让 KPI 压住 hero，窄屏时看起来像模块重叠。 */
:root{--max:1120px}
.nav-inner,.hero-inner,.stats,.main,footer{max-width:var(--max)}
.hero{padding:46px 24px 40px}
.hero-inner{grid-template-columns:minmax(0,1.08fr) minmax(0,.92fr);gap:44px;align-items:center}
.hero-inner>*{min-width:0}
.hero .sub{max-width:540px}
.cli{min-width:0;max-width:100%}
.cli pre{white-space:pre-wrap;overflow-wrap:anywhere;word-break:break-word;overflow:visible}
.stats{margin:18px auto 0}
.stats-inner{box-shadow:none}
.main{padding:20px 24px 6px}
.grid{display:grid;gap:16px;margin-bottom:16px;align-items:stretch}
.grid-a{grid-template-columns:minmax(0,1.5fr) minmax(0,1fr);align-items:start}
.grid-b{grid-template-columns:minmax(0,1.55fr) minmax(0,1fr)}
.card{min-width:0}
.card+.card{margin-top:0}
.rail{display:flex;flex-direction:column;gap:16px;min-width:0}
#progress-card{display:flex;flex-direction:column}
.foot-note{margin:14px 0 0;padding-top:12px;border-top:1px solid var(--line-soft);
  font-size:11.8px;color:#94A3B8;line-height:1.6}
.notes{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:18px;margin:6px 0 26px}
.note{border-left:2px solid var(--line);padding:2px 0 2px 12px;min-width:0}
.note b{display:block;font-size:13px;margin-bottom:2px}
.note span{display:block;font-size:12.4px;color:var(--muted);line-height:1.65}
@media (max-width:1080px){
  .hero-inner{grid-template-columns:minmax(0,1fr);gap:26px}
  .grid-a,.grid-b{grid-template-columns:minmax(0,1fr)}
  .notes{grid-template-columns:1fr;gap:12px}
  /* 单栏后 hero 的四个阶段横过来排，别拉成一长条 */
  .hero-steps ol{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));column-gap:22px}
  .hero-steps li{padding:9px 0}
  .hero-steps li:nth-last-child(-n+2){border-bottom:none}
}
@media (max-width:560px){
  .metrics{grid-template-columns:minmax(0,1fr)}
  .hero-steps ol{grid-template-columns:minmax(0,1fr)}
  .hero-steps li:nth-last-child(2){border-bottom:1px dashed var(--line-soft)}
}

/* ---------- 视觉：沿用 Travel-planner-agent 的 slate + indigo 令牌 ----------
   同一套底色/正文色/边框色与圆角阴影，两个项目看起来是一家的。 */
:root{
  --ink:#0F172A; --muted:#64748B; --line:#E2E8F0; --line-soft:#F1F5F9;
  --bg:#F8FAFC; --card:#FFFFFF; --brand:#4361EE; --brand-dark:#3730A3;
  --brand-soft:#EEF2FF; --ok:#15803D; --ok-soft:#DCFCE7; --warn:#B45309;
  --warn-soft:#FEF3C7; --danger:#DC2626; --danger-soft:#FEE2E2;
  --radius:14px;
  --shadow:0 4px 16px -2px rgba(15,23,42,.04), 0 1px 3px rgba(15,23,42,.03);
}
body{background:var(--bg)}
.hero{background:#fff}
.card,.stats-inner,.feature{box-shadow:var(--shadow);border-color:var(--line)}
.brand .mark{background:#1E293B}
input,.btn{border-radius:10px}
.btn.primary{background:linear-gradient(135deg,#4361EE 0%,#3B82F6 100%);
  box-shadow:0 4px 12px rgba(67,97,238,.22)}
.btn.primary:hover{background:linear-gradient(135deg,#4361EE 0%,#3B82F6 100%);filter:brightness(1.06)}
.btn.ghost{background:#fff;border-color:var(--line)}
.btn.ghost:hover{background:#F8FAFC}
.step,.feature .icon{background:var(--brand-soft);color:var(--brand)}
.pill.running{background:var(--brand-soft);color:var(--brand);border-color:#C7D2FE}
.btn-link{background:var(--brand-soft);color:var(--brand);border-color:#C7D2FE}
.btn-link:hover{background:#E0E7FF}
.runs th{background:#F8FAFC}

/* 数据源提示行：放在表单里"高级选项"之上，让"这一轮用哪些源"在提交前可见 */
/* 取数设置只留一行摘要 + 一个入口：真正的开关都在设置页，这里不再重复放同样的控件 */
.pref-line{grid-column:1/-1;display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 8px;
  margin:2px 0 0;padding-top:13px;border-top:1px dashed var(--line);
  font-size:12.3px;color:var(--muted)}
.pref-line b{font-weight:500;color:#475467}
.pref-line em{font-style:normal;color:#94A3B8;font-size:11.8px}
.pref-line a{margin-left:auto;font-size:12.2px;white-space:nowrap}
"""

JS = """
const $ = (id) => document.getElementById(id);
let job = null, timer = null, startedAt = null, elapsedTimer = null, logPinned = false;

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
  if($('priority')){ $('priority').value = (d.priority_citers || []).join(', '); }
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
    priority_citers: ($('priority') ? $('priority').value : '').split(/[,，;；\\n]/).map(s => s.trim()).filter(Boolean),
    name_variants: $('variants').value.split(/[,，;；]/).map(s => s.trim()).filter(Boolean),
    highly_cited_h_index: num('hindex'),
    stability_threshold: num('stab'),
  repr_mode: ($('rmode') || {}).value || 'score',
  repr_cut: num('rcut'),
  // 取数口径与判定口径由设置页统一管理，表单不再传；后端按 data/ui_settings.json 补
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
  if(p.stability_threshold && (p.stability_threshold < 0 || p.stability_threshold > 1)){ markInvalid('stab', true); return '代表作稳定率门槛需在 0 到 1 之间。'; }
  if(p.repr_cut != null && p.repr_mode === 'score' && (p.repr_cut < 0 || p.repr_cut > 30)){ markInvalid('rcut', true); return '分数门槛需在 0 到 30 之间。'; }
  if(p.repr_cut != null && p.repr_mode === 'rank' && (p.repr_cut < 1 || p.repr_cut > 20 || !Number.isInteger(p.repr_cut))){ markInvalid('rcut', true); return '前 N 名需是 1 到 20 的整数。'; }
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

function fmtDur(sec){
  if(sec == null || isNaN(sec)) return '';
  sec = Math.max(0, Math.round(sec));
  if(sec < 60) return sec + ' 秒';
  const m = Math.floor(sec / 60), s = sec % 60;
  if(m < 60) return s ? (m + ' 分 ' + s + ' 秒') : (m + ' 分钟');
  return Math.floor(m / 60) + ' 小时 ' + (m % 60) + ' 分';
}

const STAGE_UNIT = {read:'篇', collect:'篇', prepare:'篇', select:'篇'};
const COUNTER_PREF = {
  read: ['已定位语境', '已判读', '无全文'],
  collect: ['累计候选被引', '累计独立来源', '代表作'],
};

// 进度条只画真实进度：percent 由后端按阶段权重给出；没有快照就退回不确定态，
// 不用"已跑秒数"假装百分比。
function renderProgress(p, running){
  const bar = $('bar'), now = $('stage-now'), num = $('stage-num'), note = $('stage-note');
  const chips = document.querySelectorAll('#steps li');
  if(!p || p.percent == null){
    if(running){ bar.className = 'bar indeterminate'; now.textContent = '已启动，等待第一步进度…'; num.textContent = ''; }
    chips.forEach(li => li.className = '');
    if(running && !p){ note.textContent = ''; }
    return;
  }
  bar.className = 'bar';
  bar.firstElementChild.style.width = Math.max(0, Math.min(100, p.percent)) + '%';
  const idx = p.stage_index || 0, total = p.stage_total || 6;
  now.textContent = idx ? (idx + '/' + total + ' · ' + (p.stage_label || '')) : (p.status === 'done' ? '已完成' : '进行中');
  num.textContent = (p.percent != null ? p.percent.toFixed(0) + '%' : '');
  const keys = (p.stages || []).map(x => x.key);
  chips.forEach(li => {
    const k = li.getAttribute('data-stage');
    const pos = keys.indexOf(k) + 1;
    if(pos && pos < idx) li.className = 'done';
    else if(pos && pos === idx) li.className = 'now';
  });

  const bits = [];
  if(p.total){ bits.push('已处理 <b>' + p.done + '</b>/' + p.total + ' ' + (STAGE_UNIT[p.stage_key] || '项')); }
  // 只挑本阶段有意义的计数：召回看候选量，读全文看定位/判读数，其余按写入顺序取前两个。
  const c = p.counters || {};
  const pref = COUNTER_PREF[p.stage_key] || Object.keys(c);
  pref.filter(k => c[k] != null).slice(0, 2).forEach(k => bits.push(k + ' <b>' + c[k] + '</b>'));
  // 只用全局 ETA：阶段 ETA 由前几篇的脚步推，样本太小时会算出"还要一小时"这种假数。
  if(running && p.eta_seconds != null) bits.push('预计还需 <b>' + fmtDur(p.eta_seconds) + '</b>');
  // 已跑时长交给顶部那个每秒自增的计时器，这里不重复。省下的宽度留给本步进度。
  let line = bits.join(' · ');
  if(p.message){ line = line ? (line + '<br>' + p.message) : p.message; }
  if(p.note){ line += (line ? '<br>' : '') + '<span style="opacity:.8">' + p.note + '</span>'; }
  note.innerHTML = line;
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
  $('stage-now').textContent = '正在启动后台进程…';
  $('stage-num').textContent = '';
  $('stage-note').textContent = '阶段依次是：取数 → 选代表作 → 召回施引 → 读全文判读 → 聚合 → 出产物';
  document.querySelectorAll('#steps li').forEach(li => li.className = '');
  try{
    const r = await fetch('/api/start', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(payload)});
    const d = await r.json();
    if(d.error){ throw new Error(d.error); }
    job = d;
    job.id = d.job_id || d.out_dir;
    startedAt = Date.now();
    if(elapsedTimer){ clearInterval(elapsedTimer); }
    elapsedTimer = setInterval(tickElapsed, 1000);
    tickElapsed();
    setHint((d.reused ? '同一学者已有任务在跑，已接到那次运行上：' : '任务已启动：') + d.out_dir + '。后台联网抓取中，可保持页面打开看进度。', 'ok');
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
    const r = await fetch('/api/job?id=' + encodeURIComponent(job.id || job.out_dir));
    const d = await r.json();
    if(d.error){
      // 查不到任务时不要把界面判成"已退出"，那会把真正在跑的任务说成失败。
      setPill('warn', '状态未知');
      setHint(d.error, 'warn');
      $('log').textContent = '任务 ' + (job.id || job.out_dir) + ' 查不到；看板会自己刷新，也可以直接看 outputs 目录下的 run.log。';
      timer = setTimeout(poll, 6000);
      return;
    }
    $('log').textContent = d.log_tail || '(暂无输出)';
    // 首次有日志时把终端块滚进视野：演示/录屏要能同时看到进度和这一块最新输出
    if(d.log_tail && !logPinned){
      logPinned = true;
      const box = $('log').closest('.log-box');
      if(box){ box.scrollIntoView({block: 'nearest'}); }
    }
    $('st-decisions').textContent = d.decisions ?? 0;
    $('st-evidence').textContent = d.evidence ?? 0;
    renderProgress(d.progress, d.running);
    if(d.running){
      setPill('running', '抓取与判定中');
      $('elapsed').style.display = '';
    }else{
      const ok = d.exit_code === 0;
      finishPill(ok);
      $('elapsed').style.display = 'none';
      if(!ok && d.progress && d.progress.status === 'failed'){
        $('stage-now').textContent = '中止';
        $('stage-note').textContent = d.progress.message || '';
      }
      if(ok && d.dashboard_url){
        $('result').innerHTML =
          '<a class="btn-link" href="' + d.dashboard_url + '" target="_blank">打开交互看板 →</a>' +
          (d.report_url ? '<a class="btn-link" href="' + d.report_url + '" target="_blank">查看报告</a>' : '') +
          (d.video_url ? '<a class="btn-link" href="' + d.video_url + '" target="_blank">运行录像（mp4）</a>' : '') +
          (d.recording && d.recording.timelapse_url
            ? '<a class="btn-link" href="' + d.recording.timelapse_url + '" target="_blank">定长副本（mp4）</a>' : '');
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
  ['name','affiliation','homepage','orcid','year_from','year_to','focus','priority','variants','stab','rcut'].forEach(x => { $(x).value = ''; markInvalid(x, false); });
  $('hindex').value = 40;
  $('stab').value = 0.66;
  $('rcut').value = '';
  $('rmode').value = 'score';
  syncCut();
  setHint('已清空。填姓名 + 机构即可开跑；有主页或 ORCID 会更准。', '');
});
document.querySelector('form').addEventListener('keydown', (e) => {
  if(e.key === 'Enter'){ e.preventDefault(); $('start').click(); }
});
$('hindex').value = 40;
$('stab').value = 0.66;
$('rcut').value = '';
$('rmode').value = 'score';

// 入选口径与输入框的语义绑定：同一格既可能是分数门槛也可能是篇数，
// 不跟着切换提示就等于让人猜。留空一律落到后端的默认值（6.0 / 5）。
function syncCut(){
  const mode = ($('rmode') || {}).value || 'score';
  const cut = $('rcut'), tip = $('rcut-tip');
  if(!cut){ return; }
  if(mode === 'rank'){
    cut.placeholder = '5（留空=5）';
    if(tip){ tip.textContent = '按分数排序取前 N 名：1–20 的整数，留空取 5'; }
  } else if(mode === 'band'){
    cut.placeholder = '不用填';
    if(tip){ tip.textContent = '在分数断档处截断，篇数由数据决定，此项忽略'; }
  } else {
    cut.placeholder = '6.0（留空=6.0）';
    if(tip){ tip.textContent = '只收分数 ≥ 门槛的论文；门槛越高篇数越少'; }
  }
}
syncCut();
$('rmode').addEventListener('change', syncCut);
refreshRuns();
setInterval(refreshRuns, 15000);
// 任务从别处起跑（命令行、接口调用）时也能接回来：没有在跟的任务就每 5 秒探一次
setInterval(() => { if(!job){ reconnect(); } }, 5000);

// 刷新页面或换标签回来时，接回服务端仍在跑的那一次，别让进度显示成"未开始"。
async function reconnect(){
  if(job){ return; }
  try{
    const r = await fetch('/api/job');
    const d = await r.json();
    if(!d || !d.id){ return; }
    job = {id: d.id, out_dir: d.out_dir};
    setPill('running', '运行中');
    setHint((d.running ? '已接回正在运行的任务：' : '已接回最近一次任务（已结束）：') + d.out_dir, 'ok');
    poll();
  }catch(e){ /* 页面未通过本地服务打开时静默 */ }
}
reconnect();

// 代码块复制
document.querySelectorAll('.copy').forEach(btn => {
  btn.addEventListener('click', async () => {
    const text = btn.dataset.copy || '';
    try{ await navigator.clipboard.writeText(text); }
    catch(e){
      const ta = document.createElement('textarea');
      ta.value = text; document.body.appendChild(ta); ta.select();
      document.execCommand('copy'); ta.remove();
    }
    const old = btn.textContent;
    btn.textContent = '已复制';
    setTimeout(() => { btn.textContent = old; }, 1400);
  });
});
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
    settings = load_settings()
    on = [SOURCE_LABELS[k] for k, v in settings["sources"].items() if v]
    record_mode = settings.get("record_video", "off")
    record_html = (
        f'<span>录像 {html.escape(RECORD_LABEL.get(record_mode, "—"))}</span><em>·</em>'
        if record_mode != "off"
        else ""
    )
    scope_bits = ""
    for key, label in (("cache_mode_fulltext", "全文"), ("cache_mode_profile", "个人信息")):
        value = settings.get(key, "")
        if value:
            scope_bits += f'<span>{label} {html.escape(CACHE_LABEL.get(value, value))}</span><em>·</em>'
    pref_html = (
        "<b>本机取数设置</b>"
        f'<span>{html.escape(CACHE_LABEL.get(settings["cache_mode"], "—"))}</span><em>·</em>'
        f"{scope_bits}"
        f'<span>判定 {html.escape(LLM_LABEL.get(settings["llm_mode"], "—"))}</span><em>·</em>'
        f"{record_html}"
        f"<span>数据源 {len(on)}/{len(SOURCE_LABELS)}</span>"
        '<a href="/settings.html">修改设置 →</a>'
    )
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
    count = len(runs)
    last_evidence = max((int(r.get("evidence") or 0) for r in runs), default=0)
    # 示例看板入口跟着真实运行目录走：没有运行就不显示，目录被清掉也不会留死链。
    example = (
        f'<a class="btn ghost" href="/runs/{html.escape(runs[0]["name"])}/dashboard.html" '
        f'target="_blank" rel="noopener">查看最近一次看板</a>'
        if runs
        else ""
    )
    body = (
        BODY.replace("__ROWS__", rows)
        .replace("__LLM__", llm_state)
        .replace("__RUNCOUNT__", str(count))
        .replace("__LASTEVID__", str(last_evidence))
        .replace("__EXAMPLE__", example)
        .replace("__PREF__", pref_html)
        .replace("__SOURCECOUNT__", str(len(on)))
        .replace("__DEFAULT__", default_json)
        .replace("__JS__", JS)
    )
    return (
        "<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Citation Agent · 著名学者引用智能体</title>"
        f"<style>{CSS}</style></head>\n<body>\n{body}\n</body></html>"
    )
