# 架构与决策规则

## 1. 端到端阶段机

```
[输入配置]
   │
   ▼
A1 resolve ──► A2 disambiguate（三态）──► A3 representative（打分+扰动）
   │                                              │
   │                                              ▼
   └──────────────► A4 collect citations（双源、分页、去重、预算）
                                                  │
                                                  ▼
B1 resolve fulltext（五跳）──失败──► no_fulltext 桶
   │成功
   ▼
B2 parse（GROBID TEI / PyMuPDF 兜底）
   │
   ▼
B3 anchor（ref→biblio 终判、区间展开、假阳性过滤）
   │无目标语境──► cited_but_no_context 桶
   ▼
B4 context（±1 → ±3 → 整段）
   │
   ▼
C1 classify（三维标签 + 短引校验）──unclear──► 扩窗重判
   │
   ▼
C2 identity（头衔必须有来源）
   │
   ▼
C3 dedup support units（来源 × 代表作）
   │
   ▼
C4 policy / decision log（条件 → 动作 → 结论变化）
   │
   ▼
C5 report（模板 + 槽位）──► C6 validate（编号/短引/白名单）
```

## 2. 关键设计选择

| 选择 | 原因 |
|---|---|
| 以标题集合为主键，不以 authorId 为主键 | 中文姓名转写不一致会把同一人拆成多个 ID；author 记录还会串号 |
| 消歧输出三态表 | 唯一能证明“没有瞎猜”的方式；待定项进附录 |
| 代表作用权重扰动而非硬阈值 | 名单稳定才可写“结论对权重不敏感” |
| 引用锚定用 GROBID 的 `ref target=#biblio` | callout 与参考文献条目天然对齐，不靠猜 |
| 窗口 ±1 → ±3 → 整段 | 由“判不出”触发，属于作业要求的证据驱动决策 |
| 输入拼章节标题 | 结构脚手架，降低“相关工作”被误判为正面评价 |
| 三维标签再导出类别 | 避免“用了数据集”被写成“采用了方法” |
| 报告由证据表渲染 | 防止自由生成导致报告与证据脱节 |
| 单智能体 + 显式策略机 | 评分不奖励智能体数量；多 agent 增加状态不一致 |

## 3. 判决规则

### 3.1 引用是否指向目标论文

```text
ref 必须能解析到 biblio 条目
且 条目标题相似度 >= 0.85
且 年份差 <= 1（容忍预印本）
否则该句子不算证据
```

### 3.2 三维标签 → 业务类别

```text
method_adopt    = object=method 且 function=use    且 stance != negative
method_extend   = object=method 且 function=extend 且 stance != negative
result_positive = stance=positive 且 object != none
data_reuse      = object=data 且 function=use
comparison      = function=compare
background      = function=background 或 object=none
negative        = stance=negative
unclear         = 证据不足或短引校验失败
```

### 3.3 停止条件

| 条件 | 动作 |
|---|---|
| 连续 N 条**没有任何新增证据单元**（默认 25；background/comparison 也算新增） | 收回合，报告写明材料不足 |
| 单篇施引文献命中过多语境（默认 >2 处） | 只留前 2 条证据单元，其余计入定位数不判定 |
| 无全文比例 ≥ 阈值（默认 0.8） | 整体收口，报告中解释覆盖限制 |
| 检索/下载/LLM/墙钟预算耗尽 | 立即停止并记录中断位置 |
| unclear 三次扩窗仍无法判定 | 落 `unclear`，不强行归类 |

## 4. 失败路径

| 失败 | 处理 | 是否进入统计 |
|---|---|---|
| S2 429 / 网络错误 | 指数退避 + 重试 + 磁盘缓存；仍失败换 OpenAlex | 是，记录预算与覆盖 |
| 全文五跳全失败 | `no_fulltext`，原因码（paywall/403/no_match/network） | 只在覆盖中计数，不进判定 |
| PDF 不可结构化 | PyMuPDF 纯文本兜底；无 ref 锚点 | 若定位不到 → `cited_but_no_context` |
| 短引回查失败 | 重试一次；仍失败判 `unclear` | 是，标 `quote_verified=false` |
| LLM 不可用/输出非法 | 降级关键词基线，`note` 标明 | 是，报告中声明 |
| 消歧仍冲突 | 保留 `pending`，进三态表附录 | 不进代表作打分 |

## 5. 留痕

`decisions.jsonl` 每条至少包含：

```json
{
  "decision_id": "D01",
  "trigger": "判定为 unclear",
  "observation": "窗口 ±1 下证据不足",
  "action": "扩展上下文窗口到 3",
  "before": "unclear",
  "after": "重新判定",
  "phase": "judge",
  "timestamp": "..."
}
```

答辩时至少展示两次真实触发：一次成功（扩窗后判定成功），一次失败（扩窗后仍 unclear 或全文不可得）。

## 6. 代码分层与模块边界

```
cli.py            命令行入口：run / collect / evaluate / validate / env-check / cache / new-scholar
config.py         配置合并、默认值、.env 读取（唯一密钥入口）
paths.py          文件位置策略：缓存 / 数据 / 产物；相对路径统一按项目根解析
web/              本地看板：state（唯一可变状态）→ runs（挑目录）→ jobs（跑 run）→
                  pages / launcher（出页面）→ app（HTTP 路由）（`citation-dashboard` 命令）
schemas.py        跨层数据结构（EvidenceItem / CitationSource / RepresentativePaper / DecisionRecord…）

agent/            编排层：orchestrator 串 stage，管预算、决策日志、线程池
  stages/         collect（A）→ retrieve（B）→ judge（C）→ aggregate（落盘+校验）
ingestion/        S2/OpenAlex 客户端、候选池补充、版本去重、代表作打分、重放快照
fulltext/         五跳下载、GROBID/PyMuPDF 解析、锚点定位、上下文扩窗
judgment/         八类判定、身份核验、决策日志、评测与消融
report/           按职责切开：render/（markdown 各节、html、dashboard、template.md）、
                  publish（渲染+写文件）、validate（一致性校验）、review（人工复核表）
tools/            诊断与验收脚本的实现：fulltext_stats / check_collection /
                  check_github / verify_gold_quotes（scripts/ 下只剩薄壳）
impact/           GitHub / 托管平台 / 产业界占比
                  托管平台端点自带回退：真实查询探路，huggingface.co 取不到就换
                  hf-mirror.com 并记住能用的基址（`_HF_PICK`），端点与原因写进报告脚注
utils/            http / cache / env / text / logging
```

依赖单向：`cli → agent → (ingestion, fulltext, judgment, report, impact) → utils`，
`web` 与 `tools` 位于最外层，只被入口调用，不被 `agent` 反向依赖。
三条边界是硬约束：

1. **渲染不写文件，写文件不判定**。`report/render/` 下的 `markdown` / `html` / `dashboard` 只返回字符串，
   落盘在 `report/publish.py`；`agent/stages/aggregate.py` 只做聚合、证据表与校验。
2. **所有网络请求过 `HttpClient`**（缓存 + 限流 + 退避 + 预算计数），不直接 `requests.get`；
   唯一例外是 `cli._probe_sources` 的连通性探针，它不产出业务数据。
3. **跨层只传 `schemas` 里的类型**，不把裸 dict 连穿两层。
4. **可变状态只有一处**：`web/state.py` 的目录常量与 `JOBS`；其余 `web` 模块一律 `state.X` 现读，
   不再 `from state import OUTPUT_ROOT`，否则测试的 `monkeypatch.setattr` 会静默失效。

## 7. 缓存与数据存放

| 内容 | 位置 | 说明 |
|---|---|---|
| 跨运行 HTTP 缓存 | `.cache/citation_agent/http/` | 键 = `sha1(url + params)`；原子写（临时文件 + `os.replace`）；有 TTL |
| 跨运行 HTML 名单页缓存 | `.cache/citation_agent/text/` | 头衔名册等纯文本响应，与 HTTP 同策略、同 TTL |
| 跨运行 LLM 判定缓存 | `.cache/citation_agent/misc/`（`llm_*`） | 键 = `sha256(model + temperature + prompt)` |
| 单次运行的响应快照 | `outputs/<run>/cache/` | 供 `--replay`，与运行目录同生共死 |
| 下载的 PDF | `data/fulltext/` | 跨运行复用，文件名按来源哈希而非标题 |
| 解析中间件（TEI 等） | `data/fulltext/` | 与 PDF 同名 |
| 运行产物 | `outputs/<run>/` | report.md/html、dashboard.html、evidence、decisions、validation |
| 缓存使用留痕 | `outputs/<run>/cache_usage.json` | 本轮口径、联网成功数、缓存命中/兜底数、兜底逐条 URL 与缓龄 |
| 片段线索 | `outputs/<run>/snippet_leads.json` | 全文五跳失败但有 S2 引用片段的来源；明确不计证 |
| 第三方标签核验 | `outputs/<run>/intent_agreement.json` | 与 S2 `intents` 的一致率及逐条明细 |
| 评测与消融 | `outputs/eval/` | `eval_report.json`、`ablation_report.json` |

**缓存口径（`http.cache_mode` / `--cache-mode`）**

| 模式 | 联网行为 | 缓存行为 | 适用 |
|---|---|---|---|
| `network`（默认） | 每次请求都真发 | 成功回写；失败时用过期缓存兜底并留痕 | 正式运行、验收 |
| `prefer-cache` | 未过期命中则不发 | 过期后重新抓取并覆盖 | 省接口配额、反复调提示词 |
| `cache-only` | 不新发检索请求 | 未命中按"技术限制"降级，绝不造数据 | 复用此前真实下载并落盘的论文数据，来源与时间可追溯 |
| `off` | 每次都发 | 不读也不写 | 验证取数没有被缓存替掉 |

- 默认是 `network` 的理由：每个请求真发，缓存只在失败时兜底，读起来最不含糊。四种口径都会写进 `run_meta.json` 的 `cache.mode` 与报告「运行时局限」，说明这一轮的材料取自哪里、什么时候下的；复用既有论文数据不改变材料本身的真实性，只改变这一轮有没有新打接口。
- 相对路径一律相对**项目根**解析（`paths.resolve`），从别的目录启动不会把缓存建到别处。
- 迁移用环境变量：`CITATION_AGENT_CACHE` / `CITATION_AGENT_DATA` / `CITATION_AGENT_OUTPUTS`。
- `.cache/`、`data/`、`outputs/` 都在 `.gitignore`；仓库不存放任何抓取结果。
- 缓存治理（全是普通 JSON 文件，可拷可删）：`cache` 看体积与命名空间、`--list 20` 逐条看年龄与是否过期、`--namespace http|text|llm` 过滤、`--export out/cache.zip` 打包、`--prune-mb 200` 最旧优先裁剪、`--clear` 清空。

## 8. 扩展点

| 想加什么 | 改哪里 | 注意 |
|---|---|---|
| 新的文献数据源 | `ingestion/clients.py` 加客户端，`ingestion/discovery.py` 注册补充池 | 走 `HttpClient` 与 `Budget`，失败降级不阻塞 |
| 新的引用类别 | `judgment/classifier.py` 的 `CATEGORIES`、`schemas` 三维标签、`report` 配色 | 评测集标签与 `tests/judgment/test_policy.py` 同步 |
| 新的报告小节 | `report/render/template.md` 加 `{{SLOT}}`，`report/render/markdown.py` 写函数并注册 | 章节编号顺延；校验器若涉及数字需同步 |
| 新的看板模块 | `report/render/dashboard.py` 加 render 函数，`publish.py` 传数据 | 单文件 HTML，不引 CDN |
| 新的评测指标 | `judgment/metrics.py` + `evaluation.py` | 报告第七节自动读两个 json 产物 |
| 新的引用级信号 | `ingestion/clients.py` 的 `S2_CITATION_FIELDS` + `schemas.CitationSource` | 加字段即贯通：解析 → 合并 → 排序 → 证据快照 |
| 新的引用者声望维度 | `judgment/identity.py` 的 `ExternalAuthor` | 已接 h-index / cited_by_count，新增指标只需扩展该 dataclass |
