"""Markdown → 自包含 HTML。

只处理本项目报告用到的语法子集（标题/列表/表格/引用/代码块/行内强调），
不引外部依赖，产物可直接用浏览器打开并打印成 PDF。
"""

from __future__ import annotations

import html
import re

# ---------- HTML ----------

_CSS = """
:root{
  color-scheme:light;
  --ink:#101828; --ink-2:#2a3648; --muted:#667085; --faint:#98a2b3;
  --line:#e4e8f0; --azure:#2f6fed; --azure-dark:#1b47b8; --teal:#0e9488;
  --sans:"Inter","Segoe UI","Microsoft YaHei UI","Microsoft YaHei","PingFang SC","Noto Sans SC",system-ui,sans-serif;
  --mono:"JetBrains Mono","Cascadia Mono","Consolas",monospace;
}
*{box-sizing:border-box}
body{
  margin:0 auto;max-width:900px;padding:52px 32px 96px;
  font-family:var(--sans);font-size:15px;line-height:1.78;color:var(--ink);
  background:#fff;-webkit-font-smoothing:antialiased;
  counter-reset:h2;
}
p{margin:0 0 13px}
h1{
  margin:0 0 26px;font-size:27px;line-height:1.32;letter-spacing:-.02em;font-weight:700;
  padding:0 0 18px;border-bottom:1px solid var(--line);position:relative;
}
h1::before{content:"";position:absolute;left:0;bottom:-1px;width:118px;height:3px;border-radius:3px;
  background:linear-gradient(90deg,var(--azure),var(--teal))}
h2{
  counter-increment:h2;position:relative;margin:44px 0 16px;padding:0 0 0 40px;
  font-size:20px;line-height:1.45;letter-spacing:-.012em;font-weight:650;
}
h2::before{
  content:counter(h2);position:absolute;left:0;top:1px;
  width:27px;height:27px;border-radius:8px;display:grid;place-items:center;
  font-size:13px;font-weight:700;color:var(--azure-dark);
  background:linear-gradient(160deg,#eef4ff,#dfeaff);border:1px solid #d3e1fb;
  font-variant-numeric:tabular-nums;
}
h3{margin:28px 0 10px;font-size:16.5px;font-weight:650;color:var(--ink);letter-spacing:-.008em}
h4{margin:20px 0 6px;font-size:14.5px;font-weight:650;color:var(--ink-2)}
ul{padding-left:20px;margin:0 0 14px}
li{margin:3px 0}
strong{font-weight:650}
a{color:var(--azure-dark);text-decoration:none;border-bottom:1px solid rgba(47,111,237,.28)}
a:hover{border-bottom-color:var(--azure)}
code{background:#f4f6fa;border:1px solid #e9edf4;padding:1px 5px;border-radius:5px;
  font-family:var(--mono);font-size:12.6px;color:#243b61}
table{border-collapse:separate;border-spacing:0;width:100%;margin:14px 0 20px;font-size:13px;
  border:1px solid var(--line);border-radius:10px;overflow:hidden}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;vertical-align:top;text-align:left;
  word-break:keep-all}
th{background:#f7f9fc;font-size:12.2px;font-weight:650;color:var(--muted);letter-spacing:.02em;
  white-space:nowrap}
tbody tr:nth-child(even) td{background:#fcfdff}
tr:last-child td{border-bottom:none}
blockquote{margin:14px 0;padding:12px 16px;border-left:3px solid var(--azure);
  background:#f8fafd;border-radius:0 10px 10px 0;color:var(--ink-2)}
blockquote p:last-child{margin-bottom:0}
mark{background:linear-gradient(180deg,rgba(255,224,102,0) 14%,#ffe066 14%,#ffe066 86%,rgba(255,224,102,0) 86%);
  padding:0 2px;border-radius:3px;color:#3d2c00}
pre{background:#f7f9fc;border:1px solid var(--line);padding:13px 15px;border-radius:10px;
  overflow-x:auto;font-size:12.6px;line-height:1.7}
pre code{background:none;border:none;padding:0;font-size:12.6px}
hr{border:none;border-top:1px solid var(--line);margin:30px 0}
.weak{color:var(--faint)}
@page{margin:16mm 14mm}
@media print{
  body{max-width:none;padding:0;font-size:10.6pt;line-height:1.68}
  h2{margin-top:26px;page-break-after:avoid}
  h2{page-break-before:always}
  h2:first-of-type{page-break-before:auto}
  h3,h4{page-break-after:avoid}
  table,blockquote,pre,.evidence{page-break-inside:avoid}
  a{color:inherit;border-bottom:none}
  mark{background:#ffe066}
}
"""

_INLINE = (
    (re.compile(r"\*\*(.+?)\*\*"), r"<strong>\1</strong>"),
    (re.compile(r"`([^`]+)`"), r"<code>\1</code>"),
    (re.compile(r"==(.+?)=="), r"<mark>\1</mark>"),
    (re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)"), r'<a href="\2">\1</a>'),
)
# 裸 URL（含 #page=N）转成可点链接：报告里的"来源链接"要能一键跳到 PDF 对应页
_BARE_URL = re.compile(r"(?<![\"'>=])https?://[^\s<>\"）)]+")


def _inline(text: str) -> str:
    escaped = html.escape(text)
    for pattern, repl in _INLINE:
        escaped = pattern.sub(repl, escaped)
    escaped = _BARE_URL.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', escaped)
    return escaped


def markdown_to_html(markdown_text: str, *, title: str = "") -> str:
    """把报告 Markdown 转换成自包含 HTML（覆盖本项目用到的语法子集）。"""
    lines = markdown_text.splitlines()
    out: list[str] = []
    in_code = False
    in_ul = False
    table_rows: list[list[str]] = []

    def flush_table() -> None:
        nonlocal table_rows
        if not table_rows:
            return
        out.append("<table>")
        for index, row in enumerate(table_rows):
            tag = "th" if index == 0 else "td"
            cells = "".join(f"<{tag}>{_inline(cell.strip())}</{tag}>" for cell in row)
            out.append(f"<tr>{cells}</tr>")
        out.append("</table>")
        table_rows = []

    def close_list() -> None:
        nonlocal in_ul
        if in_ul:
            out.append("</ul>")
            in_ul = False

    for raw in lines:
        line = raw.rstrip()
        stripped = line.strip()

        if in_code:
            if stripped.startswith("```"):
                out.append("</code></pre>")
                in_code = False
            else:
                out.append(html.escape(raw))
            continue

        if stripped.startswith("<!--"):
            continue

        if stripped.startswith("```"):
            close_list()
            flush_table()
            out.append("<pre><code>")
            in_code = True
            continue

        if not stripped:
            close_list()
            flush_table()
            continue

        if stripped.startswith("|"):
            close_list()
            if re.match(r"^\|[\s:|-]+\|$", stripped):
                continue
            cells = [cell.replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", stripped.strip("|"))]
            table_rows.append(cells)
            continue

        flush_table()

        if stripped.startswith("#"):
            close_list()
            level = len(stripped) - len(stripped.lstrip("#"))
            out.append(f"<h{level}>{_inline(stripped[level:].strip())}</h{level}>")
        elif stripped.startswith(("- ", "* ")):
            if not in_ul:
                out.append("<ul>")
                in_ul = True
            out.append(f"<li>{_inline(stripped[2:])}</li>")
        elif stripped.startswith(">"):
            close_list()
            out.append(f"<blockquote>{_inline(stripped.lstrip('> '))}</blockquote>")
        else:
            close_list()
            out.append(f"<p>{_inline(stripped)}</p>")

    close_list()
    flush_table()
    if in_code:
        out.append("</code></pre>")

    body = "\n".join(out)
    page_title = html.escape(title or "学者引用影响力调研报告")
    return (
        "<!doctype html>\n<html lang=\"zh-CN\">\n<head>\n"
        "<meta charset=\"utf-8\">\n"
        f"<title>{page_title}</title>\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<style>{_CSS}</style>\n</head>\n<body>\n{body}\n</body>\n</html>\n"
    )


__all__ = ["markdown_to_html"]

