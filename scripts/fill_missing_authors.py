"""补齐 authors.csv 里两篇作者为空的文献，名字抄自 PDF 首页署名并逐字校验。

只做两件事：
1. 给 authors.csv 增加 authors_from 列（缺省 bibliographic_metadata）；
2. 为 chemdfm-07、websrc-02 写入 PDF 首页署名，authors_from=pdf_first_page。

写入前把每个名字在首页文本里断言一遍，防止手抄错行。
"""

from __future__ import annotations

import csv
import re
import shutil
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[1]
CITLIST = ROOT / "examples" / "manual" / "citlist"
AUTHORS = CITLIST / "authors.csv"

# 首页署名逐字抄录（顺序即署名顺序），脚本会逐个断言其在首页文本中出现。
BYLINES: dict[tuple[str, str], tuple[str, list[str]]] = {
    ("chemdfm", "7"): (
        "chemdfm_07_matverse-a-foundation-model-for.pdf",
        [
            "Xuanyu Zhu", "Qian Tan", "Bo Chen", "Jiaqing Xie", "Yang Han",
            "Mei Wu", "Wanhao Liu", "Xuanze Lin", "Yuchen Zhou", "Shijie Wang",
            "Biqing Qi", "Shixiang Tang", "Wenwei Zhang", "Tianfan Fu", "Kai Yu",
            "Lu Chen", "Yuqiang Li", "Xin Chen",
        ],
    ),
    ("websrc", "2"): (
        "websrc_02_treeagent-structure-aware-memory-agent.pdf",
        [
            "Wei Gu", "Weiwei Qi", "Jiajun Tang", "Tianhang Zheng",
            "Bo Chen", "Zhibo Zhang", "Jinfei Liu", "Kui Ren",
        ],
    ),
    # 以下 9 篇是重下修复后的截断文献，Crossref 题名对不上（相似度 <0.85），
    # 作者名按首页署名逐字抄，脚本仍逐个断言其在首页文本中出现。
    ("chemdfm", "17"): (
        "chemdfm_17_when-single-answer-is-not.pdf",
        [
            "Bogdan Zagribelnyy", "Ivan Ilin", "Maksim Kuznetsov", "Nikita Bondarev",
            "Mathieu Reymond", "Roman Schutski", "Thomas MacDougall", "Rim Shayakhmetov",
            "Zulfat Miftahutdinov", "Mikolaj Mizera", "Vladimir Aladinskiy",
            "Alex Aliper", "Alex Zhavoronkov",
        ],
    ),
    ("chemdfm", "2"): (
        "chemdfm_02_molrgen-a-training-and-evaluation.pdf",
        ["Philippe Formont", "Maxime Darrin", "Ismail Ben Ayed", "Pablo Piantanida"],
    ),
    ("lgesql", "6"): (
        "lgesql_06_evilink-multi-path-schema-linking.pdf",
        [
            "Huawei Zheng", "Sen Yang", "Zhaorui Yang", "Yuhui Zhang", "Haozhe Feng",
            "Haoxuan Li", "Xuan Yi", "Chao Hu", "Defeng Xie", "Chen Hou",
            "Danqing Huang", "Wei Chen", "Peng Chen", "Dazhen Deng",
        ],
    ),
    ("lgesql", "7"): (
        "lgesql_07_adaptive-elbow-graph-traversal-for.pdf",
        ["Fabio Picariello", "Salvatore Cipolla", "Susanna Bonura", "Vito Morreale"],
    ),
    ("websrc", "10"): (
        "websrc_10_vl-docir-a-benchmark-for.pdf",
        [
            "Simon Ott", "Yufan Chen", "Ruiping Liu", "Junwei Zheng", "Jiale Wei",
            "Di Wen", "Kunyu Peng", "Jiaming Zhang", "Rainer Stiefelhagen",
        ],
    ),
    ("websrc", "12"): (
        "websrc_12_cmdr-contextual-multimodal-document-retrieval.pdf",
        ["Ryota Tanaka", "Taku Hasegawa", "Kyosuke Nishida"],
    ),
    ("websrc", "13"): (
        "websrc_13_finerich-towards-holistic-fine-grained.pdf",
        ["Beibei Zhang", "Zongyi Li", "Jun Lan", "Zhiheng Li", "Huijia Zhu", "Weiqiang Wang"],
    ),
    ("websrc", "17"): (
        "websrc_17_ui-ug-2-advancing-mobile.pdf",
        [
            "Hao Yang", "Shuoyang Liu", "Xiaoyu Lin", "Zhou Fang", "Maji Huang",
            "Zhaosong Huang", "Ruichao Mao", "Teng Guo", "Hai Rao",
        ],
    ),
    ("websrc", "18"): (
        "websrc_18_disagree-to-prune-reallocating-visual.pdf",
        [
            "Yanchao Li", "Jiaqing Xie", "Ben Gao", "Yusu Zhang", "Beilun Wang",
            "Yanbo Wang", "Xiaohua Xu", "Zhongyu Huang", "Tianfan Fu", "Nanqing Dong",
        ],
    ),
}


def main() -> None:
    shutil.copyfile(AUTHORS, AUTHORS.with_name("authors.bak2.csv"))
    with AUTHORS.open(encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = list(reader.fieldnames or [])
        rows = list(reader)
    if "authors_from" not in fields:
        fields.append("authors_from")

    for (rep, idx), (pdf_name, names) in BYLINES.items():
        pdf = ROOT / "examples" / "manual" / "fulltext" / pdf_name
        text = re.sub(r"\s+", " ", PdfReader(str(pdf)).pages[0].extract_text() or "")
        for name in names:
            assert name in text, f"{pdf_name} 首页找不到 {name}"
        hit = [r for r in rows if r["rep"] == rep and r["idx"] == idx]
        assert len(hit) <= 1, f"{rep}-{idx} 在 authors.csv 里出现多行"
        if not hit:
            row = {k: "" for k in fields}
            row.update({"rep": rep, "idx": idx, "title": ""})
            rows.append(row)
            hit = [row]
        hit[0]["authors"] = ";".join(names)
        hit[0]["authors_from"] = "pdf_first_page"
        print(f"{rep}-{idx}: {len(names)} 位作者，全部在首页命中")

    for row in rows:
        if not row.get("authors_from"):
            row["authors_from"] = "bibliographic_metadata" if row.get("authors") else ""

    with AUTHORS.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    filled = sum(1 for r in rows if r.get("authors"))
    print(f"authors.csv 写回 {len(rows)} 行，其中 {filled} 行有作者名")


if __name__ == "__main__":
    main()