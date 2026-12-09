# 三人纵切分工与验收

原则：一人一条纵切、端到端可交付；模块有接口契约；每个模块脱开别人也能用样例数据自测；交叉复核；报告章节与模块归属一致。

## A：采集与范围（`src/citation_agent/ingestion/`）

负责：

- 学者检索：姓名 + 机构 + 主页起，拉候选论文；同名候选全部保留。
- 三态消歧：标题、合作者、机构、年份连续性打分；待定项补 DBLP/ORCID/主页核对，仍不定写待定。
- 代表作打分：被引、作者位次、venue、方向匹配、综述降权；权重 ±20% 扰动，只放稳定项往下走。
- 被引采集：S2 + OpenAlex 双源、分页、退避、缓存；DOI/标题+年份去重，预印本与正式版合并。
- 预算：检索/下载/LLM/墙钟各一个计数器，超限即停并记录。

自测：

```bash
pytest tests/test_disambiguation.py tests/test_representative.py
citation-agent run --config configs/demo.yaml --offline --out outputs/a-check
```

验收物：消歧三态表、代表作扰动报告、被引召回比对记录。

## B：全文与定位（`src/citation_agent/fulltext/`）

负责：

- 五跳全文：OA 链接 → OpenAlex → arXiv → 会议库 → 作者主页；失败记原因码。
- 解析：GROBID TEI 优先，失败降级 PyMuPDF；不可解析明确标注。
- 锚定：ref→biblio 终判、区间引用展开、上标/公式假阳性过滤；输出页码、段落、字符区间。
- 语境：±1 / ±3 / 整段三档，允许跨段拼非连续窗口。
- 短引校验：空白与大小写归一化后子串比对；失败样本保留。

自测：

```bash
pytest tests/test_anchor.py tests/test_text.py
```

验收物：全文命中率统计、锚定准确率抽检（30 条）、定位失败案例集。

## C：判定、身份与输出（`src/citation_agent/judgment/` + `report/`）

负责：

- 三维标注与导出规则；章节标题拼进输入；`export_category` 先判对比，避免对比类被背景吞掉。
- 身份核验：第一+末位作者都查；S2 ORCID 优先，机构别名/关键词包含，共同作者重叠 ≥3 为高置信；仅姓名视为未核验；身份查询独立计 `max_identity_calls`。Fellow/院士只从结构化名单取，共同署名记“参与”。
- 支持单元去重：DOI / arXiv / 标题多维归一，一个来源 × 一篇代表作只算 1。
- 决策日志：条件、观察、动作、结论变化；至少两次真实触发，其中一次是“材料不足就停手”或“身份核验降级”。
- 停止条件：无全文比例、预算（预算耗尽必须收口，不降级继续跑）、连续无新增证据。
- 四类正向/复用证据二次复核，复核否决降级并记录。
- 报告渲染与一致性校验：逐代表作一节 + 五要素证据块 + HTML 打印版；编号双向核对、短引回查、正向类别白名单、覆盖数字与 `coverage.json` 核对。

自测：

```bash
pytest tests/test_policy.py tests/test_report.py tests/test_smoke.py
pytest tests/test_identity.py tests/test_metrics.py tests/test_evaluation.py tests/test_dedup.py tests/test_review.py
citation-agent evaluate --gold examples/eval/gold_labels.jsonl --heuristic --out outputs/eval
```

验收物：100 条标注集与 macro-F1（含 95% CI 与短引忠实度）、身份核验存证（relation/anchor/confidence/titles）、决策日志、`report.html`。

## 接口与复核

| 交接 | 上游产出 | 下游要求 |
|---|---|---|
| A → B | 白名单、代表作、被引清单（带 `dedup_key`） | 缺字段直接报错 |
| B → C | 证据条目（位置 + `quote_verified`） | 定位失败必须分桶 |
| C → 报告 | 证据表 + 覆盖统计 | `validation.json` 必须 `ok: true` |

交叉复核：

- A 造的消歧三态表由 C 抽 20 条核对；
- B 的定位抽检由 A 核对；
- C 的校验器由 B 用故意改写的短引测试，必须报错。

## 报告章节归属

| 章节 | 主笔 |
|---|---|
| 任务与范围 | A |
| 消歧与代表作筛选 | A |
| 全文获取与锚定 | B |
| 判定规则与决策 | C |
| 运行结果与覆盖统计 | A 汇总，B/C 补数字 |
| 代表作案例分析 | 各写自己线上的证据 |
| 局限 | 各写自己模块 |
| 分工与 AI 使用说明 | 共同 |
| 附录：原始报告、证据表、覆盖统计、过程记录 | A 组装 |
