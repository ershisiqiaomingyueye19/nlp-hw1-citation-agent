"""Markdown → 自包含 HTML。

只处理本项目报告用到的语法子集（标题/列表/表格/引用/代码块/行内强调），
不引外部依赖，产物可直接用浏览器打开并打印成 PDF。
"""

from __future__ import annotations

import html
import re

# ---------- HTML ----------

_CSS = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0 auto; max-width: 980px; padding: 40px 28px 80px;
  font-family: "Noto Sans SC", "Source Han Sans SC", "PingFang SC", "Microsoft YaHei", sans-serif;
  line-height: 1.75; color: #1f2328; background: #fff; font-size: 15px;
}
h1 { font-size: 26px; border-bottom: 2px solid #d0d7de; padding-bottom: 10px; }
h2 { font-size: 21px; margin-top: 34px; border-left: 4px solid #0969da; padding-left: 10px; }
h3 { font-size: 17px; margin-top: 26px; color: #0b4f9e; }
h4 { font-size: 15px; margin: 18px 0 6px; color: #444; }
ul { padding-left: 22px; }
li { margin: 2px 0; }
code { background: #f3f4f6; padding: 1px 5px; border-radius: 4px; font-size: 13px; }
table { border-collapse: collapse; width: 100%; margin: 10px 0 18px; font-size: 13px; }
th, td { border: 1px solid #d0d7de; padding: 6px 8px; vertical-align: top; }
th { background: #f6f8fa; text-align: left; }
blockquote { margin: 10px 0; padding: 8px 14px; border-left: 4px solid #d0d7de; color: #57606a; background: #f6f8fa; }
pre { background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto; }
.weak { color: #8c959f; }
@media print {
  body { max-width: none; padding: 0; font-size: 11pt; }
  h2, h3 { page-break-after: avoid; }
  h2 { page-break-before: always; }
  h2:first-of-type { page-break-before: auto; }
  table, .evidence { page-break-inside: avoid; }
  a { color: inherit; text-decoration: none; }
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

