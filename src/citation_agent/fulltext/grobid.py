"""GROBID 服务客户端：PDF → TEI XML。

只有 ``fulltext.grobid_url`` 非空时才启用。任何失败（服务未启动、超时、非 200、
返回非法 XML）一律返回 ``None`` 并记日志，由调用方退回 PyMuPDF 纯文本兜底，
**绝不中断整轮 run**——这对应作业要求里"接口限流、下载失败或解析异常属于技术限制，
如实说明其对结论范围的影响即可"。
"""

from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

from .parser import BIBLIO_REF_TYPES

logger = logging.getLogger(__name__)

TEI_NS = "http://www.tei-c.org/ns/1.0"
PROCESS_ENDPOINT = "/api/processFulltextDocument"

# GROBID 请求参数：只要 ref 与 biblio 的坐标，够回填页码/位置，又不把响应撑大
GROBID_OPTIONS = {
    "consolidateHeader": "0",
    "consolidateCitations": "0",
    "generateTeiCoordinates": "ref,biblio",
}


def looks_like_tei(text: str) -> bool:
    """判断响应是否为可用的 TEI：合法 XML、根为 TEI、带 body 且至少一个段落。

    要求 ``<p>`` 存在，是为了避免"结构解析成功但正文为空"的 TEI 顶掉
    PyMuPDF 兜底——宁可退回纯文本，也不要拿一份空正文去判定。
    """
    if not text or "<TEI" not in text:
        return False
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        return False
    tag = root.tag.split("}")[-1]
    if tag != "TEI":
        return False
    if root.find(f".//{{{TEI_NS}}}body") is None:
        return False
    return root.find(f".//{{{TEI_NS}}}p") is not None


def tei_has_biblio_anchors(tei_text: str) -> bool:
    """TEI 里是否存在 ``<ref type="biblio">`` 锚点。

    没有锚点意味着 GROBID 没能把正文 callout 连到参考文献条目，
    此时定位必定落空，需要在覆盖统计里单列，不能当成"没引用"。
    """
    try:
        root = ET.fromstring(tei_text.encode("utf-8"))
    except ET.ParseError:
        return False
    for ref in root.iter(f"{{{TEI_NS}}}ref"):
        if ref.get("type") in BIBLIO_REF_TYPES and (ref.get("target") or "").startswith("#"):
            return True
    return False


class GrobidClient:
    """极简 GROBID 客户端。同步、带有限重试，失败即降级。"""

    def __init__(
        self,
        url: str = "",
        timeout: int = 120,
        retries: int = 1,
        user_agent: str | None = None,
    ) -> None:
        self.base_url = (url or "").strip().rstrip("/")
        self.timeout = timeout
        self.retries = max(0, int(retries))
        if not user_agent:
            contact = os.getenv("CONTACT_EMAIL") or os.getenv("OPENALEX_MAILTO") or ""
            user_agent = f"citation-agent/0.1 (mailto:{contact})" if contact else "citation-agent/0.1"
        self.user_agent = user_agent

    @property
    def enabled(self) -> bool:
        return bool(self.base_url)

    @property
    def endpoint(self) -> str:
        """允许 ``grobid_url`` 直接写到端点，也允许只给服务根地址。"""
        if self.base_url.endswith("processFulltextDocument"):
            return self.base_url
        return f"{self.base_url}{PROCESS_ENDPOINT}"

    def pdf_to_tei(self, pdf_path: str | Path) -> str | None:
        """把 PDF 交给 GROBID，返回 TEI 文本；任何异常都返回 None。"""
        if not self.enabled:
            return None
        path = Path(pdf_path)
        if not path.exists() or not path.is_file():
            logger.warning("GROBID 跳过：PDF 不存在 %s", path)
            return None

        last_error = ""
        for attempt in range(self.retries + 1):
            try:
                with path.open("rb") as handle:
                    response = requests.post(
                        self.endpoint,
                        files={"input": (path.name, handle, "application/pdf")},
                        data=GROBID_OPTIONS,
                        timeout=self.timeout,
                        headers={"User-Agent": self.user_agent},
                    )
            except requests.RequestException as exc:
                last_error = str(exc)
                logger.warning("GROBID 请求失败 (%s/%s): %s", attempt + 1, self.retries + 1, exc)
                continue

            if response.status_code >= 400:
                logger.warning("GROBID 返回 %s，放弃转换", response.status_code)
                return None

            text = response.text or ""
            if looks_like_tei(text):
                return text
            logger.warning("GROBID 响应不是合法 TEI（长度 %s），放弃转换", len(text))
            return None

        logger.warning("GROBID 重试耗尽：%s", last_error)
        return None
