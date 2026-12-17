"""GROBID 连通性与产出质量自检（不依赖 Docker / 不依赖 citation_agent 包）。

用途：不管 GROBID 是 Docker 镜像、源码 `gradlew run` 还是别人给的服务，
装好之后先用本脚本确认"跑起来了、而且给的是 citation_agent 真正需要的东西"，
再去跑整轮 run，避免用一轮十几分钟的运行去验证服务是否可用。

    python tools/grobid_smoke.py --url http://127.0.0.1:8070 --pdf path/to/paper.pdf

输出四项关键指标，与 src/citation_agent/fulltext/grobid.py 的启用条件逐条对应：
  1. /api/isalive 返回 true        —— tei_resolver 里 grobid_enabled 的前提
  2. processFulltextDocument 200   —— 单篇 PDF 能否解析（不是"服务活着"就够）
  3. <p> 段落数 > 0                —— looks_like_tei() 要求正文非空，否则会退回 PyMuPDF
  4. <ref type="biblio" target=#…> —— tei_has_biblio_anchors() 要求有锚点，否则定位落空
另附 <pb> 页码数：GROBID 8.x/9.x 不输出分页，缺页码时由 paginate.py 用 PyMuPDF 补，
这里若为 0 属正常，不算失败。
"""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import requests

TEI_NS = "http://www.tei-c.org/ns/1.0"
BIBLIO_TYPES = {"bibr", "biblio", "bibliography", "reference"}
OPTIONS = {
    "consolidateHeader": "0",
    "consolidateCitations": "0",
    "generateTeiCoordinates": "ref,biblio",
}


def main() -> int:
    ap = argparse.ArgumentParser(description="GROBID 自检")
    ap.add_argument("--url", default="http://127.0.0.1:8070")
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--timeout", type=float, default=180.0)
    args = ap.parse_args()

    base = args.url.rstrip("/")
    pdf = Path(args.pdf)
    ok = True

    # 1) 存活探测
    try:
        alive = requests.get(f"{base}/api/isalive", timeout=10)
        text = alive.text.strip().lower()
        print(f"[1] isalive: HTTP {alive.status_code} body={text!r}")
        ok &= alive.status_code == 200 and text == "true"
    except Exception as exc:  # noqa: BLE001 - 自检脚本，任何异常都只报不抛
        print(f"[1] isalive: 连接失败 {type(exc).__name__}: {exc}")
        return 1

    if not pdf.is_file():
        print(f"[2] 跳过解析：找不到 PDF {pdf}")
        return 2

    # 2) 单篇解析
    with pdf.open("rb") as fh:
        resp = requests.post(
            f"{base}/api/processFulltextDocument",
            files={"input": (pdf.name, fh, "application/pdf")},
            data=OPTIONS,
            timeout=args.timeout,
        )
    print(f"[2] processFulltextDocument: HTTP {resp.status_code}, {len(resp.content)} B")
    if resp.status_code != 200:
        print(f"    响应前 200 字：{resp.text[:200]}")
        return 1

    # 3)/4) 解析产出
    try:
        root = ET.fromstring(resp.content)
    except ET.ParseError as exc:
        print(f"[3] TEI 非法 XML：{exc}")
        return 1
    paras = root.findall(f".//{{{TEI_NS}}}p")
    anchors = [
        r for r in root.iter(f"{{{TEI_NS}}}ref")
        if r.get("type") in BIBLIO_TYPES and (r.get("target") or "").startswith("#")
    ]
    pages = list(root.iter(f"{{{TEI_NS}}}pb"))
    print(f"[3] 段落 <p>: {len(paras)}  （0 则 looks_like_tei() 为假，会退回 PyMuPDF）")
    print(f"[4] 文献锚点 <ref type=biblio>: {len(anchors)}  （0 则定位落空，只能记 no_biblio_anchors）")
    print(f"[i] 分页 <pb>: {len(pages)}  （0 属正常，页码由 paginate.py 用 PyMuPDF 补）")

    ok &= bool(paras) and bool(anchors)
    print("结论：" + ("可用，可以把 GROBID_URL 写进配置" if ok else "服务活着但产出不达标，别急着开开关"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
