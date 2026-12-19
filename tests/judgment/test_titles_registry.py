"""头衔名册解析：ACL Wiki（只有姓名）与 Wikidata（带任职单位）。"""

from citation_agent.judgment.identity import title_registry_from_payload
from citation_agent.judgment.titles import (
    build_award_query,
    build_wikidata_query,
    parse_acl_fellows_html,
    parse_wikidata_rows,
)

ACL_HTML = """
<html><body>
<p>The ACL Fellows program has been established in 2011.</p>
<div id="mw-content-text">
<ul><li><a href="#">2024 Fellows</a></li>
<li>Dan Roth</li>
<li>Rada Mihalcea</li>
</ul>
<ul><li><a href="#">2022 Fellows</a></li>
<li>Maosong Sun</li>
</ul>
</div>
</body></html>
"""


def test_parse_acl_fellows_keeps_name_and_year():
    records = parse_acl_fellows_html(ACL_HTML, "https://example.org/fellows")
    names = [r["names"][0] for r in records]
    assert names == ["Dan Roth", "Rada Mihalcea", "Maosong Sun"]
    assert records[0]["year"] == "2024"
    assert records[2]["year"] == "2022"
    assert records[0]["affiliation_at_election"] == ""


def test_parse_acl_fellows_ignores_navigation_text():
    records = parse_acl_fellows_html(ACL_HTML)
    assert all("Contents" not in r["names"][0] for r in records)


def test_wikidata_rows_carry_employer_for_affiliation_check():
    payload = {
        "results": {
            "bindings": [
                {
                    "personLabel": {"value": "Dan Roth"},
                    "awardLabel": {"value": "ACL Fellow"},
                    "employerLabel": {"value": "University of Pennsylvania"},
                    "date": {"value": "2012-01-01T00:00:00Z"},
                },
                {
                    # 没有英文标签的条目只有 Q-id，无法与作者名比对
                    "personLabel": {"value": "Q6501396"},
                    "awardLabel": {"value": "ACL Fellow"},
                },
            ]
        }
    }
    records = parse_wikidata_rows(payload)
    assert len(records) == 1
    assert records[0]["affiliation_at_election"] == "University of Pennsylvania"
    assert records[0]["year"] == "2012"
    registry = title_registry_from_payload(records)
    assert registry["dan roth"][0]["title"] == "ACL Fellow"


def test_query_covers_every_award_id():
    query = build_wikidata_query(["Q1", "Q2"])
    assert "wd:Q1" in query and "wd:Q2" in query
    assert "P166" in query and "P108" in query


def test_single_award_query_binds_award_variable():
    """单项查询必须自己 BIND 奖项变量。

    2026-12-18 的 bug：只写 ps:P166 wd:Q…，?awardLabel 根本没绑定，
    返回的每一行 awardLabel 都是空的 → 名册里只剩姓名、机构字段全丢，
    于是所有头衔都判成 no_affiliation（看板上“头衔核实 0%”）。
    """
    query = build_award_query("Q59765913")
    assert "BIND(wd:Q59765913 AS ?award)" in query
    assert "P496" in query and "LIMIT" in query


def test_rows_without_award_label_are_dropped():
    payload = {
        "results": {
            "bindings": [
                {"personLabel": {"value": "Dan Roth"}, "employerLabel": {"value": "UPenn"}},
                {
                    "personLabel": {"value": "Dan Roth"},
                    "awardLabel": {"value": "ACL Fellow"},
                    "employerLabel": {"value": "University of Pennsylvania"},
                },
            ]
        }
    }
    records = parse_wikidata_rows(payload)
    assert len(records) == 1
    assert records[0]["title"] == "ACL Fellow"
