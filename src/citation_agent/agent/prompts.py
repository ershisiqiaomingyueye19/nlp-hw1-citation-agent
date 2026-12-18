"""提示词。判定与复核分离：同一模型、两次不同角色的调用，不是两个 agent。"""

from __future__ import annotations

from ..schemas import ContextBundle

# 修改提示词或输出契约时递增；写入 run_meta 与证据条目，避免把不同版本的
# 缓存判定混作同一口径。
PROMPT_VERSION = "2026-12-18.3"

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
10. “Following (X et al., year), we employ <其他方法>”只是遵循 X 的实验设置/协议，
    实际采用的方法不是 X → 不能判 method_adopt，按上下文判 background 或 comparison；
    只有句子明确指出采用 X 本身的方法/模型/架构，才能判 method_adopt。
11. 仅沿用被引工作的输入格式、预处理、评测协议、超参设置或 baseline 实现，不等于采用其核心方法；
    若没有采用其方法/模型/数据，判 background（或 comparison），不要判 method_adopt。
12. 短引 quote 必须是完整、可独立阅读的句子或完整分句，必须包含被引工作或明确指代
    （their method / this model / 作者-年份），不得用省略号，不得在表格、页边界或半句处截断。
    若原文句子本身跨行跨页，尽量复制完整句；无法确定时 quote_complete=false 并说明原因。
13. 判定对象只有一篇：题面给出的【目标论文】。句子里出现的其他系统、模型、数据集都不是判定对象。
    典型错法：句子在夸另一个系统（"ScreenAI achieved state-of-the-art results in … such as WebSRC"），
    目标论文只是作为任务名/基准名出现 → 不得判 result_positive。目标被当作评测集或基准使用 →
    object=data, function=use（data_reuse）；句子里同时有对照动作、目标是被比下去的一方 → comparison。
14. 一句并排引多篇时，短引必须覆盖指向【目标论文】的那个分句；只摘到另一篇的分句 → 判 unclear，
    并说明"短引指向另一篇"。

输出还须包含：
- cited_object: method / data / result / setup / background / none（短引中被引工作的角色）
- quote_complete: true / false（短引是否完整覆盖一个自洽命题）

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

输出格式：{"object":"...","function":"...","stance":"...","quote":"...","cited_object":"...","quote_complete":true,"reason":"..."}"""

REVIEW_SYSTEM = """你是证据审查员。你的唯一任务是判断“短引是否支持给定结论”，只输出 JSON：
{"supported": true/false, "cited_object": "method|data|result|setup|background|other",
 "relation_check": true/false, "quote_complete": true/false, "reason": "..."}。
不要重新做分类，不要补充新证据。
各类别所需的被引对象（cited_object）：
- method_adopt：只能是 method。短引须明确采用被引论文的方法/模型/架构
  （如 "adopt their encoder"、"use [X] as the base model"、"build upon [X] architecture"）。
  若短引只是 "Following [X], we employ <其他方法>"（遵循设置）或只沿用输入格式/协议，cited_object=setup，必须否决。
- method_extend：只能是 method，且短引表明在被引方法基础上做了改进/扩展/加模块。
- result_positive：只能是 result，短引正面评价被引论文的结果/效果。
- data_reuse：只能是 data，短引表明使用了被引论文的数据集/评测集/语料。
- comparison：只能是 method，短引把被引方法作为基线对比。

relation_check 表示“被引对象与结论类别一致”；quote_complete 表示短引是否为完整可独立阅读的句子/分句。
supported 只有在 cited_object 与类别一致、relation_check=true、quote_complete=true 时才能为 true；
否则必须为 false，并在 reason 中说明缺的字段或违规点。"""

IDENTITY_SYSTEM = """你是学术身份核验员。只根据给定来源判断，不得凭记忆补充头衔。
若来源不足以确认，返回 {"relation":"unverified","titles":[],"reason":"..."}。
输出格式：{"relation":"individual_positive|team_work|coauthor_only|unverified","titles":[],"affiliation":"...","reason":"..."}"""


def classify_user_prompt(bundle: ContextBundle) -> str:
    head = ""
    hint = (getattr(bundle, "target_hint", "") or "").strip()
    if hint:
        head = f"【目标论文】{hint}\n（本条只判这句话与目标论文的关系；句子里其他系统不是判定对象）\n"
    return (
        f"{head}"
        f"章节标题：{bundle.point.section_title or '（未知）'}\n"
        f"窗口档位：{bundle.used_level}\n"
        f"上下文：\n{bundle.text}\n\n"
        f"待判定引用句：{bundle.point.sentence}"
    )


def review_user_prompt(quote: str, conclusion: str, context: str, target: str = "") -> str:
    head = f"目标论文：{target}\n" if target else ""
    return f"{head}结论：{conclusion}\n短引：{quote}\n上下文：\n{context}"
