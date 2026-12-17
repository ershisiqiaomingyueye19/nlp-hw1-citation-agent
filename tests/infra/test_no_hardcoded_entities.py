"""作业硬性要求的回归测试：结论只能来自运行时抓取与配置输入。

程序里不得出现学者姓名、论文标题、DOI、ORCID 这类"答案"——一旦写死，
换个人跑同一份代码就会失效，也等于把结论提前塞进代码。这里做三层反向检查：

1. 配置文件里的学者身份标识（姓名、署名词形、ORCID）不得出现在 src 下；
2. 源码里不得出现真实 DOI / ORCID / Semantic Scholar 作者 ID 字面量；
3. 源码里不得出现目标学者的机构名（机构别名属输入，应写在 yaml 里）。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from citation_agent.paths import PROJECT_ROOT

ROOT = PROJECT_ROOT
SRC = ROOT / "src"
CONFIG = ROOT / "configs/chenlu.yaml"

_DOI = re.compile(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+", re.I)
_ORCID = re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b")
_S2_AUTHOR = re.compile(r"/author/\d{4,}")
# 允许两类"非实体"字面量：
# 1) 出版商 DOI 前缀（以 / 结尾，如 10.18653/v1/）：这是路由规则，不指向任何论文；
# 2) 保留的占位 DOI（10.0000/…）与全零 ORCID 模板：只用于探针和输入框提示。
_DOI_PREFIX_SUFFIXES = ("/",)
_DOI_PLACEHOLDER = "10.0000/"
# arXiv 的 DOI 前缀不是以 / 结尾，但同样是路由规则（10.48550/arXiv.<id>）
_DOI_PREFIX_EXACT = {"10.48550/arxiv."}
_ORCID_PLACEHOLDER = re.compile(r"^0{4}-0{4}-0{4}-0{3}[0X]$")


def _sources() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8")) or {}


def test_scholar_identity_absent_from_source() -> None:
    scholar = _config().get("scholar") or {}
    needles = [
        scholar.get("name"),
        *(scholar.get("name_variants") or []),
        scholar.get("orcid"),
    ]
    needles = [str(n).strip() for n in needles if str(n or "").strip()]
    assert needles, "配置里应至少有姓名或 ORCID，否则这条检查没有意义"
    hits = [
        f"{path.relative_to(ROOT)}: {needle}"
        for path in _sources()
        for needle in needles
        if needle in path.read_text(encoding="utf-8")
    ]
    assert not hits, "学者身份标识不得出现在源码里：" + "; ".join(hits)


def test_scholar_affiliation_absent_from_source() -> None:
    scholar = _config().get("scholar") or {}
    affiliation = str(scholar.get("affiliation") or "").strip()
    if not affiliation:
        return
    hits = [
        str(path.relative_to(ROOT))
        for path in _sources()
        if affiliation in path.read_text(encoding="utf-8")
    ]
    assert not hits, "机构名属于输入，应写在配置里：" + ", ".join(hits)


def test_no_hardcoded_paper_or_author_identifiers() -> None:
    hits: list[str] = []
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        for match in _DOI.finditer(text):
            value = match.group(0)
            if (
                value.startswith(_DOI_PLACEHOLDER)
                or value.endswith(_DOI_PREFIX_SUFFIXES)
                or value.lower() in _DOI_PREFIX_EXACT
            ):
                continue
            hits.append(f"{path.relative_to(ROOT)}: DOI {value}")
        for match in _ORCID.finditer(text):
            if _ORCID_PLACEHOLDER.match(match.group(0)):
                continue
            hits.append(f"{path.relative_to(ROOT)}: ORCID {match.group(0)}")
        for match in _S2_AUTHOR.finditer(text):
            hits.append(f"{path.relative_to(ROOT)}: S2 作者 ID {match.group(0)}")
    assert not hits, "源码里不得写死论文/作者标识：" + "; ".join(hits[:10])
