# -*- coding: utf-8 -*-
"""看 ACL Wiki 页面 strip 后的行序列，确认解析器到底能命中什么。"""
import sys

import httpx

sys.path.insert(0, "src")
from citation_agent.judgment.titles import _strip_tags, parse_acl_fellows_html  # noqa: E402

UA = "Mozilla/5.0 (compatible; citation-agent/0.1; +mailto:10581528@qq.com)"
for ua in (UA, "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"):
    r = httpx.get("https://aclweb.org/aclwiki/ACL_Fellows", headers={"User-Agent": ua}, timeout=30)
    lines = _strip_tags(r.text)
    recs = parse_acl_fellows_html(r.text)
    print("=== UA:", ua[:28], "status", r.status_code, "len", len(r.text), "lines", len(lines), "records", len(recs))
    print("  前 40 行:", lines[:40])
    heads = [ln for ln in lines if "Fellow" in ln][:10]
    print("  含 Fellow 的行:", heads)
