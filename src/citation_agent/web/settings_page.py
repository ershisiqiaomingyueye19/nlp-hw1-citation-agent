"""设置页：这台机器默认用哪些数据源、默认怎么取数。

整页是"左侧小导航 + 右侧分组面板 + 底部保存条"的形态：数据源、取数口径、判定调用
全在这一处，启动台只保留一行摘要和入口，不再重复放同样的下拉框。

页面只负责"把当前设置显示出来 + 把改动提交回去"；校验与落盘在 settings.py。
"""

from __future__ import annotations

import html
import json

from . import settings as ui
from .launcher import CSS

CACHE_LABELS = {
    "network": ("联网优先", "每个请求真发；失败才用旧缓存兜底，并标注来源。默认口径。"),
    "prefer-cache": ("缓存优先", "命中有未过期的缓存就不联网；省配额，但可能拿到 TTL 内的旧响应。"),
    "cache-only": (
        "仅用缓存",
        "不新发检索请求，直接用此前联网下载并落盘的论文数据（全文库 + 接口快照）；"
        "用了哪些、什么时候下的，逐条写在 cache_usage.json 里。",
    ),
    "off": ("纯联网", "不读不写任何缓存；用来验证“结果不是缓存替网络凑出来的”。"),
}

LLM_LABELS = (
    ("auto", "命中缓存就用", "未命中就真调模型。默认；判定结果与联网轮一致。"),
    ("live", "每轮真调模型", "跳过判定缓存，每条都调一次模型；论文数据仍可全走缓存。跑得久，但能证明模型真的在跑。"),
    ("cache-only", "只用缓存", "未命中按“未核验”降级，不调模型；用于复算已有判定。"),
)

RECORD_LABELS = (
    ("off", "不录", "默认。不产生额外文件，不多占 CPU。"),
    ("render", "按进度重绘", "把本轮真实的进度快照与日志逐帧画成 mp4（1280×720）。后台、锁屏、远程会话都能录。"),
    ("window", "录看板窗口", "按窗口抓帧：浏览器被别的窗口盖住、你照常干别的也能录，不抢桌面。窗口最小化时拿不到画面。"),
    ("screen", "抓主屏", "录人看到的整块屏幕；要独占桌面，抓不到时自动退回“按进度重绘”。"),
)


def _badge(row: dict) -> str:
    # 先判"这个源要不要密钥"，再判"配没配"：ORCID/DBLP/OpenCitations 本来就不需要，
    # 显示成"已配密钥"会让人以为配过什么东西。
    if not row.get("env"):
        return '<span class="badge"><span class="dot"></span>无需密钥</span>'
    if row.get("key_present"):
        return '<span class="badge ok"><span class="dot"></span>已配密钥</span>'
    return '<span class="badge warn"><span class="dot"></span>未配密钥</span>'


def _source_row(row: dict) -> str:
    checked = " checked" if row["enabled"] else ""
    return (
        '<div class="row">'
        '<div class="row-main">'
        f'<div class="row-title"><b>{html.escape(row["label"])}</b>{_badge(row)}</div>'
        f'<p class="row-desc">{html.escape(row["role"])}</p>'
        f'<p class="row-note">{html.escape(row["note"])}</p>'
        "</div>"
        '<label class="sw" title="启用 / 停用">'
        f'<input type="checkbox" class="src-toggle" data-key="{html.escape(row["key"])}"{checked}'
        f' aria-label="{html.escape(row["label"])}"><i></i></label>'
        "</div>"
    )


def _group_head(title: str, desc: str) -> str:
    return (
        '<div class="grp">'
        f'<h3>{html.escape(title)}</h3>'
        f'<p>{html.escape(desc)}</p>'
        "</div>"
    )


def _radio_row(name: str, value: str, label: str, desc: str, checked: bool) -> str:
    return (
        '<label class="row row-pick">'
        '<div class="row-main">'
        f'<div class="row-title"><b>{html.escape(label)}</b></div>'
        f'<p class="row-desc">{html.escape(desc)}</p>'
        "</div>"
        f'<input type="radio" name="{name}" value="{value}"{" checked" if checked else ""}>'
        "</label>"
    )


def _field_row(name: str, label: str, desc: str, value, *, unit: str, low: float, high: float) -> str:
    """数值项单独一行：录像时长这类参数填数字比选档位更直接。"""
    shown = "" if value in (None, "") else (f"{float(value):g}")
    return (
        '<div class="row">'
        '<div class="row-main">'
        f'<div class="row-title"><b>{html.escape(label)}</b></div>'
        f'<p class="row-desc">{html.escape(desc)}</p>'
        "</div>"
        f'<span class="num"><input type="number" name="{name}" min="{low:g}" max="{high:g}" step="1"'
        f' value="{shown}" aria-label="{html.escape(label)}"><em>{html.escape(unit)}</em></span>'
        "</div>"
    )


def _panel(pid: str, title: str, lead: str, rows: str, extra_head: str = "") -> str:    return (
        f'<section class="panel" id="{pid}">'
        f'<header><div class="panel-head"><h2>{title}</h2>{extra_head}</div>'
        f"<p>{lead}</p></header>"
        f'<div class="rows">{rows}</div>'
        "</section>"
    )


def render_settings_page() -> str:
    current = ui.load_settings()
    rows = ui.source_rows()
    enabled = sum(1 for row in rows if row["enabled"])
    total = len(rows)

    source_rows = "".join(_source_row(row) for row in rows)
    def scope_rows(name: str, value: str) -> str:
        head = _radio_row(
            name,
            "",
            "跟随上面的总口径",
            "不单独指定时用总口径，跟以前完全一样。",
            value == "",
        )
        return head + "".join(
            _radio_row(name, mode, label, desc, value == mode)
            for mode, (label, desc) in CACHE_LABELS.items()
        )

    cache_rows = "".join(
        _radio_row("cache_mode", mode, label, desc, current["cache_mode"] == mode)
        for mode, (label, desc) in CACHE_LABELS.items()
    )
    fulltext_rows = scope_rows("cache_mode_fulltext", current.get("cache_mode_fulltext", ""))
    profile_rows = scope_rows("cache_mode_profile", current.get("cache_mode_profile", ""))
    llm_rows = "".join(
        _radio_row("llm_mode", mode, label, desc, current["llm_mode"] == mode)
        for mode, label, desc in LLM_LABELS
    )
    record_rows = "".join(
        _radio_row("record_video", mode, label, desc, current.get("record_video", "off") == mode)
        for mode, label, desc in RECORD_LABELS
    )

    cache_label = CACHE_LABELS.get(current["cache_mode"], ("—", ""))[0]
    llm_label = {mode: label for mode, label, _d in LLM_LABELS}.get(current["llm_mode"], "—")
    record_label = {mode: label for mode, label, _d in RECORD_LABELS}.get(
        current.get("record_video", "off"), "—"
    )

    payload = json.dumps(
        {
            "sources": {key: bool(current["sources"].get(key)) for key in ui.SOURCE_KEYS},
            "cache_mode": current["cache_mode"],
            "cache_mode_fulltext": current.get("cache_mode_fulltext", ""),
            "cache_mode_profile": current.get("cache_mode_profile", ""),
            "llm_mode": current["llm_mode"],
            "record_video": current.get("record_video", "off"),
            "record_target_seconds": current.get("record_target_seconds", 0),
            "record_result_seconds": current.get("record_result_seconds", 8),
            "record_hold_seconds": current.get("record_hold_seconds", 5),
            "record_log_overlay": bool(current.get("record_log_overlay", True)),
            "read_max_per_target": int(current.get("read_max_per_target", 0) or 0),
            "llm_prefilter": bool(current.get("llm_prefilter", False)),
            "llm_batch_size": int(current.get("llm_batch_size", 1) or 1),
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    body = f"""<nav class="nav"><div class="nav-inner">
  <a class="brand" href="/launcher.html"><span class="mark">CA</span><span>Citation Agent<em>学者引用影响力智能体</em></span></a>
  <span class="nav-links">
    <a href="/launcher.html">返回启动台</a>
    <a href="/docs/methodology.md">口径文档</a>
  </span>
</div></nav>

<div class="set-hero">
  <h1>运行设置</h1>
  <p>这一台机器的默认取数方式。改完保存即对之后每一次分析生效；单次运行仍可用命令行参数覆盖。</p>
</div>

<main class="set-wrap">
  <aside class="set-nav">
    <a href="#src" class="on"><span>数据源</span><i id="nav-count">{enabled}/{total}</i></a>
    <a href="#cache"><span>论文数据怎么取</span></a>
    <a href="#llm"><span>判定调用</span></a>
    <a href="#rec"><span>运行录像</span></a>
    <a href="#how"><span>生效方式</span></a>
  </aside>

  <div class="set-panels">
    {_panel(
        "src",
        "数据源",
        "关掉的源一次请求都不会发：候选召回、施引枚举、按 DOI 补计数、身份核验里该源的分支全部跳过，"
        "决策日志与 run_meta 会写明“本轮没启用哪些源”，不会把少数据说成“检索为空”。",
        source_rows,
        f'<span class="counter">已启用 <b id="src-count">{enabled}/{total}</b></span>',
    )}
    {_panel(
        "cache",
        "论文数据怎么取",
        "总口径与两段细口径分开：总口径管没单独指定的部分；论文全文下载、个人信息获取可以各走各的。"
        "默认“联网优先”：每次请求真发，失败才用旧缓存兜底并在产物里标注来源。",
        _group_head("总口径", "没被下面两段单独指定时，全部按这一条走。")
        + cache_rows
        + _group_head(
            "相关论文全文下载",
            "检索、施引枚举、PDF 全文、引文上下文都在这一段。选“仅用缓存”时先把本地全文库盘一遍，"
            "盘不到的篇目直接收口成“无全文”，不会逐篇再向接口试探。",
        )
        + fulltext_rows
        + _group_head(
            "读取额度",
            "额度按“真的取到正文”的篇数算，不按候选标题算：拿不到正文的（付费墙、只有摘要片段、"
            "下到的 PDF 与标题不符）不占额度，满额后才跳过这篇代表作后面的候选。联网取与本地全文库都同样记一篇。",
        )
        + _field_row(
            "read_max_per_target",
            "每篇代表作读全文上限",
            "每篇代表作最多取到多少篇施引文献的正文；0 表示不限，读到多少算多少。",
            current.get("read_max_per_target", 0),
            unit="篇",
            low=0,
            high=200,
        )
        + _group_head(
            "个人信息获取",
            "作者档案、ORCID/DBLP 发表记录、机构页、头衔名册。只想省全文流量、但仍要核准引用者身份时，"
            "这里可以单独留成联网优先。",
        )
        + profile_rows,
        f'<span class="counter">当前 <b>{html.escape(cache_label)}</b></span>',
    )}
    {_panel(
        "llm",
        "判定调用",
        "只控制“判定引用性质”这一步怎么请求模型；不改变判定规则与打分公式。",
        llm_rows
        + _group_head(
            "本地预筛选",
            "语境里既没有目标论文的标题词、也没有“作者-年份”与引用标记时，不花一次模型调用，"
            "直接记 unclear 并把原因写进证据表。开了跑得更快，会跳过这类边角语境；默认关闭。",
        )
        + (
            '<label class="row row-pick">'
            '<div class="row-main">'
            '<div class="row-title"><b>开启本地预筛选</b></div>'
            '<p class="row-desc">只省调用次数，不改判定规则：被跳过的条目仍在证据表里，状态是 unclear，'
            "报告与看板都看得到。</p>"
            "</div>"
            f'<input type="checkbox" name="llm_prefilter"'
            f'{" checked" if current.get("llm_prefilter", False) else ""}>'
            "</label>"
        )
        + _group_head(
            "批量判定",
            "把同一篇代表作的多条候选合并进一次请求。模型端点按分钟限流，合并能把“每分钟 11 条候选”"
            "提到“每分钟 11×N 条候选”；某一条解析失败会自动退回逐条重判，不影响证据完整性。",
        )
        + _field_row(
            "llm_batch_size",
            "一次请求合并几条候选",
            "1 表示逐条判定，与原来完全一致；调大只减少请求次数，判定规则与校验路径一字未改。",
            current.get("llm_batch_size", 1),
            unit="条",
            low=1,
            high=10,
        ),
        f'<span class="counter">当前 <b>{html.escape(llm_label)}</b></span>',
    )}
    {_panel(
        "rec",
        "运行录像",
        "把这一轮运行录成 <code>run_recording.mp4</code>，落在本轮输出目录；运行结束后在启动台与任务状态里直接给出播放入口。录像只记录过程，不参与判定。",
        record_rows
        + _group_head(
            "片尾与副本",
            "三项都可以单独关掉。定长副本按等距抽帧另存一份，原片照旧保留；片尾切到本轮结果页，"
            "录的是服务真实吐出的页面；日志条把 run.log 的实时尾部压在画面底部。",
        )
        + _field_row(
            "record_target_seconds",
            "另存定长副本",
            "把整段压到此时长（秒），多出一份 run_recording_<时长>s.mp4；0 表示不做。",
            current.get("record_target_seconds", 0),
            unit="秒",
            low=0,
            high=3600,
        )
        + _field_row(
            "record_result_seconds",
            "片尾展示结果页",
            "运行结束后另开一个后台窗口打开本轮结果页并录这么久；只对「录看板窗口」生效，0 关闭。",
            current.get("record_result_seconds", 8),
            unit="秒",
            low=0,
            high=60,
        )
        + _field_row(
            "record_hold_seconds",
            "片尾定帧停留",
            "最后一帧原样停住这么久再结束；只闪一帧看不清，默认 5 秒。定长副本里片尾整段保留，不参与抽帧。",
            current.get("record_hold_seconds", 5),
            unit="秒",
            low=0,
            high=60,
        )
        + (
            '<label class="row row-pick">'
            '<div class="row-main">'
            '<div class="row-title"><b>画面叠加运行日志</b></div>'
            '<p class="row-desc">窗口/抓屏模式下，把 <code>run.log</code> 的实时尾部压一条在画面底部，'
            "画面本身就能说明这一轮在跑什么；重绘模式本来就有日志，不受此项影响。</p>"
            "</div>"
            f'<input type="checkbox" name="record_log_overlay"'
            f'{" checked" if current.get("record_log_overlay", True) else ""}>'
            "</label>"
        ),
        f'<span class="counter">当前 <b>{html.escape(record_label)}</b></span>',
    )}
    {_panel(
        "how",
        "生效方式",
        "设置存在本机，不进仓库；清理缓存与重装都不影响，删掉即回到默认。",
        '<div class="row"><div class="row-main">'
        '<div class="row-title"><b>存放位置</b></div>'
        '<p class="row-desc"><code>data/ui_settings.json</code>，普通 JSON，可直接删除或手改；'
        "缺失或写坏时按默认值启动。</p>"
        "</div></div>"
        '<div class="row"><div class="row-main">'
        '<div class="row-title"><b>优先级</b></div>'
        '<p class="row-desc">设置页 &lt; 命令行：<code>--cache-mode</code> / <code>--llm-mode</code> / '
        "<code>--enable-source</code> / <code>--disable-source</code> 只在单次运行里覆盖，不改这份设置。</p>"
        "</div></div>"
        '<div class="row"><div class="row-main">'
        '<div class="row-title"><b>Clarivate Web of Science</b>'
        '<span class="badge warn"><span class="dot"></span>未联调</span></div>'
        '<p class="row-desc">需要机构订阅密钥（<code>.env</code> 的 <code>CLARIVATE_API_KEY</code>）。'
        "未配密钥时勾选也不会发出请求，程序会记一条“缺密钥、跳过”，不会伪造成功。</p>"
        "</div></div>",
    )}
  </div>

  <div class="savebar">
    <span class="state" id="save-state">已保存</span>
    <button id="reset" class="btn ghost" type="button">恢复默认</button>
    <button id="save" class="btn primary" type="button" disabled>保存更改</button>
  </div>
</main>

<footer><span>设置只影响取数范围与缓存口径，不改判定规则与打分公式。</span>
  <span class="sep">·</span><a href="/launcher.html">启动台</a></footer>
<script>const INITIAL = {payload};</script>
<script>
const $ = (s, r) => (r || document).querySelector(s);
const all = (s, r) => Array.from((r || document).querySelectorAll(s));
const saveBtn = $('#save'), resetBtn = $('#reset'), stateEl = $('#save-state');
let saved = INITIAL;

function payload(){{
  const sources = {{}};
  all('.src-toggle').forEach(el => {{ sources[el.dataset.key] = el.checked; }});
  const cm = $('input[name=cache_mode]:checked');
  const cf = $('input[name=cache_mode_fulltext]:checked');
  const cp = $('input[name=cache_mode_profile]:checked');
  const lm = $('input[name=llm_mode]:checked');
  const rv = $('input[name=record_video]:checked');
  const clip = $('input[name=record_target_seconds]');
  const tail = $('input[name=record_result_seconds]');
  const hold = $('input[name=record_hold_seconds]');
  const overlay = $('input[name=record_log_overlay]');
  const cap = $('input[name=read_max_per_target]');
  const pf = $('input[name=llm_prefilter]');
  const bs = $('input[name=llm_batch_size]');
  return {{sources: sources, cache_mode: cm ? cm.value : 'network', llm_mode: lm ? lm.value : 'auto',
    cache_mode_fulltext: cf ? cf.value : '',
    cache_mode_profile: cp ? cp.value : '',
    record_video: rv ? rv.value : 'off',
    record_target_seconds: clip && clip.value !== '' ? Number(clip.value) : 0,
    record_result_seconds: tail && tail.value !== '' ? Number(tail.value) : 8,
    record_hold_seconds: hold && hold.value !== '' ? Number(hold.value) : 5,
    record_log_overlay: overlay ? overlay.checked : true,
    read_max_per_target: cap && cap.value !== '' ? Number(cap.value) : 0,
    llm_prefilter: pf ? pf.checked : false,
    llm_batch_size: bs && bs.value !== '' ? Number(bs.value) : 1}};
}}

function refresh(){{
  const now = payload();
  const on = Object.values(now.sources).filter(Boolean).length;
  const total = all('.src-toggle').length;
  $('#src-count').textContent = on + '/' + total;
  $('#nav-count').textContent = on + '/' + total;
  if(on === 0){{
    stateEl.className = 'state dirty';
    stateEl.textContent = '至少要留一个数据源';
    saveBtn.disabled = true;
    return;
  }}
  const dirty = JSON.stringify(now) !== JSON.stringify(saved);
  stateEl.className = 'state' + (dirty ? ' dirty' : '');
  stateEl.textContent = dirty ? '有未保存的更改' : '已保存';
  saveBtn.disabled = !dirty;
}}

document.addEventListener('change', (e) => {{
  if(e.target.matches('.src-toggle, input[name=cache_mode], input[name=cache_mode_fulltext],'
    + ' input[name=cache_mode_profile], input[name=llm_mode], input[name=record_video],'
    + ' input[name=record_target_seconds], input[name=record_result_seconds],'
    + ' input[name=record_hold_seconds],'
    + ' input[name=record_log_overlay], input[name=read_max_per_target],'
    + ' input[name=llm_prefilter], input[name=llm_batch_size]')){{ refresh(); }}
}});

async function post(body){{
  const r = await fetch('/api/settings', {{
    method: 'POST', headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify(body)
  }});
  const d = await r.json();
  if(!r.ok || d.error){{ throw new Error(d.error || ('HTTP ' + r.status)); }}
  return d;
}}

saveBtn.addEventListener('click', async () => {{
  saveBtn.disabled = true;
  try{{
    await post(payload());
    location.reload();
  }}catch(e){{
    stateEl.className = 'state dirty';
    stateEl.textContent = '保存失败：' + e.message;
    saveBtn.disabled = false;
  }}
}});

resetBtn.addEventListener('click', async () => {{
  resetBtn.disabled = true;
  try{{
    await post({{reset: true}});
    location.reload();
  }}catch(e){{
    stateEl.className = 'state dirty';
    stateEl.textContent = '恢复默认失败：' + e.message;
    resetBtn.disabled = false;
  }}
}});

// 左侧导航跟随滚动高亮：面板多，点到哪看到哪
const links = all('.set-nav a');
const panels = links.map(a => $(a.getAttribute('href')));
function spy(){{
  let index = 0;
  panels.forEach((el, i) => {{
    if(el && el.getBoundingClientRect().top <= 120){{ index = i; }}
  }});
  links.forEach((a, i) => a.classList.toggle('on', i === index));
}}
window.addEventListener('scroll', spy, {{passive: true}});
spy();
</script>"""

    extra = """
.set-hero{max-width:1160px;margin:0 auto;padding:26px 24px 0}
.set-hero h1{margin:0 0 6px;font-size:21px;letter-spacing:-.01em}
.set-hero p{margin:0;color:var(--muted);font-size:12.8px;line-height:1.65;max-width:760px}
.set-wrap{max-width:1160px;margin:0 auto;padding:20px 24px 96px;
  display:grid;grid-template-columns:186px minmax(0,1fr);gap:26px;align-items:start}
.set-nav{position:sticky;top:76px;display:flex;flex-direction:column;gap:2px}
.set-nav a{display:flex;align-items:center;justify-content:space-between;gap:8px;
  padding:8px 11px;border-radius:8px;color:var(--muted);font-size:12.8px}
.set-nav a:hover{background:#f2f5f8;color:var(--ink);text-decoration:none}
.set-nav a.on{background:#eef4ff;color:var(--brand);font-weight:600}
.set-nav i{font-style:normal;font-size:11.5px;color:var(--muted)}
.set-nav a.on i{color:var(--brand)}
.set-panels{min-width:0}
.panel{background:#fff;border:1px solid var(--line);border-radius:12px;margin-bottom:16px;overflow:hidden}
.panel>header{padding:16px 20px 14px;border-bottom:1px solid #eef1f4}
.panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;flex-wrap:wrap}
.panel-head h2{margin:0;font-size:15px;letter-spacing:-.01em}
.panel>header p{margin:6px 0 0;color:var(--muted);font-size:12.3px;line-height:1.65}
.counter{font-size:11.8px;color:var(--muted)}
.counter b{color:var(--ink);font-weight:650}
.grp{padding:12px 20px 8px;background:#f7f9fc;border-top:1px solid #eef1f4}
.grp:first-child{border-top:0}
.grp h3{margin:0;font-size:12.9px;letter-spacing:.01em}
.grp p{margin:3px 0 0;font-size:11.8px;color:#7b8794;line-height:1.6;max-width:760px}
.row{display:flex;align-items:flex-start;gap:18px;padding:13px 20px;border-top:1px solid #f0f3f6}
.row:first-child{border-top:0}
.row:hover{background:#fafcff}
.row-main{flex:1;min-width:0}
.row-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.row-title b{font-size:13.2px}
.row-desc{margin:3px 0 0;font-size:12.4px;color:#57606a;line-height:1.6}
.row-note{margin:3px 0 0;font-size:11.5px;color:#94a3b8;line-height:1.55}
.row-pick{cursor:pointer;align-items:center}
.row-pick input{width:17px;height:17px;flex:none;accent-color:var(--brand);cursor:pointer}
.num{display:flex;align-items:center;gap:6px;flex:none;margin-top:2px}
.num input{width:88px;padding:5px 8px;border:1px solid var(--line);border-radius:7px;font:inherit;
  font-size:12.6px;text-align:right;background:#fff;color:var(--ink)}
.num input:focus{outline:2px solid rgba(9,105,218,.2);border-color:var(--brand)}
.num em{font-style:normal;font-size:11.8px;color:var(--muted)}
.sw{position:relative;display:block;flex:none;width:36px;height:21px;margin-top:2px;cursor:pointer}
.sw input{position:absolute;opacity:0;width:0;height:0}
.sw i{display:block;width:36px;height:21px;border-radius:999px;background:#cfd8e3;transition:background .18s}
.sw i::after{content:"";position:absolute;top:2.5px;left:2.5px;width:16px;height:16px;border-radius:50%;
  background:#fff;box-shadow:0 1px 3px rgba(15,35,60,.3);transition:transform .18s}
.sw input:checked + i{background:var(--brand)}
.sw input:checked + i::after{transform:translateX(15px)}
.sw input:focus-visible + i{box-shadow:0 0 0 3px rgba(9,105,218,.2)}
.savebar{grid-column:2;position:sticky;bottom:14px;display:flex;align-items:center;gap:10px;
  padding:11px 14px;border:1px solid var(--line);border-radius:12px;background:rgba(255,255,255,.95);
  backdrop-filter:blur(8px);box-shadow:0 10px 28px rgba(15,35,60,.1)}
.savebar .state{margin-right:auto;font-size:12.5px;color:var(--muted)}
.savebar .state.dirty{color:var(--warn)}
.savebar .state.ok{color:var(--ok)}
.btn:disabled{opacity:.5;cursor:not-allowed}
code{background:#f1f5f9;border-radius:4px;padding:1px 5px;font-size:11.8px}
@media (max-width:900px){
  .set-wrap{grid-template-columns:1fr;gap:14px}
  .set-nav{position:static;flex-direction:row;overflow-x:auto;gap:6px;padding-bottom:2px}
  .set-nav a{white-space:nowrap}
  .savebar{grid-column:1;position:static}
}
"""
    return (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>运行设置 · Citation Agent</title>"
        f"<style>{CSS}{extra}</style></head>\n<body>\n{body}\n</body></html>"
    )
