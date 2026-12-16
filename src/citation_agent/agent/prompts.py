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
   典型句式（务必识别）："We evaluate on [X]'s dataset"、"We train on the benchmark of [X]"、
   "We use [X] as our evaluation set"、"Following [X], we build our dataset"。
   只要出现 evaluate/train/use/build + dataset/benchmark/eval set/corpus，就是 data_reuse，不是 background。
4. 作为基线比较，且没有指出对方下降 → object=method, function=compare（comparison）。
   判定 comparison 必须同时满足两点：(a) 句子有本文自己的实验/对照动作（we compare / baseline /
   outperform / results in Table / 实验设置）；(b) 被引工作是被拿来对照，而不是被介绍。
   只有“A、B 进一步改进了 C”“A and B refine/improve/study ...”这类相关工作列举，不算 comparison。
5. 比较时明确指出对方变差、失败、局限 → stance=negative（negative），不是 comparison。
6. 只说“相关工作/近年来/已有研究”而没有具体采用或比较 → object=none, function=background（background）。
6b. 句子把被引工作列进**本文的实验、评测、分析对象**，且有第一人称实验动词
   （we conduct experiments / we evaluate / we analyze / we target）→ function=compare（comparison）。
   典型句式：“we conduct experiments using three models: [X], [Y], [Z]”、
   “we evaluate / analyze / target mainstream models including [X]”。
6c. 相关工作段落里的模型罗列（“GraphNet and TabSQL further refined ...”“DocGraph and TabSQL
   are graph-based models”“recent work [X] studies ...”）→ object=method, function=background,
   stance=neutral（background）。罗列本身不是对照，**不要**判 comparison。
7. 只有“见 [x]/详见/参考文献”、表格行、章节标题这类**没有谓语动词的片段**才判 unclear；
   只要句子里出现 evaluate/conduct/compare/analyze/target/experiment 之一，就不许给 unclear。
8. 正面评价被引论文的结果/效果，但未采用其方法 → object=result, stance=positive（result_positive）。
9. 只是客观介绍被引数据集/模型的构成、目的（如“该数据集把网页截图与 HTML 配对”），既没采用也没比较 → object=data, function=background, stance=neutral（background），不要给 unclear。
   前提：句子里不出现 evaluate / train / use / build 等采用性动词；一旦出现，优先归 data_reuse（规则 3）。

示例：
- “We adopt their encoder as the backbone.” → {"object":"method","function":"use","stance":"neutral"}
- “We extend [3] with a memory module.” → {"object":"method","function":"extend","stance":"positive"}
- “We evaluate on the dataset of [8].” → {"object":"data","function":"use","stance":"neutral"}
- “We train our model on the TabBench benchmark [12].” → {"object":"data","function":"use","stance":"neutral"}
- “We use the evaluation set from StructQA [7] to report our results.” → {"object":"data","function":"use","stance":"neutral"}
- “The DocParser dataset pairs screenshots with their underlying HTML [12].” → {"object":"data","function":"background","stance":"neutral"}
- “Compared with [5], our model is 2x faster.” → {"object":"method","function":"compare","stance":"neutral"}
- “We conducted experiments using three models: GraphNet [3], TabSQL [9] and DocParser [17].” → {"object":"method","function":"compare","stance":"neutral"}
- “However, [4] fails on long inputs.” → {"object":"method","function":"use","stance":"negative"}
- “Recent works study long-context modeling.” → {"object":"none","function":"background","stance":"neutral"}
- “GraphNet and TabSQL further refined graph-based modeling.” → {"object":"method","function":"background","stance":"neutral"}
- “GraphNet [4] achieved higher accuracy on TabBench.” → {"object":"result","function":"use","stance":"positive"}

输出格式：{"object":"...","function":"...","stance":"...","quote":"...","reason":"..."}"""

REVIEW_SYSTEM = """你是证据审查员。你的唯一任务是判断“短引是否支持给定结论”，只输出 JSON：
{"supported": true/false, "reason": "..."}。不要重新做分类，不要补充新证据。
各类别的合法证据标准：
- method_adopt：短引表明采用了被引论文的方法/模型/架构（如 "adopt their encoder"、"use [X] as the base model"、"build upon [X] architecture"）
- method_extend：短引表明在被引方法基础上做了改进/扩展/加模块（如 "extend [X] with a memory module"）
- result_positive：短引正面评价被引论文的结果/效果（如 "achieves state-of-the-art"、"great performance"）
- data_reuse：短引表明使用了被引论文的数据集/评测集/语料（如 "evaluate on [X]'s dataset"、"train on the benchmark of [X]"、"use [X] as our evaluation set"）
- comparison：短引把被引方法作为基线对比（如 "use [X] as a baseline"、"compared with [X]"）

只有短引与给定类别的核心语义完全无关时才否决。如果短引合理地支持该类别，必须通过。"""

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
