# A 采集与范围核验

**上海交通大学陈露 · 2015–2026 年 · 2026 年 12 月 17 日在线采集**

本轮从 81 篇候选中选出 4 篇代表作。OpenAlex 与 Semantic Scholar 共返回 1,481 条范围内施引记录，合并后得到 **823 对候选引用关系、821 个来源键**。后续需由 B 核对原文、C 核对用途和引用者身份。这里的计数只描述检索覆盖，不支持正面评价或方法采用的结论。

## 本轮交接

| 代表作 | 起算年 | 基准分 | OpenAlex | S2 | 两库共现 | 合并后关系 | OpenCitations 命中 |
|---|---:|---:|---:|---:|---:|---:|---:|
| [LGESQL](https://aclanthology.org/2021.acl-long.198/) | 2021 | 7.0312 | 266 | 247 | 214 | 288 | 90 / 92 |
| [SciEval](https://doi.org/10.1609/aaai.v38i17.29872) | 2023 | 6.7613 | 201 | 182 | 155 | 217 | 21 / 22 |
| [Schema-Guided DST](https://doi.org/10.1609/aaai.v34i05.6250) | 2020 | 6.5705 | 164 | 144 | 136 | 164 | 51 / 52 |
| [WebSRC](https://aclanthology.org/2021.emnlp-main.343/) | 2021 | 6.3904 | 140 | 137 | 119 | 154 | 30 / 31 |
| **合计** | | | **771** | **710** | **624** | **823** | **192 / 197** |

两库的列各自保留范围内原始记录数，同库的多个版本也会合并。两库共现 624 对，仅 OpenAlex 发现 135 对，仅 S2 发现 64 对。[TIE](https://aclanthology.org/2022.naacl-main.132/) 对应三篇代表作，复用同一个来源键，分开核对三处引用关系。675 个来源键至少有一个开放全文或 arXiv 候选链接，实际可读性待 B 验证。

SciEval 的主记录来自 [2023 年预印本](https://arxiv.org/abs/2308.13149)，补查匹配到 2024 年 AAAI 正式版。以预印本年份为下限，两版计为同一代表作。OpenCitations 的两个 DOI 分别提供 1 和 21 条范围内的施引 DOI，合并去重后为 22 条。

## 按课程要求核对

| 课程要求 | A 的实现与可核查记录 | 结论边界 |
|---|---|---|
| 学者身份和范围清楚 | [学院主页](https://cs.sjtu.edu.cn/en/jiaoshiml/chenlu.html)、[ORCID](https://orcid.org/0000-0001-8687-4806)、姓名变体和机构见 `scope.json` | 年份两端均含，2026 年只统计到采集日 |
| 追踪发表后的施引文献 | 按 OpenAlex 的 `cites` 和 S2 的 `citations/citingPaper` 翻页，起始年取代表作年份与施引下限的较大值 | 33 对同年记录先保留，准确先后及正文引用待核验 |
| 筛选规则公开 | `ranking.json` 留下分库排名、权重与稳定率，`representative_ranking.json` 给出逐篇取舍理由 | 课程允许按材料合理定篇数。小组早期方案建议 2–3 篇，当前默认规则稳定入选 4 篇 |
| 遇到歧义主动补查 | `decisions.jsonl` 的 D002 用 8 篇同题记录交叉核对 S2 作者档案，D009 对 8 篇单库计数论文按题名、共同署名和版本补查，补齐 7 篇 | D011 保留 33 篇待定，均未进入代表作排名 |
| 合并版本并保留来源 | `citing_papers.json` 和 `handoff.csv` 逐对保留统一键、来源库、版本线索。所读版本留空 | 以下列出的同题双 DOI 个案须回查，不能直接累计为两份支持 |
| 保留失败与原始证据 | `source_snapshot.json`、`cache/`、`scope.json` 和 `verification.json` 支持复算 | A 可独立复现。整组仍须以同一轮 B/C 输出提交正文短引、位置、证据表和中文报告 |

### 学者消歧与评分

- 先从 ORCID 反查 OpenAlex，再从论文署名反查 S2，用题名重合核对。作者档案只扩充候选池。100 条记录归并为 81 篇。系统确认 48 篇，待定 33 篇，排除 0 篇。待定保留在三态表中，包含同名物流调度和医学方向记录。
- 本轮从 ORCID 作品匹配到的共同署名中提取出 4 位至少合作 3 次的作者。对目标署名核对机构别名、共同作者和研究主题，再由 Crossref 按 DOI 补核署名 ORCID。三态表中的分数是初判值，最终判定看 `state` 与 `reasons`。20 条独立复核样本含 11 条确认和 9 条待定，复核栏留给 C。
- 48 篇中，46 篇有 OpenAlex 计数，47 篇有 S2 计数。47 篇能参与排名，Pacer 两库均缺计数，保留在确认表。计数为零可打分，计数缺失单列。
- 分库打分使用 `ln(1 + 被引量)`，加通讯、首位、末位各 0.5 分，末位兼通讯只计通讯。会议分为 0、0.25、0.5 三档，匹配主题加 0.4，综述扣 0.2。各库分别计算，表中展示分优先使用 OpenAlex。两库的累计被引量不相加。
- 基准分至少一库达到 6.0，再取有计数的库中最低入选比例，要求达到 0.66。OpenAlex 基准达标 5 篇，S2 达标 4 篇。前四篇各库均为 12/13。第 5 篇 [Towards Universal Dialogue State Tracking](https://aclanthology.org/D18-1299/) 在 OpenAlex 得 6.0417 分，但两库分别只在 10/13 与 1/13 个场景达标，故未入选。

### 对照实验

固定同一份确认表，单独改变筛选参数。完整结果在 `verification.json` 的 `selection_controls` 中。

| 规则 | 稳定入选 | 观察 |
|---|---:|---|
| 6.0 分，默认 13 场景 | 4 | 基准加前六项权重各上下浮动 20%，综述权重固定 |
| 6.0 分，覆盖全部 7 项权重的 15 场景 | 4 | 名单相同，四篇最低稳定率均为 14/15 |
| 按分数自然断点 | 4 | 最终名单相同，分库基准范围有差异 |
| 按前 3 名 | 3 | LGESQL、SciEval、Schema-Guided DST，WebSRC 未进入 |
| 年均被引替代累计被引，仍用 6.0 分 | 0 | 量纲改变，应另行校准门槛。不能据此推断没有代表作 |

### 去重、召回和局限

1. 归并依据包括来源 ID、DOI、arXiv 和明确版本链接。弱匹配核对规范化题名、相邻年份和署名。对同题预印本与正式版，长度相同且至少 5 人的作者表允许首位名字缩写或倒序，同时要求至少三分之二的署名重合。本轮由此归并 Beyond Chemical QA 和 MDK12-Bench 各一对。
2. WebSRC 的两条同题候选分别为 [e70030](https://doi.org/10.1002/aaai.70030) 和 [e70053](https://doi.org/10.1002/aaai.70053)。额外一次 Crossref 查询确认两条署名相同，但卷期、摘要及参考文献不同。原始响应另存 `version_check.json`，未写回系统原始数据。B 应核对两篇正文的引用语句、所读版本与实际贡献，再决定是否能独立计证。
3. 四篇代表作的 8 条施引列表均翻到末页，21 条记录缺关键元数据，2 条年份越界。先按 OpenCitations 的 `creation` 年份限定时间，再逐代表作合并版本和施引 DOI。192/197 = **97.46%**，仅表示对该 DOI 子集的相对召回。5 条未命中见 `recall.json`。不能用它替代全库召回、人工消歧准确率或正文定位准确率。
4. 本轮检索上限 200 次、总时长上限 2,700 秒。72 次尝试产生 62 份请求记录，7 次限流经重试恢复。学院教师页证书校验失败，另一次 S2 的作者反查返回 404，改由余下身份线索继续。这两项失败保留在 `scope.json`。A 未下载全文，未调用大模型。额外的版本核对与本轮预算分开记录。

## 12 月 18 日复核

**双库历史重放**使用 12 月 17 日的 62 份响应。原始文件和请求清单逐一核对一致。系统按目标 ORCID 档案的作品号识别归属证据，不把这些题名加进清单。初判还要检查年份和唯一目标署名，Crossref 的论文级署名冲突仍可否决。6 篇作品的初评分与依据更新，其中 Hierarchical Multimodal Pre-training 从 1.0 调整到 10.0，Pacer 从 1.0 调整到 9.0。81 篇终判全部未变，4 篇代表作、823 对关系及顺序也未变。

直接对比新旧目录，9 个核心文件有 2 个发生变化。`disambiguation.json` 记录上述修正，`citing_papers.json` 增加主分支的 `prestige_score`、`prestige_basis`、`author_prestige` 默认字段。元数据阶段尚未核验引用者声望。旧结果按原版本 `d4fd7ed` 校验，新版完整及减半预算均与新版重放输出逐文件核对，保留全部 9 项检查。

**补查范围**由 `scope.json` 的 `enrichment_plan` 记录。新采集按 `orcid_work` 允许已核实的非主题词作品进入 DOI 补查。重放旧版范围记录时沿用 `topic_gate`，仅重建当时的批量请求，避免把未采集的 DOI 追加到旧请求。两次消歧都使用现行规则。缺页或哈希不符会报错。原快照无法说明新增请求会返回什么，新一轮联网数据可能改变代表作与覆盖数。

**单库在线检查**与上表分开统计。OpenAlex 返回 429 后，另起一轮关闭 OpenAlex。通过 ORCID 和 Crossref 提供的 DOI 反查 S2，每个候选档案与原清单独立核对，至少两篇题名相同才补入候选。12 月 18 日检查的 24 次请求全部成功，S2 单库按同一 6 分门槛入选 LGESQL 和 SciEval，去重得 419 对关系。该轮只验证关闭数据源后的采集与复现流程。

## 12 月 19 日合并核验

固定 12 月 17 日的 1,481 条范围内施引记录和 4 篇代表作，仅切换 `versions._preprint_team_match`。关闭时有 825 对关系、823 个独立来源，开启后有 823 对、821 个独立来源。减少的两对均指向 SciEval，分别是 Beyond Chemical QA 与 MDK12-Bench 的预印本归入正式版。

12 月 19 日另用 `--half-budget --cache-mode off` 采集，得到 1,486 条记录。开启同一规则后有 825 对、823 个独立来源。相较 12 月 17 日，新增两条 SciEval 关系。两轮都入选 4 篇代表作。相同的计数可能来自不同输入，组内合跑应按本轮的 `citing_papers.json`、`coverage.json` 核对，不能据总数推断是否使用了归并规则。

## 复现与交接

在线实采基于主分支 `ef97c04` 加 A 修复。同步到 `8858d41` 后，使用原快照和最新配置再次校验，两轮核验结果一致。12 月 12 日的 696 对关系属于之前的筛选规则，单独保留，勿与本轮混用。

独立采集仅需 Python 3.10+、requests 和 PyYAML。无需 LLM、GROBID 或 PDF 下载权限。仓库按协作规范排除 `outputs/` 和原始响应。新克隆的仓库可在项目根目录安装依赖后执行半预算联网检查，首次运行请选用空的输出目录。

```bash
python -m pip install -e .
citation-agent collect --config configs/chenlu.yaml --half-budget --cache-mode network --out outputs/_smoke
```

复核 12 月 17 日的 A 复核包时，保留 `input.yaml`、`cache/`、`source_snapshot.json` 与 `scope.json`。先把重放结果另存，再针对新目录执行严格校验。

```bash
citation-agent collect --config outputs/chenlu-2015-2026-1217-final/input.yaml --replay outputs/chenlu-2015-2026-1217-final --out outputs/a-replay-1217
python scripts/check_collection.py outputs/a-replay-1217 --config outputs/chenlu-2015-2026-1217-final/input.yaml --out outputs/a-replay-1217/verification.json
```

OpenAlex 邮箱与密钥只在发送请求时注入，重放时无需清空。显式重放仅读指定轮次。普通采集从共享库命中后也将响应归档到本次输出，`cache-only` 遇到缺页或限流不会补发请求。跨年复现时另存一份配置，将 `selection.citations_reference_year` 固定为 2026。联网检查请使用新目录。

```bash
citation-agent collect --config configs/chenlu.yaml --out outputs/a-new-run
python scripts/check_collection.py outputs/a-new-run --out outputs/a-new-run/verification.json
```

单库检查可用 `citation-agent collect --config configs/chenlu.yaml --half-budget --cache-mode off --disable-source openalex --out outputs/_smoke-1218-s2-verified`。运行 `check_collection.py` 时，数据源开关会从该次的 `scope.json` 恢复。

12 月 17 日数据的完整和减半预算重放分别允许 200、100 次检索，均计入原始 72 次尝试，实际联网均为 0 次。9 个核心文件散列一致。两个上限都高于用量，这项实验只验证在额度充足时重放的一致性。

| 使用者 | 对应文件 | 后续工作 |
|---|---|---|
| B 全文与定位 | `citing_papers.json`、`handoff.csv`、`verification.json` | 按目标和来源配对核验，优先处理同年条目与同题双 DOI |
| C 独立复核 | `review_sample.csv`、`disambiguation.json` | 另存填写复核结论与理由，保留原表 |
| A 汇总 | `scope.json`、`ranking.csv`、`recall.json`、`decisions.jsonl` | B 交付后复核 30 条定位样本，将同轮数据汇入课程报告 |
