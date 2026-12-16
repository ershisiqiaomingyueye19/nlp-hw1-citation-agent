"""快照与日志脱敏：密钥之外，个人邮箱也不能随交付物外流。"""

from __future__ import annotations

from citation_agent.utils.http import redact_secrets


def test_masks_api_key_and_mailto():
    url = "https://api.openalex.org/works?search=x&api_key=abc123&mailto=me@sjtu.edu.cn"
    masked = redact_secrets(url)
    assert "abc123" not in masked and "api_key=***" in masked
    assert "me@sjtu.edu.cn" not in masked and "mailto=***" in masked


def test_leaves_ordinary_urls_untouched():
    url = "https://api.semanticscholar.org/graph/v1/paper/abc?fields=title,year"
    assert redact_secrets(url) == url
