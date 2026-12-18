"""头衔名册：运行时从公开名册抓取“谁拥有此类头衔”。

为什么要单独一个模块：

1. 作业要求挖“被诺奖/图灵奖/院士/Fellow 正向引用”，而这类身份**只能靠名册核验**，
   靠 h-index 猜出来的“知名”不可回查。
2. 名册不能随仓库分发（会过期，也等于把答案写死）。所以配置里只放 URL 与解析器名，
   程序运行时下载、解析、合并，并把“抓了哪几份、各多少条”写进决策日志。
3. 只有名字没有机构的名册（如 ACL Wiki）不足以定人：同名的人太多。因此优先取
   Wikidata 的奖项目录，它带 employer（当选/当前单位），可以和引用文献首页的机构
   做交叉核对；ACL Wiki 名单用来补 Wikidata 覆盖不全的部分（无机构，只能标 name_only）。

网络失败或页面改版都不阻塞主流程：返回空列表并让调用方记一条“名单不可用”的决策。
"""

from __future__ import annotations

import html as html_lib
import re
import unicodedata
from typing import Any

from ..utils.http import HttpClient

ACL_FELLOWS_URL = "https://aclweb.org/aclwiki/ACL_Fellows"
WIKIDATA_SPARQL_URL = "https://query.wikidata.org/sparql"

# 作业点名的“诺奖/图灵奖/院士/Fellow”等公开奖项。Q-id 由 Wikidata 的
# wbsearchentities 核对（2026-12-17），写在这里是为了让 SPARQL 只需要一次往返；
# 配置里的 awards 可覆盖/追加，不要求每次改代码。
DEFAULT_AWARD_QIDS: dict[str, str] = {
    "Q59765913": "ACL Fellow",
    "Q18748042": "AAAI Fellow",
    "Q18748039": "ACM Fellow",
    "Q185667": "Turing Award",
    "Q111734": "IEEE Fellow",
    "Q5442484": "AAAS Fellow",
    "Q9384263": "Academician of the Chinese Academy of Sciences",
    "Q10873733": "Member of the Chinese Academy of Engineering",
    "Q38104": "Nobel Prize in Physics",
    "Q44585": "Nobel Prize in Chemistry",
    "Q80061": "Nobel Prize in Physiology or Medicine",
    "Q37922": "Nobel Prize in Literature",
    "Q47170": "Nobel Memorial Prize in Economic Sciences",
    "Q35637": "Nobel Peace Prize",
    "Q84606034": "Member of the National Academy of Engineering",
    "Q63315195": "Member of the National Academy of Sciences",
}

_PERSON_LINE = re.compile(r"^[A-Z][A-Za-z.\-']+(?:\s+[A-Z][A-Za-z.\-']+){1,3}$")
_YEAR_HEADING = re.compile(r"^(\d{4})\s+Fellows$")

# 名册里常见的非人名行（页面导航、表头），解析时直接丢掉
_NOISE = {
    "Contents",
    "Jump to navigation",
    "Jump to search",
    "ACL Fellows",
    "From ACL Wiki",
}


def _norm_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z\u4e00-\u9fff ]", " ", text.lower())
    return " ".join(text.split())


def _strip_tags(markup: str) -> list[str]:
    body = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", markup)
    body = re.sub(r"<[^>]+>", "\n", body)
    body = html_lib.unescape(body)
    return [line.strip() for line in body.split("\n") if line.strip()]


def parse_acl_fellows_html(markup: str, url: str = ACL_FELLOWS_URL) -> list[dict[str, Any]]:
    """解析 ACL Wiki 的 Fellows 页：按“2024 Fellows”小节收集人名。

    Wiki 页只有姓名与当选年份，没有机构。缺机构就没法排除同名，
    因此这些条目只作 name_only 使用（报告里与“机构已核对”分栏）。
    """
    records: list[dict[str, Any]] = []
    year = ""
    for line in _strip_tags(markup):
        heading = _YEAR_HEADING.match(line)
        if heading:
            year = heading.group(1)
            continue
        if not year or line in _NOISE:
            continue
        if not _PERSON_LINE.match(line):
            continue
        records.append(
            {
                "names": [line],
                "title": "ACL Fellow",
                "source": "ACL Fellows（ACL Wiki）",
                "url": url,
                "year": year,
                "affiliation_at_election": "",
            }
        )
    return records


def build_wikidata_query(award_qids: list[str]) -> str:
    """一次查完所有奖项：人名 + 奖项 + 当选时间 + 任职单位。

    不查 h-index/被引（Wikidata 没有可靠字段），声望指标仍走 OpenAlex。
    """
    values = " ".join(f"wd:{qid}" for qid in award_qids)
    return f"""
SELECT ?person ?personLabel ?awardLabel ?employerLabel ?date WHERE {{
  VALUES ?award {{ {values} }}
  ?person wdt:P31 wd:Q5; p:P166 ?statement .
  ?statement ps:P166 ?award .
  OPTIONAL {{ ?statement pq:P585 ?date }}
  OPTIONAL {{ ?person wdt:P108 ?employer }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en,zh". }}
}}
"""


def _year_of(value: str) -> str:
    match = re.match(r"(\d{4})", value or "")
    return match.group(1) if match else ""


def parse_wikidata_rows(payload: Any, url: str = WIKIDATA_SPARQL_URL) -> list[dict[str, Any]]:
    """把 SPARQL 结果转成名册条目。同一个人多单位时按单位各出一条，便于机构比对。"""
    rows = ((payload or {}).get("results") or {}).get("bindings") or []
    records: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        name = str(((row.get("personLabel") or {}).get("value")) or "").strip()
        if not name or re.fullmatch(r"Q\d+", name):
            continue  # 没有英文标签的条目只有 Q-id，无法与作者名比对
        award = str(((row.get("awardLabel") or {}).get("value")) or "").strip()
        employer = str(((row.get("employerLabel") or {}).get("value")) or "").strip()
        year = _year_of(str(((row.get("date") or {}).get("value")) or ""))
        person_qid = str(((row.get("person") or {}).get("value")) or "").rsplit("/", 1)[-1]
        key = (name, employer)
        if key in records:
            continue
        records[key] = {
            "names": [name],
            "title": award,
            "source": "Wikidata 奖项目录",
            "url": url,
            "person_qid": person_qid,
            "year": year,
            "affiliation_at_election": employer,
        }
    return list(records.values())


def fetch_registry_sources(
    specs: list[dict[str, Any]],
    http: HttpClient | None,
    *,
    timeout_note: str = "",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """按配置抓取名册。返回（条目, 每份名单的抓取报告）。

    spec 形如 `{"url": ..., "parser": "acl_fellow_html" | "wikidata_awards" | "json"}`，
    也接受纯 URL 字符串（按 json 处理，兼容旧配置）。
    """
    records: list[dict[str, Any]] = []
    report: list[dict[str, Any]] = []
    for raw in specs or []:
        spec = {"url": raw} if isinstance(raw, str) else dict(raw or {})
        url = str(spec.get("url") or "").strip()
        parser = str(spec.get("parser") or "json").strip()
        if not url:
            continue
        entry = {"url": url, "parser": parser, "count": 0, "status": "ok", "detail": ""}
        if http is None:
            entry.update(status="skipped", detail="无 HTTP 客户端（离线重放）")
            report.append(entry)
            continue
        try:
            if parser in {"acl_fellow_html", "html"}:
                markup = http.get_text(
                    url,
                    headers={
                        "Accept": "text/html,application/xhtml+xml",
                        "User-Agent": "Mozilla/5.0 (compatible; citation-agent/0.1)",
                    },
                )
                got = parse_acl_fellows_html(markup, url)
            elif parser == "wikidata_awards":
                award_qids = [str(q) for q in (spec.get("awards") or DEFAULT_AWARD_QIDS.keys())]
                query = build_wikidata_query(award_qids)
                payload = http.get_json(
                    url,
                    params={"query": query, "format": "json"},
                    headers={"Accept": "application/sparql-results+json"},
                )
                got = parse_wikidata_rows(payload, url)
            else:
                payload = http.get_json(url)
                got = payload.get("people", []) if isinstance(payload, dict) else payload
                got = list(got or [])
        except Exception as exc:  # noqa: BLE001 - 名单抓取失败不阻塞主流程
            entry.update(status="failed", detail=f"{type(exc).__name__}: {str(exc)[:120]}")
            report.append(entry)
            continue
        entry["count"] = len(got)
        entry["detail"] = timeout_note or ""
        records.extend(got)
        report.append(entry)
    return records, report
