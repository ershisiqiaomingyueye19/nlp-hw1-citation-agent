# 学者引用影响力调研智能体（citation-agent）

面向 NLP 课程作业一的可复现脚手架：以指定学者为起点，筛选代表作，采集后续被引文献，进入正文定位引用语境，判定引用关系，最终生成**每条结论都能回查原文**的中文调研报告与证据表。

> 设计原则：检索、翻页、限流、缓存、去重、下载、解析、切句、写盘、报告渲染全部交给固定代码；LLM 只在“证据不完整或有歧义”时做边界裁定。因此本仓库默认**不依赖 LLM 也能跑通**，配置密钥后才会启用判定增强。

---

## 1. 对应作业与边界

- 调研方向：**目标学者的论文发表后被谁引用、如何被使用**，不是目标学者自己引用了谁。
- 聚焦正向影响力：方法采用、方法扩展、明确正面评价；数据复用单独统计，不混入方法采用。
- 负向批评、泛泛背景提及按规则过滤，但保留在覆盖统计中。
- 未取得全文 → `no_fulltext`（用途未知）；读过全文但没有目标引用语境 → `cited_but_no_context`。两个桶严格分开，不把“未发现”写成“不存在”。
- 不做综合影响力打分、不复现被引论文实验、不穷举全部引用。

## 2. 三层核验链

```
身份：谁被引       定位：引在哪一句        判定：那句在说什么
代表作筛选    →    全文 + ref→biblio 对齐   →    三维标签 + 规则导出
```

三层任一层出错，报告就不可信。因此每个阶段都落盘中间产物，并在提交前自动校验：

1. 报告中出现的每个 `[E01]` 编号都必须在证据表中存在；
2. 每条证据的短引必须能在所读版本的原文中做子串回查；
3. 标为“计入正向”的证据，三维标签必须落在白名单组合内。

## 3. 目录结构

```
assignment1-citation-agent/
├── configs/
│   ├── demo.yaml                 # 离线 smoke test 配置（合成数据，指向 demo registry）
│   └── chenlu.yaml               # 上海交通大学陈露，2015–2026
├── docs/
│   ├── architecture.md           # 阶段机、决策规则、失败路径
│   ├── data_contracts.md         # A/B/C 交接字段与必填校验
│   └── division_of_work.md       # 三人纵切分工与验收标准
├── examples/demo/                # 合成论文、被引清单、TEI 全文
├── src/citation_agent/
│   ├── schemas.py                # 所有跨模块数据契约
│   ├── config.py                 # YAML 默认值 + 深度合并
│   ├── cli.py                    # run / validate
│   ├── agent/
│   │   ├── llm.py                # OpenAI 兼容客户端（无密钥自动降级）
│   │   ├── prompts.py            # 判定 / 复核 / 身份核验提示词
│   │   └── orchestrator.py       # 显式阶段机与端到端编排
│   ├── ingestion/                # A：采集与范围
│   │   ├── clients.py            # Semantic Scholar / OpenAlex
│   │   ├── disambiguation.py     # 标题为主键的三态消歧
│   │   ├── representative.py     # 代表作打分 + 权重扰动
│   │   ├── citations.py          # 翻页采集 + 来源级去重/版本合并
│   │   └── budget.py             # 检索/下载/LLM/墙钟预算
│   ├── fulltext/                 # B：全文与定位
│   │   ├── resolver.py           # 五跳回退 + 原因码
│   │   ├── venue.py              # 第 4 跳：ACL/arXiv/OpenReview/PMLR 地址推导
│   │   ├── grobid.py             # GROBID 客户端（PDF→TEI，失败静默降级）
│   │   ├── tei_resolver.py       # 五跳 + 会议仓库 + TEI 升级 + attempts.jsonl 留痕
│   │   ├── parser.py             # GROBID TEI / PyMuPDF 兜底
│   │   ├── paginate.py           # 页码回填（GROBID 8.x 无 <pb>）
│   │   ├── anchor.py             # ref→biblio 终判、区间展开、假阳性过滤
│   │   └── context.py            # ±1 / ±3 / 整段三档窗口
│   ├── judgment/                 # C：判定、身份与输出
│   │   ├── classifier.py         # 三维标签 → 业务类别
│   │   ├── identity.py           # 头衔核验（必须有外部来源）
│   │   ├── dedup.py              # 支持单元去重
│   │   └── policy.py             # 显式策略机与决策日志
│   ├── report/
│   │   ├── renderer.py           # 模板 + 槽位
│   │   ├── validators.py         # 提交前一致性检查
│   │   └── template.md
│   └── utils/                    # HTTP 限流退避、磁盘缓存、文本工具
├── tests/                        # 21 个单元/端到端测试
├── .github/workflows/ci.yml
├── pyproject.toml
├── requirements.txt
├── .env.example
└── LICENSE
```

## 4. 快速开始

要求 Python 3.10+。

```bash
cd assignment1-citation-agent
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

pip install -e ".[dev,pdf]"

# 离线 smoke test：不访问网络，使用 examples/demo 的合成数据
citation-agent run --config configs/demo.yaml --offline --out outputs/demo

# 校验报告与证据表
citation-agent validate \
  --evidence outputs/demo/evidence.json \
  --report outputs/demo/report.md

# B 线全文与定位验收统计（命中率 / 锚定抽检 / 失败案例集）
python scripts/fulltext_stats.py --run outputs/demo --out outputs/b-fulltext

# 单元测试
pytest
```

离线 demo 的预期覆盖统计：

| 环节 | 数量 |
|---|---|
| 候选被引 | 6 |
| 成功获取全文 | 5 |
| 定位到目标语境 | 5 |
| 计入正向 | 2（E01 方法采用、E02 方法扩展） |
| 仅数据复用 | 1（E03） |
| 背景/负向过滤 | 2（E04、E05） |
| 无全文 | 1（E06） |

## 5. 输入配置

完整字段见 [docs/data_contracts.md](docs/data_contracts.md)。最小示例：

```yaml
scholar:
  name: 陈露
  name_variants: [Lu Chen, Chen Lu, L. Chen]
  homepage: https://coai-sjtu.github.io/
  affiliation: Shanghai Jiao Tong University
  orcid: "0000-0001-8687-4806"
  year_from: 2015
  year_to: 2026
  whitelist_titles:
    - "LGESQL: Line Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local Relations"
    - "WebSRC: A Dataset for Web-Based Structural Reading Comprehension"
  budget:
    max_searches: 200
    max_downloads: 80
    max_llm_calls: 500
    max_wall_seconds: 1800
```

关键约束：

- **不要用 authorId 当入口**。S2 的 author 记录会串号；本实现以标题集合 + 白名单为主键，姓名只作弱信号。
- 更换学者时应重新核对主页、题名、合作者、ORCID、DBLP 档案和锚点 DOI。
- 预算不是形式字段：任一额度用尽即停止，并在覆盖统计中注明中断位置。

## 6. 真实运行

只执行 A 采集与范围时，使用下面两条命令。第二条会检查交接字段，并用相同原始响应分别按完整和减半预算重放。详见 [A 模块说明](docs/a_ingestion.md)。

```bash
citation-agent collect --config configs/chenlu.yaml --out outputs/chenlu-2015-2026
python scripts/check_collection.py outputs/chenlu-2015-2026
```

完整运行可通过环境变量设置 S2_API_KEY、OPENALEX_API_KEY 和 LLM_API_KEY。已有采集快照时，在下面的命令末尾追加 `--replay outputs/chenlu-2015-2026` 即可复用 A 的结果，B、C 仍按配置执行。

```bash
citation-agent run --config configs/chenlu.yaml --out outputs/chenlu
```

没有 LLM 密钥时会自动降级为关键词基线，报告仍可生成，但判定质量有限；证据的 `judge_method`（`llm` / `heuristic`）会写入 JSON/CSV，关键词判出的“正向”单列 `heuristic_positive`，不计入正向支持单元。

真实运行前会做输入体检：`scholar.homepage` 仍是 `example.org` 占位、`whitelist_titles` 为空会直接报错并提示补齐；ORCID 缺失只记“输入配置告警”，不阻塞流程。

### 6.1 起 GROBID（B 线，拿到 ref 锚点必须）

```bash
# docker.io 直连在国内常被 reset；改用镜像源再打回官方标签
docker pull docker.1ms.run/lfoppiano/grobid:0.8.1
docker tag  docker.1ms.run/lfoppiano/grobid:0.8.1 lfoppiano/grobid:0.8.1

# 宿主为 cgroup v2 时，容器默认启动会因 JDK CgroupV2Subsystem NPE 直接退出，
# 必须显式关掉 container support（其余参数是镜像自带的，别丢）
docker run -d --name grobid -p 8070:8070 \
  -e GROBID_SERVICE_OPTS="-XX:-UseContainerSupport -Djava.library.path=grobid-home/lib/lin-64:grobid-home/lib/lin-64/jep --add-opens java.base/java.lang=ALL-UNNAMED --add-opens java.base/sun.nio.ch=ALL-UNNAMED --add-opens java.base/java.io=ALL-UNNAMED" \
  lfoppiano/grobid:0.8.1

# 自检：约 25 秒后返回 true（首次启动要加载模型，内存约 4GB）
curl -s http://localhost:8070/api/isalive
```

`configs/chenlu.yaml` 里 `fulltext.grobid_url` 默认指向 `http://localhost:8070`。不希望用 GROBID 时把它置空即可：此时全部 PDF 走 PyMuPDF 纯文本兜底，`is_approx` 全为 True，报告会如实声明“无 ref 锚点”。

无论成功还是降级，每个来源的取全文轨迹都写在 `data/fulltext/attempts.jsonl`（`grobid_unavailable` / `no_biblio_anchors` 等信号在成功路径上不会进 `decisions.jsonl`，所以 B 线单独留痕）。

**两个已踩过的坑（真实数据才暴露，合成样本测不出来）：**

1. GROBID 0.6+ 把正文引用标签从 `@type="biblio"` 改成 `@type="bibr"`。只认旧标签会让锚定链路整体失效，`parser.BIBLIO_REF_TYPES` 现在同时接受两者。
2. GROBID 8.1 实测**不输出任何 `<pb>`**（9 页 PDF、带不带参数都是 0 个），页码全靠 `paginate.py` 用原始 PDF 反查句子文本补回。

### 6.2 B 线验收统计

```bash
python scripts/fulltext_stats.py --run outputs/chenlu --out outputs/b-fulltext
```

产出四件：`fulltext_hit_rate.json`（命中率、原因码分布、TEI 结构化率）、`anchor_spotcheck.csv`（确定性抽 30 条、带空人工判定列的锚定抽检表）、`locate_failures.json`（五跳失败 + 有全文但未定位的候选）、`fulltext_report.md`（以上三者的可读汇总）。

### 当前实现状态（务必阅读）

| 能力 | 状态 |
|---|---|
| S2 / OpenAlex 检索与引用翻页 | 已实现，含 429 退避、磁盘缓存、1.1s/域名限流 |
| 三态消歧、代表作扰动 | 已实现并有单测 |
| 五跳全文回退框架 | 已实现 URL 候选与原因码；第 4 跳（ACL Anthology / OpenReview / PMLR / arXiv）已按元数据定向推导，用标题检索会议库仍留 TODO |
| GROBID TEI 解析与 ref→biblio 锚定 | 已实现并用合成 TEI 验证 |
| 真实 PDF → TEI | **已接线**：配置 `fulltext.grobid_url` 后，下载的 PDF 交给 GROBID 转 TEI 并落盘为 `.xml`，由 `parser.load_document` 的后缀分流自动走 TEI 解析；服务不可用时退回 PyMuPDF 纯文本并在 `data/fulltext/attempts.jsonl` 记 `grobid_unavailable` |
| 页码 / 坐标 | **已回填**：GROBID 8.x 实测不输出 `<pb>`（0 个），因此用 `paginate.py` 拿原始 PDF 逐页反查句子文本补页码（归一化抹平断行/连字符/大小写）；TEI 自带的 `<pb>` 优先。命中则 `is_approx=False`。坐标（`generateTeiCoordinates`）已请求但尚未消费 |
| LLM 判定 + 短引校验 | 已实现；短引失败自动降级 `unclear` |
| 身份核验 | 已实现：第一+末位作者都查；S2 ORCID 优先，ORCID 需通过 display_name 逐位匹配 + paperCount≥1 校验才给 high；机构别名表匹配（不做子串包含）；作者重叠 ≥3 为高置信；只查可用 `max_identity_calls`，不抢引文预算 |
| 100 条标注集与 macro-F1 | 已实现；`citation-agent evaluate` 输出每类 P/R、混淆矩阵、bootstrap 95% CI 与短引忠实度；支持 SciCite / ACL-ARC（含 CompareOrContrast 与 dataset 线索） |
| 复核与投票 | 已实现：四类正向/复用证据二次审查；复核失败标 `skipped` 并记“复核未执行”；`vote_samples > 1` 启用多次采样投票 |
| 报告一致性与编号回查 | 已实现，`validation.json` 必须为 `ok: true`；正文/附录编号集合双向核对，编号连续；摘要/覆盖表/正文统一由支持单元导出 |

## 7. 输出物

每次运行在 `--out` 目录生成：

| 文件 | 内容 |
|---|---|
| `report.html` | 中文调研报告（交付形态，带打印 CSS）：逐篇代表作一节 + 五要素证据块 + 适用条件 + 客观分析（评测错分对 + 运行内异常信号）+ 运行时局限 + 评测结果（含基线限定语） |
| `report.md` | 报告 Markdown 中间产物，结论带 `[E01]` 编号 |
| `evidence.json` / `evidence.csv` | 证据表：来源、所读版本、位置、短引、三维标签、导出类别、身份核验（relation/anchor/confidence/titles）、判定来源、复核状态、链接 |
| `coverage.json` | 七段分母覆盖统计 + 冲突单元、独立来源数、关键词降级计数、身份未核验、近似位置、短引失败 |
| `decisions.jsonl` | 触发条件 → 观察 → 动作 → 结论变化 |
| `disambiguation.json` | 消歧三态表（确认/排除/待定） |
| `validation.json` | 报告一致性校验结果 |
| `run_meta.json` | 预算用量、独立支持单元数、运行模式 |

报告是**由证据表渲染**的，不是自由生成；模板槽位见 `src/citation_agent/report/template.md`。

## 8. 判定口径

三维标签：

| 维度 | 取值 |
|---|---|
| 对象 | `method` / `data` / `result` / `none` |
| 功能 | `use` / `extend` / `compare` / `background` |
| 立场 | `positive` / `neutral` / `negative` / `unclear` |

导出规则（写死在代码中）：

```text
method_adopt   = 对象=method 且 功能=use   且 立场≠negative
method_extend  = 对象=method 且 功能=extend 且 立场≠negative
result_positive= 立场=positive 且 对象≠none
data_reuse     = 对象=data   且 功能=use      （单独统计，不计入方法采用）
comparison     = 功能=compare
background     = 功能=background 或 对象=none
negative       = 立场=negative
unclear        = 证据不足 / 短引校验失败
```

计入正向的集合是 `method_adopt`、`method_extend`、`result_positive`。报告措辞固定为“**N 篇独立文献**支持”，不写“N 条证据”。

## 9. 指标与验收

| 环节 | 指标 | 合理区间 | 当前脚手架 |
|---|---|---|---|
| 消歧 | 白名单内正确率 | ≥95% | 单测覆盖三态，真实集待人工抽检 |
| 代表作 | 扰动后名单稳定率 | ≥2/3 篇稳定 | 已实现 |
| 采集 | 去重后召回 | ≥90% | S2 和 OpenAlex 合并后，逐篇对照 OpenCitations 的同期 DOI 子集 |
| 全文 | 命中率 | ≥70% | 依赖真实 OA 链接 |
| 锚定 | 引用句定位准确率 | ≥80% | 合成 TEI 用例通过，真实 PDF 待接 GROBID |
| 判定 | macro-F1 | 60–75 正常 | 100 条 seed 集关键词基线 0.7454，95% CI [0.6470, 0.8211]；接 LLM 或替换 SciCite/ACL-ARC 子集后重跑 |
| 判定 | 计入类精确率 | ≥80% | 短引校验 + 校验器兜底 |

评测数据说明：`examples/eval/gold_labels.jsonl` 是覆盖八类的 100 条 **seed 集**，只用于验证评测管线（含 bootstrap CI 与短引忠实度）。正式报告请替换为真实标注：

```bash
# SciCite / ACL-ARC 子集，自动映射到本项目八类
citation-agent evaluate --gold data/scicite_subset.jsonl --mapping scicite --out outputs/eval
# 或两人独立标注后，用同一命令按八类 gold 评测，并另行报告 Cohen's kappa
```

消融建议（同一脚本重跑即可）：去章节标题、去扩窗、heuristic vs LLM、单次判定 vs 复核。

## 10. 三人纵切分工

| 线 | 负责人 | 负责目录 | 独立产出 |
|---|---|---|---|
| A 采集与范围 | 待定 | `ingestion/` | 消歧三态表、代表作扰动报告、被引召回比对记录 |
| B 全文与定位 | 待定 | `fulltext/` | 全文命中率、锚定准确率抽检、失败案例集 |
| C 判定与输出 | 待定 | `judgment/` + `report/` | 100 条标注集与 F1、身份核验存证、决策日志 |

接口只有三处：A 交白名单/代表作/被引清单（带去重键）；B 交锚定后的证据条目（带位置与校验标记）；C 消费证据做判定，判不了退回 B 补上下文。字段定义见 [docs/data_contracts.md](docs/data_contracts.md)，**谁改字段谁在 PR 里写原因**。

详细交接与验收标准见 [docs/division_of_work.md](docs/division_of_work.md)。

## 11. GitHub 协作规范

- `main` 只接受 PR；每人从 `feat/a-*`、`feat/b-*`、`feat/c-*` 开分支。
- 提交前必须跑：`pytest`、`ruff check src tests`、`citation-agent run --config configs/demo.yaml --offline`。
- **禁止提交**：`.env`、API key、`data/`、`outputs/`、下载的 PDF、`.cache/`。`.gitignore` 已覆盖。
- 数据契约变更必须同时更新 `docs/data_contracts.md` 和相关单测。
- 报告中的每个数字都必须能由脚本复现；不允许手改 `coverage.json` 或 `evidence.json`。
- 人工修正证据时，在 `note` 写明“人工修正 + 理由”，并在报告中单列。

## 12. 后续路线

1. B：接入 GROBID，产出 TEI；用 `<pb>` 回填页码与坐标。
2. B：补 ACL Anthology / OpenReview / PMLR 的定向检索；区间引用展开接入真实解析。
3. C：接 NLI 复核与三跑投票；身份核验接入官方名单页并保存页面片段。
4. A：由 C 独立核对消歧抽样表，保留复核理由。
5. 全员：自标 100–200 条测试集，报 macro-F1、每类 P/R 与混淆矩阵。
6. 可选：证据表单页 HTML、代表作-引用者二分图。

## 13. 许可

MIT，见 [LICENSE](LICENSE)。示例数据为合成数据，仅用于 smoke test，不代表任何真实学者。
