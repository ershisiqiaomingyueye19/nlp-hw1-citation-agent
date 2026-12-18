"""在 100 条人工标注集上评测判定质量，输出 macro-F1、每类 P/R 与混淆矩阵。

标注集格式（JSONL，每行一条）：
{"id":"G001","section_title":"Method","context":"...","sentence":"...",
 "object":"method","function":"use","stance":"positive","category":"method_adopt"}

约定：context 至少包含 sentence；section_title 会拼进判定输入。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..schemas import (
    CitationPoint,
    ContextBundle,
    ContractError,
    require_fields,
)
from .classifier import CATEGORIES, FUNCTIONS, OBJECTS, STANCES, classify
from .metrics import (
    bootstrap_ci,
    confusion_matrix,
    label_accuracy,
    macro_f1,
    per_class_results,
)

REQUIRED = ("id", "context", "sentence", "object", "function", "stance", "category")

# 外部数据集的类别映射：把 SciCite / ACL-ARC 的原始标签映射到本项目的八类
LABEL_MAPPINGS: dict[str, dict[str, str]] = {
    "scicite": {
        "method": "method_adopt",
        "background": "background",
        "result": "result_positive",
    },
    "aclarc": {
        "uses": "method_adopt",
        "extends": "method_extend",
        "CompareOrContrast": "comparison",
        "background": "background",
        "motivation": "background",
        "future": "background",
    },
}

# 映射后类别对应的三维标签模板（用于从外部数据集构造 GoldItem）
CATEGORY_LABELS: dict[str, dict[str, str]] = {
    "method_adopt": {"object": "method", "function": "use", "stance": "neutral"},
    "method_extend": {"object": "method", "function": "extend", "stance": "positive"},
    "result_positive": {"object": "result", "function": "use", "stance": "positive"},
    "data_reuse": {"object": "data", "function": "use", "stance": "neutral"},
    "comparison": {"object": "method", "function": "compare", "stance": "neutral"},
    "background": {"object": "none", "function": "background", "stance": "neutral"},
    "negative": {"object": "method", "function": "use", "stance": "negative"},
    "unclear": {"object": "none", "function": "background", "stance": "unclear"},
}


@dataclass
class GoldItem:
    id: str
    context: str
    sentence: str
    section_title: str
    labels: dict[str, str]
    category: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "section_title": self.section_title,
            "context": self.context,
            "sentence": self.sentence,
            **self.labels,
            "category": self.category,
        }


def load_gold(path: str | Path) -> list[GoldItem]:
    items: list[GoldItem] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            require_fields(row, REQUIRED, "GoldItem")
            labels = {
                "object": str(row["object"]).lower(),
                "function": str(row["function"]).lower(),
                "stance": str(row["stance"]).lower(),
            }
            if labels["object"] not in OBJECTS:
                raise ContractError(f"GoldItem {row['id']} 的 object 非法: {labels['object']}")
            if labels["function"] not in FUNCTIONS:
                raise ContractError(f"GoldItem {row['id']} 的 function 非法: {labels['function']}")
            if labels["stance"] not in STANCES:
                raise ContractError(f"GoldItem {row['id']} 的 stance 非法: {labels['stance']}")
            category = str(row["category"]).lower()
            if category not in CATEGORIES:
                raise ContractError(f"GoldItem {row['id']} 的 category 非法: {category}")
            items.append(
                GoldItem(
                    id=str(row["id"]),
                    context=str(row["context"]),
                    sentence=str(row["sentence"]),
                    section_title=str(row.get("section_title", "")),
                    labels=labels,
                    category=category,
                )
            )
    if not items:
        raise ContractError(f"标注集为空: {path}")
    return items


def _norm_label(label: str) -> str:
    """标签归一：CompareOrContrast / compare_contrast / compare-or-contrast 统一成 compareorcontrast。"""
    return "".join(ch for ch in label.lower() if ch.isalnum())


_SCI_DATA_CUES = ("dataset", "data set", "corpus", "benchmark", "annotations", "evaluation set")


def load_external(path: str | Path, mapping: str) -> list[GoldItem]:
    """加载外部数据集子集（SciCite / ACL-ARC），按映射转成八类 GoldItem。

    输入 JSONL 每行至少含 text/context 与 label 字段；映射规则见 LABEL_MAPPINGS。
    SciCite 的 method 标签包含“只用其数据集”，命数据线索时映射为 data_reuse。
    """
    if mapping not in LABEL_MAPPINGS:
        raise ContractError(f"未知数据集映射: {mapping}")
    table = {_norm_label(key): value for key, value in LABEL_MAPPINGS[mapping].items()}
    items: list[GoldItem] = []
    with open(path, encoding="utf-8") as handle:
        for index, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            # SciCite 官方文件用 string/intent/sectionName，ACL-ARC 用 text/label：两种都认
            text = str(
                row.get("text") or row.get("context") or row.get("string") or row.get("sentence") or ""
            ).strip()
            raw_label = str(
                row.get("label") or row.get("category") or row.get("intent") or ""
            ).strip()
            if not text:
                continue
            category = table.get(_norm_label(raw_label), "unclear")
            if mapping == "scicite" and _norm_label(raw_label) == "method":
                lowered = text.lower()
                if any(cue in lowered for cue in _SCI_DATA_CUES):
                    category = "data_reuse"
            items.append(
                GoldItem(
                    id=str(row.get("id") or f"{mapping}-{index}"),
                    context=text,
                    sentence=str(row.get("sentence") or text),
                    section_title=str(row.get("section_title") or row.get("sectionName") or ""),
                    labels=dict(CATEGORY_LABELS[category]),
                    category=category,
                )
            )
    if not items:
        raise ContractError(f"外部标注集为空: {path}")
    return items


def build_bundle(item: GoldItem, *, use_section: bool = True, use_window: bool = True) -> ContextBundle:
    """把标注条目装成判定输入。

    use_section=False 用于"去章节脚手架"消融；use_window=False 用于"只给引用句"消融。
    """
    context = item.context if use_window else item.sentence
    point = CitationPoint(
        source_id=item.id,
        sentence_id=1,
        page=0,
        paragraph=0,
        char_start=0,
        char_end=len(item.sentence),
        section_title=item.section_title if use_section else "",
        is_approx=True,
        matched_ref_id="",
        sentence=item.sentence,
    )
    return ContextBundle(
        point=point,
        windows={"±1": context},
        used_level="±1",
        text=context,
    )


def evaluate_naive(gold: list[GoldItem], llm: Any) -> dict[str, Any]:
    """对照组：通用大模型单轮直接判，不给分类体系边界规则、示例与上下文脚手架。

    用来说明"分阶段流水线 + 显式边界规则"相对"直接问模型"的差距；
    标签空间相同（八类），只是提问方式退化成通用助手的一次性回答。
    """
    system = (
        "你是一名学术助理。给你一篇被引论文的题目和一篇后续论文里引用它的一句话，"
        "请判断这次引用属于哪一种：" + "、".join(CATEGORIES) + "。"
        '只输出 JSON：{"category": "<上述类别之一>", "reason": "<20 字内>"}'
    )
    gold_categories, pred_categories, errors = [], [], []
    for item in gold:
        user = f"引用句：{item.sentence}"
        try:
            payload = llm.chat_json(system, user)
            label = _norm_label(str(payload.get("category") or ""))
        except Exception:  # noqa: BLE001 - 对照组失败不应影响主评测
            label = "unclear"
        if label not in CATEGORIES:
            label = "unclear"
        gold_categories.append(item.category)
        pred_categories.append(label)
        if label != item.category:
            errors.append(
                {"id": item.id, "gold_category": item.category, "pred_category": label, "mode": "naive"}
            )
    class_results = per_class_results(gold_categories, pred_categories, CATEGORIES)
    ci_low, ci_high = bootstrap_ci(gold_categories, pred_categories, CATEGORIES)
    return {
        "n": len(gold),
        "mode": "naive_llm",
        "macro_f1": round(macro_f1(class_results), 4),
        "macro_f1_ci95": [round(ci_low, 4), round(ci_high, 4)],
        "quote_fidelity": None,
        "per_class": [result.to_dict() for result in class_results],
        "confusion_matrix": confusion_matrix(gold_categories, pred_categories, CATEGORIES),
        "errors": errors,
    }


def evaluate(
    gold: list[GoldItem],
    llm: Any | None = None,
    *,
    use_section: bool = True,
    use_window: bool = True,
    dataset: str = "",
) -> dict[str, Any]:
    """对标注集逐条判定并汇总指标。llm 不可用时自动走关键词基线。"""
    gold_categories = [item.category for item in gold]
    predictions = [
        classify(build_bundle(item, use_section=use_section, use_window=use_window), llm)
        for item in gold
    ]
    pred_categories = [judgment.category for judgment in predictions]
    mode = "llm" if (llm is not None and getattr(llm, "available", False)) else "heuristic"

    class_results = per_class_results(gold_categories, pred_categories, CATEGORIES)
    label_metrics = {
        dim: label_accuracy(
            [item.labels[dim] for item in gold],
            [judgment.labels.get(dim, "") for judgment in predictions],
        )
        for dim in ("object", "function", "stance")
    }
    errors = [
        {
            "id": item.id,
            "gold_category": item.category,
            "pred_category": judgment.category,
            "gold_labels": item.labels,
            "pred_labels": judgment.labels,
            "source": judgment.source,
            "reason": judgment.reason,
        }
        for item, judgment in zip(gold, predictions)
        if judgment.category != item.category
    ]
    # 关键词基线直接复制原句当短引，回查必然命中，该指标没有信息量 → 只对 LLM 判定报告
    quote_fidelity: float | None = None
    if mode == "llm":
        quote_fidelity = round(
            sum(
                1
                for item, judgment in zip(gold, predictions)
                if judgment.quote and judgment.quote in item.context
            )
            / len(gold),
            4,
        )
    ci_low, ci_high = bootstrap_ci(gold_categories, pred_categories, CATEGORIES)

    result = {
        "n": len(gold),
        "mode": mode,
        "macro_f1": round(macro_f1(class_results), 4),
        "macro_f1_ci95": [round(ci_low, 4), round(ci_high, 4)],
        "quote_fidelity": quote_fidelity,
        "per_class": [result.to_dict() for result in class_results],
        "label_accuracy": {key: round(value, 4) for key, value in label_metrics.items()},
        "confusion_matrix": confusion_matrix(gold_categories, pred_categories, CATEGORIES),
        "errors": errors,
    }
    if dataset:
        result["dataset"] = dataset
    return result


def run_ablations(gold: list[GoldItem], llm: Any | None = None) -> dict[str, dict[str, Any]]:
    """四组消融中可在评测集上直接跑的三组：去章节脚手架、只给引用句、换判定器。

    另加一组"通用大模型单轮"对照（naive_llm），用于和分阶段流水线比。
    """
    results: dict[str, dict[str, Any]] = {
        "baseline": evaluate(gold, llm),
        "no_section": evaluate(gold, llm, use_section=False),
        "no_window": evaluate(gold, llm, use_window=False),
    }
    if llm is not None and getattr(llm, "available", False):
        results["heuristic_ref"] = evaluate(gold, None)
        results["naive_llm"] = evaluate_naive(gold, llm)
    return results


def write_evaluation(result: dict[str, Any], out_dir: str | Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "eval_report.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def write_external_evaluations(
    results: dict[str, dict[str, Any]], out_dir: str | Path
) -> Path:
    """多个外部数据集分别评测后写一份分区报告，避免与主 gold 的八类分数混比。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "eval_external_report.json"
    payload = {
        "note": "SciCite / ACL-ARC 仅按对象-功能映射做外部对照，不与自标八类 gold 直接合并平均",
        "datasets": results,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def format_summary(result: dict[str, Any]) -> str:
    fidelity = result.get("quote_fidelity")
    fidelity_text = f"{fidelity:.4f}" if isinstance(fidelity, (int, float)) else "不适用（关键词基线不生成短引）"
    lines = [
        f"标注集规模: {result['n']} 条（{result['mode']} 模式）",
        f"类别 macro-F1: {result['macro_f1']:.4f} "
        f"[{result.get('macro_f1_ci95', [0, 0])[0]:.4f}, {result.get('macro_f1_ci95', [0, 0])[1]:.4f}] (95% bootstrap CI)",
        f"短引回查忠实度: {fidelity_text}",
        "每类指标:",
    ]
    for row in result["per_class"]:
        if row["support"] == 0 and row["predicted"] == 0:
            continue
        lines.append(
            f"  {row['label']:<16} P={row['precision']:.3f} "
            f"R={row['recall']:.3f} F1={row['f1']:.3f} "
            f"(support={row['support']}, pred={row['predicted']})"
        )
    acc = result["label_accuracy"]
    lines.append(
        f"维度准确率: object={acc['object']:.3f} "
        f"function={acc['function']:.3f} stance={acc['stance']:.3f}"
    )
    return "\n".join(lines)
