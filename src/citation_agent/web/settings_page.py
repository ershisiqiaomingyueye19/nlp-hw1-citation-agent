"""设置页：选数据源、选取数口径，存成 data/ui_settings.json。

页面只负责"把当前设置显示出来 + 把改动提交回去"；真正的校验与落盘在 settings.py。
样式复用启动台的 CSS，两页看起来是一套东西。
"""

from __future__ import annotations

import html
import json

from . import settings as ui
from .launcher import CSS

CACHE_LABELS = {
    "network": ("联网优先", "每个请求真发；失败才用旧缓存兜底，并标注来源。作业要求的默认口径。"),
    "prefer-cache": ("缓存优先", "命中有未过期的缓存就不联网；省配额，但可能拿到 TTL 内的旧响应。"),
    "cache-only": ("仅用缓存", "一个请求都不发；断网演示用。报告会注明本轮未联网，不能当真实运行提交。"),
    "off": ("纯联网", "不读不写任何缓存；用来验证“结果不是缓存替网络凑出来的”。"),
}

SOURCE_KEYS = ("openalex", "semantic_scholar", "crossref", "orcid", "dblp", "opencitations", "clarivate")


def _source_item(row: dict) -> str:
    # 先判"这个源要不要密钥"，再判"配没配"：ORCID/DBLP/OpenCitations 本来就不需要，
    # 显示成"已配密钥"会让人以为配过什么东西。
    if not row.get("env"):
        badge = '<span class="badge"><span class="dot"></span>无需密钥</span>'
    elif row.get("key_present"):
        badge = '<span class="badge ok"><span class="dot"></span>已配密钥</span>'
    else:
        badge = '<span class="badge warn"><span class="dot"></span>未配密钥</span>'
    checked = " checked" if row["enabled"] else ""
    return (
        '<label class="src-row">'
        f'<input type="checkbox" class="src-toggle" data-key="{html.escape(row["key"])}"{checked}>'
        '<span class="src-main">'
        f'<b>{html.escape(row["label"])}</b>{badge}'
        f'<em>{html.escape(row["role"])}</em>'
        f'<span class="src-note">{html.escape(row["note"])}</span>'
        "</span></label>"
    )


def render_settings_page() -> str:
    current = ui.load_settings()
    rows = ui.source_rows()
    sources_html = "".join(_source_item(row) for row in rows)
    cache_html = "".join(
        f'<label class="pick-row"><input type="radio" name="cache_mode" value="{mode}"'
        f'{" checked" if current["cache_mode"] == mode else ""}>'
        f'<span><b>{label}</b><em>{desc}</em></span></label>'
        for mode, (label, desc) in CACHE_LABELS.items()
    )
    llm_html = "".join(
        f'<label class="pick-row"><input type="radio" name="llm_mode" value="{mode}"'
        f'{" checked" if current["llm_mode"] == mode else ""}>'
        f"<span><b>{label}</b><em>{desc}</em></span></label>"
        for mode, label, desc in (
            ("auto", "命中缓存就用", "未命中就真调模型。默认；判定结果与联网轮一致。"),
            ("cache-only", "只用缓存", "未命中按“未核验”降级；完全断网演示用。"),
        )
    )
    payload = json.dumps(current, ensure_ascii=False).replace("</", "<\\/")
    body = f"""<nav class="nav"><div class="nav-inner">
  <a class="brand" href="/launcher.html"><span class="mark">CA</span><span>Citation Agent<em>学者引用影响力智能体</em></span></a>
  <span class="nav-links">
    <a href="/launcher.html">返回启动台</a>
    <a href="/docs/methodology.md">口径文档</a>
  </span>
</div></nav>

<main class="main" style="padding-top:28px">
  <section class="card" style="max-width:880px">
    <h2><span class="step">§</span>运行设置</h2>
    <p class="lead">选这一台机器默认用哪些数据源、默认怎么取数。设置立即生效于之后启动的每一次分析，
      单次运行的命令行参数仍可再覆盖。存在 <code>data/ui_settings.json</code>，可直接删除或手改。</p>

    <h3 class="sec-h">数据源</h3>
    <div class="src-list">{sources_html}</div>
    <p class="tip" style="margin:8px 0 18px">关掉的源一次请求都不会发：候选召回、施引枚举、按 DOI 补计数、身份核验里该源的分支全部跳过，
      决策日志与 run_meta 会写明“本轮没启用哪些源”，不会把少数据说成“检索为空”。</p>

    <h3 class="sec-h">论文数据怎么取</h3>
    <div class="pick-list">{cache_html}</div>

    <h3 class="sec-h">判定调用</h3>
    <div class="pick-list">{llm_html}</div>

    <div class="actions" style="margin-top:18px">
      <button id="save" class="btn primary" type="button">保存设置</button>
      <a class="btn ghost" href="/launcher.html">返回启动台</a>
    </div>
    <div id="msg" class="alert" style="display:none"></div>
    <p class="foot-note">说明：Clarivate Web of Science 需要机构订阅密钥（.env 的 CLARIVATE_API_KEY）。
      未配密钥时勾选也不会发出请求，程序会记一条“缺密钥、跳过”，不会伪造成功。</p>
  </section>
</main>

<footer><span>设置只影响取数范围与缓存口径，不改判定规则与打分公式。</span>
  <span class="sep">·</span><a href="/launcher.html">启动台</a></footer>
<script>const INITIAL = {payload};</script>
<script>
const msg = document.getElementById('msg');
function show(text, kind){{
  msg.textContent = text;
  msg.className = 'alert' + (kind ? ' ' + kind : '');
  msg.style.display = 'block';
}}
document.getElementById('save').addEventListener('click', async () => {{
  const sources = {{}};
  document.querySelectorAll('.src-toggle').forEach(el => {{ sources[el.dataset.key] = el.checked; }});
  const cache = (document.querySelector('input[name=cache_mode]:checked') || {{}}).value || 'network';
  const llm = (document.querySelector('input[name=llm_mode]:checked') || {{}}).value || 'auto';
  try {{
    const r = await fetch('/api/settings', {{
      method:'POST', headers:{{'Content-Type':'application/json'}},
      body: JSON.stringify({{sources, cache_mode: cache, llm_mode: llm}})
    }});
    const d = await r.json();
    if (d.error) {{ throw new Error(d.error); }}
    show('已保存。之后启动的分析会按这份设置取数。', 'ok');
  }} catch (e) {{
    show('保存失败：' + e.message, 'error');
  }}
}});
</script>"""
    extra = """
.sec-h{margin:20px 0 8px;font-size:14px;font-weight:650}
.src-list{display:grid;gap:8px}
.src-row{display:flex;gap:10px;align-items:flex-start;border:1px solid var(--line);border-radius:10px;
  padding:10px 12px;background:#fff;cursor:pointer}
.src-row:hover{border-color:var(--brand)}
.src-row input{width:15px;height:15px;margin-top:3px;flex:none;accent-color:var(--brand)}
.src-main{display:flex;flex-wrap:wrap;align-items:center;gap:8px;min-width:0}
.src-main b{font-size:13.5px}
.src-main em{font-style:normal;font-size:12.5px;color:var(--muted);flex:1 1 100%}
.src-note{font-size:11.8px;color:#94a3b8;flex:1 1 100%}
.pick-list{display:grid;gap:8px}
.pick-row{display:flex;gap:10px;align-items:flex-start;border:1px solid var(--line);border-radius:10px;
  padding:9px 12px;background:#fff;cursor:pointer}
.pick-row:hover{border-color:var(--brand)}
.pick-row input{width:15px;height:15px;margin-top:3px;flex:none;accent-color:var(--brand)}
.pick-row>span{min-width:0;flex:1 1 auto}
.pick-row b{font-size:13px}
.pick-row em{display:block;font-style:normal;font-size:12.2px;color:var(--muted);line-height:1.55}
code{background:#f1f5f9;border-radius:4px;padding:1px 5px;font-size:12px}
"""
    return (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>运行设置 · Citation Agent</title>"
        f"<style>{CSS}{extra}</style></head>\n<body>\n{body}\n</body></html>"
    )
