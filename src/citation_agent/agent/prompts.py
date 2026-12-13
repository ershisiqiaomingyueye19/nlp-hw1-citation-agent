"""提示词。判定与复核分离：同一模型、两次不同角色的调用，不是两个 agent。"""

from __future__ import annotations

from ..schemas import ContextBundle

CLASSIFY_SYSTEM = """你是学术引用关系标注员。只输出 JSON，不要解释。
给定章节标题与引用上下文，标注三个维度：
- object: method / data / result / none
- function: use / extend / compare / background
- stance: positive / neutral / negative / unclear
同时给出短引 quote：必须逐字取自给定上下文，不得改写、不得补全。
若上下文不足以判断，object=none、function=background、stance=unclear。

边界规则（务必遵守）：
1. 采用了被引方法、未做实质改动 → object=method, function=use（method_adopt）。
2. 采用但做了改进、扩展、加模块或新损失 → object=method, function=extend（method_extend）。
3. 只用了被引论文的数据集/语料/标注/评测集，没有采用其方法 → object=data, function=use（data_reuse）。
4. 作为基线比较，且没有指出对方下降 → object=method, function=compare（comparison）。
5. 比较时明确指出对方变差、失败、局限 → stance=negative（negative），不是 comparison。
6. 只说“相关工作/近年来/已有研究”而没有具体采用或比较 → object=none, function=background（background）。
7. 只写“见 [x]/详见/参考文献”而无实质内容 → stance=unclear（unclear）。
8. 正面评价被引论文的结果/效果，但未采用其方法 → object=result, stance=positive（result_positive）。
9. 只是客观介绍被引数据集/模型的构成、目的（如“该数据集把网页截图与 HTML 配对”），既没采用也没比较 → object=data, function=background, stance=neutral（background），不要给 unclear。

示例：
- “We adopt their encoder as the backbone.” → {"object":"method","function":"use","stance":"neutral"}
- “We extend [3] with a memory module.” → {"object":"method","function":"extend","stance":"positive"}
- “We evaluate on the dataset of [8].” → {"object":"data","function":"use","stance":"neutral"}
- “Compared with [5], our model is 2x faster.” → {"object":"method","function":"compare","stance":"neutral"}
- “However, [4] fails on long inputs.” → {"object":"method","function":"use","stance":"negative"}
- “Recent works study long-context modeling.” → {"object":"none","function":"background","stance":"neutral"}

输出格式：{"object":"...","function":"...","stance":"...","quote":"...","reason":"..."}"""

REVIEW_SYSTEM = """你是证据审查员。你的唯一任务是判断“短引是否支持给定结论”，只输出 JSON：
{"supported": true/false, "reason": "..."}。不要重新做分类，不要补充新证据。"""

IDENTITY_SYSTEM = """你是学术身份核验员。只根据给定来源判断，不得凭记忆补充头衔。
若来源不足以确认，返回 {"relation":"unverified","titles":[],"reason":"..."}。
输出格式：{"relation":"individual_positive|team_work|coauthor_only|unverified","titles":[],"affiliation":"...","reason":"..."}"""


def classify_user_prompt(bundle: ContextBundle) -> str:
    return (
        f"章节标题：{bundle.point.section_title or '（未知）'}\n"
        f"窗口档位：{bundle.used_level}\n"
        f"上下文：\n{bundle.text}\n\n"
        f"待判定引用句：{bundle.point.sentence}"
    )


def review_user_prompt(quote: str, conclusion: str, context: str) -> str:
    return f"结论：{conclusion}\n短引：{quote}\n上下文：\n{context}"
