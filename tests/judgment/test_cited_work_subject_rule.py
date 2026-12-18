"""正向类别主语规则：介绍被引论文自己的句子不算本文采用/扩展。

回归样例来自 live_1218_titles4 的 E002 与 E175，两句主语都是被引论文，
却被 LLM 判成 method_extend；E009 同为 method_extend，但主语是本文，必须保留。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from citation_agent.judgment.classifier import (  # noqa: E402
    Judgment,
    demote_cited_work_description,
)


def make(category: str, quote: str) -> Judgment:
    return Judgment(
        labels={"object": "method", "function": "extend", "stance": "positive"},
        category=category,
        quote=quote,
        reason="llm",
        source="llm",
    )


def test_author_year_subject_is_demoted():
    judgment = make(
        "method_extend",
        "Cao et al. (2021) further improve relations modeling by line graph neural networks.",
    )
    assert demote_cited_work_description(judgment) is True
    assert judgment.category == "background"
    assert judgment.labels["function"] == "background"
    assert judgment.extra["subject_rule"] == "cited_work_description"
    assert judgment.extra["subject_rule_from"] == "method_extend"


def test_numbered_reference_subject_is_demoted():
    judgment = make(
        "method_extend",
        "In [69], multidimensional attention is used to extend graph attention networks "
        "for dialogue state tracking.",
    )
    assert demote_cited_work_description(judgment) is True
    assert judgment.category == "background"


def test_first_person_subject_is_kept():
    judgment = make(
        "method_extend",
        "Since LGESQL is originally developed for single-turn setting, we extend LGESQL "
        "to contextdependent setting.",
    )
    assert demote_cited_work_description(judgment) is False
    assert judgment.category == "method_extend"


def test_proposed_method_subject_is_kept():
    judgment = make(
        "method_adopt",
        "The proposed model adopts Cao et al. (2021) as the backbone and adds a reranker.",
    )
    assert demote_cited_work_description(judgment) is False
    assert judgment.category == "method_adopt"


def test_non_method_categories_are_untouched():
    judgment = make(
        "background",
        "Cao et al. (2021) further improve relations modeling by line graph neural networks.",
    )
    assert demote_cited_work_description(judgment) is False
    assert judgment.category == "background"
