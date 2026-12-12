# A 采集与范围

本模块从上海交通大学陈露的身份线索出发，核对论文归属、选择代表作，并整理引用这些代表作的候选文献。正式调查的代表作和施引论文均按 2015–2026 年筛选，包含两端。施引年份还须不早于相应代表作的发表年。同年条目保留给 B 核对原文。

## 本次结果

2026 年 12 月 12 日的公开元数据快照覆盖 12 个发表年份。程序汇总 253 篇候选，确认 107 篇，保留 124 篇待定，排除 22 篇。只有确认项参加代表作筛选。下表两库列均为范围内的原始施引记录数。

| 代表作 | 年份 | OpenAlex | Semantic Scholar | 合并后关系数 | OpenCitations 基准命中 |
|---|---:|---:|---:|---:|---:|
| [Schema-Guided Multi-Domain Dialogue State Tracking](https://doi.org/10.1609/aaai.v34i05.6250) | 2020 | 164 | 144 | 164 | 51 / 52 |
| [LGESQL](https://aclanthology.org/2021.acl-long.198/) | 2021 | 264 | 246 | 286 | 90 / 92 |
| [Is LLM a Reliable Reviewer?](https://aclanthology.org/2024.lrec-main.816/) | 2024 | 238 | 196 | 246 | 无同期 DOI 基准 |
| 合计 | | 666 | 586 | 696 | 141 / 144 |

1,252 条原始记录合并为 **696 对候选引用关系、695 篇独立施引文献**。其中 [TIE](https://aclanthology.org/2022.naacl-main.132/) 同时出现在两篇代表作的结果中。B 可复用同一来源的 PDF，但应分别核对两个目标。只有核实原文位置、引用用途与引用者身份后，才能判断能否计入影响力报告。

三篇代表作在两个数据源的六条施引列表均翻至末页。额外的 15 条记录缺关键元数据，2 条年份越界，已在 `scope.json` 逐目标列出。OpenCitations 按 `creation` 年份和施引 DOI 去重，仅在有基准的两篇代表作上算出相对召回率 97.92%。第三篇的分母为零，报告为未定义。缺失 DOI 见 `recall.json`，不可将这个比例外推到全部施引论文。

## 运行与交接

在仓库根目录、安装项目依赖后执行。A 本身只需要 requests 与 PyYAML。读取环境变量 `S2_API_KEY` 和 `OPENALEX_API_KEY`，未设置时使用公开访问额度。以下命令不会下载论文或调用大模型。

```bash
python -m pip install -e ".[dev,pdf]"
citation-agent collect --config configs/chenlu.yaml --out outputs/chenlu-2015-2026
python scripts/check_collection.py outputs/chenlu-2015-2026 --out outputs/chenlu-2015-2026/verification.json
```

已有交接包时，解压到仓库根目录并保留 `outputs/chenlu-2015-2026/cache/`。先执行上面的检查脚本即可离线校验。要另存整次重放结果可执行下面的命令。加 `--half-budget` 可单独保存减半实验。

```bash
citation-agent collect --config configs/chenlu.yaml --replay outputs/chenlu-2015-2026 --out outputs/a-replay
```

`run` 会继续执行 B 和 C，可能发起网络请求。以下命令只重放 A 的元数据。合成测试仍用 `run --config configs/demo.yaml --offline`。

```bash
citation-agent run --config configs/chenlu.yaml --replay outputs/chenlu-2015-2026 --out outputs/chenlu-full
```

如果临时限流导致翻页中断，在线模式下重复使用原输出目录可复用已成功的页面并重试临时失败项。旧失败次数保留在 `attempts`。需要独立的新调查时，换新目录，保留此前快照。重放模式只读原始响应，缺页或摘要不符会报错。运行产物都放在 Git 忽略的 `outputs/` 目录。

| 用途 | 文件 |
|---|---|
| 人工浏览交接清单 | `handoff.csv`，每行一对关系，含来源与版本候选链接 |
| B 编程读取 | `citing_papers.json`，每组有一个 `target` 和一组 `sources`，结构见 [数据契约](data_contracts.md) |
| C 独立复核 | `review_sample.csv`，固定抽取 20 篇，保留原表，复核结论与修正理由另存 |
| 归属与筛选 | `disambiguation.json`、`whitelist.json`、`representatives.json`、`ranking.csv`、`ranking.json` |
| 范围、失败与对照 | `scope.json`、`decisions.jsonl`、`recall.json` |
| 重放与验证 | `cache/`、`source_snapshot.json`、`verification.json` |

## 核验方法与限制

1. **身份。** [主页](https://coai-sjtu.github.io/)只列精选论文。[DBLP](https://dblp.org/pid/69/157-2.html) 与 [ORCID](https://orcid.org/0000-0001-8687-4806) 提供补充线索。起始 DOI 对应 LGESQL。题名、署名和机构用于定位作者，作者 ID 仅用来找候选。锚点在 OpenAlex 关联的 ORCID 与已核档案冲突，触发补查。程序核对每篇的实际署名、同名作者本人的机构及已知合作者。仅同名、仅同单位以及单一作者 ID 都不足以直接确认。
2. **消歧。** 题名来自已核验清单、作者主页或公开档案时仍须命中目标署名。其他确认依据包括已知合作者至少两位，或一位合作者加目标署名机构。待定论文按 DOI 批量核对 Crossref 的作者 ORCID。[同名异人示例](https://api.crossref.org/works/10.3390/w13141882)可在三态表中查到。DBLP 两次直接请求返回 202，部分 S2 标识或题名查询返回 404，合计 11 个失败请求。缺失或冲突不可靠时保留待定。人工抽查尚未完成，因此未报告消歧正确率。
3. **代表作。** 在确认论文中，OpenAlex 有 105 篇、S2 有 106 篇可用被引量。每库分别用累计被引量的 `log(1+n)`、首末作者、会议项、方向项和综述降权打分，权重见 `configs/chenlu.yaml`。会议与方向按配置中的名称和关键词匹配，综述结合元数据和标题识别。每库基准加六项权重各上下浮动 20%，共 13 个场景。按主库 OpenAlex 的基准前三名，要求各有效库进入前三的比例均达到 0.66。三篇在 26 个场景中都进入前三。表中施引数与数据库显示的累计被引量采用不同口径。
4. **关系与版本。** 只读取 OpenAlex 的 `cites` 和 S2 的 `citations/citingPaper`。优先使用来源 ID、DOI、arXiv 或明确链接合并，弱匹配核对题名、作者和相邻年份，不用无 DOI 的条目串联两篇有不同正式 DOI 的论文。版本链接、作者 ID、机构和实际报告关系的库分别保存。A 留空 `read_version`。取得全文后按成功链接判定所读版本，缺证时标记未知。
5. **预算。** 此次 67 份响应记录共含 83 次请求尝试，包含重试与先前成功快照。`network_calls` 仅统计本次进程新发出的请求。完整和减半检索额度分别为 200 与 100。两次离线重放时七个核心交接文件均相同，结果可在 `verification.json` 核对。两种额度都大于实际用量。该实验不模拟实时网络延迟、服务可用性或数据库更新。
6. **覆盖。** 该次采集只覆盖所列来源及检索策略可见的记录。2026 年以查询日数据为准。候选清单、可下载链接、成功取得全文、定位到引用语句和核实的正向引用分别统计。
