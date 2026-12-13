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
│   │   ├── manual_corpus.py      # 人工下载语料装配（清单 + 本地 PDF + 体检结果）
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

# 真实语料：人工下载清单 + 本地 PDF，不联网重查
citation-agent run --config configs/chenlu.yaml --corpus manual --out outputs/manual

# 在真实引用语境标注集上评测（并跑消融）
citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl --out outputs/eval_pdf_gold --heuristic --ablations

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
| 计入正向 | 0（关键词降级正向 2 条单列，不计入） |
| 仅数据复用 | 1（E03） |
| 背景/负向过滤 | 2（E04、E05） |
| 无全文 | 1（E06） |

`--corpus manual` 的真实语料预期：清单 63 行 → 版本归一后 45 条来源 → 45 篇全部尝试（其中 13 篇 PDF 截断，单列不可解析）→ 13 个支持单元、16 条证据；详见 `outputs/manual/coverage.json`。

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

### 5.1 换一位学者（默认仍是陈露）

不带任何参数时跑的就是 `configs/chenlu.yaml` 里的陈露。要检索别人，有两条路，都不用改默认配置：

```bash
# 路子一：命令行临时覆盖，换人不换文件
citation-agent run --config configs/chenlu.yaml --corpus manual \
  --scholar 张伟 --affiliation 清华大学 --orcid 0000-0002-1825-0097 \
  --homepage https://www.tsinghua.edu.cn/zhangwei \
  --variant "Wei Zhang" --whitelist-file zhangwei_titles.txt \
  --citlist examples/scholars/zhangwei/citlist/downloads.csv \
  --fulltext-dir examples/scholars/zhangwei/fulltext \
  --out outputs/zhangwei

# 路子二：生成独立配置，之后只改 yaml
citation-agent new-scholar --scholar 张伟 --affiliation 清华大学 \
  --homepage https://www.tsinghua.edu.cn/zhangwei --orcid 0000-0002-1825-0097
# 生成 configs/张伟.yaml（已存在则要求 --force）
```

换人时程序会自动作废旧学者的 `name_variants`、`whitelist_titles`、`collaborators`、`orcid` 与报告标题——否则陈露那四篇代表作会给新学者的每条记录凭空加 5 分。

两条语料线对输入的要求不一样：

- `--corpus manual`：只认本地清单，`manual.representatives` 必须显式列出代表作（清单 `downloads.csv` 的 `rep` 列与之对应），不需要主页和白名单。
- `--corpus online`：首跳是学者主页的作品列表，`--homepage` 必填；`--whitelist-file` 可不给，但缺了代表作锚点，消歧只剩姓名+机构，代表作打分稳定性下降（会在 `decisions.jsonl` 里留一条 preflight 告警）。在线线还建议补 `collection.anchor_doi` 与 `dblp_pid`。

## 6. 真实运行

只执行 A 采集与范围时，使用下面两条命令。第二条会检查交接字段，并用相同原始响应分别按完整和减半预算重放。详见 [A 模块说明](docs/a_ingestion.md)。

```bash
citation-agent collect --config configs/chenlu.yaml --out outputs/chenlu-2015-2026
python scripts/check_collection.py outputs/chenlu-2015-2026
```

三种语料入口，由 `--corpus` 选择：

| 入口 | 数据 | 是否联网 | 用途 |
|---|---|---|---|
| `demo`（`--offline`） | `examples/demo` 合成数据 | 否 | 管线自检 |
| `manual` | `examples/manual/citlist/downloads.csv` + 本地 PDF | 否（可加 `--offline`） | **真实文献上的端到端运行** |
| `online` | S2 / OpenAlex 实时采集 | 是 | 需要 API key |

```bash
# 真实语料（推荐：不依赖任何密钥即可产出真实证据）
citation-agent run --config configs/chenlu.yaml --corpus manual --out outputs/manual

# 在线实时采集
cp .env.example .env
# 填入 LLM_API_KEY / S2_API_KEY / OPENALEX_MAILTO（至少配 S2）
# .env 会被 CLI 与编排层自动读取（src/citation_agent/utils/env.py），不用再手动 export；
# 若 shell 里也设了同名变量，以 shell 的为准。
citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/chenlu
```

在线线第一跳是 dblp（取学者作品列表）。dblp 对脚本常返 202 反爬挑战页，此时命令会在十秒内直接报错并提示改用 `--corpus manual`，不会跑满预算再交白卷。

已有采集快照时，在 run/collect 命令末尾追加 `--replay outputs/chenlu-2015-2026` 即可复用 A 的结果，B、C 仍按配置执行。

`--corpus manual` 的装配口径：

- 只收 `status ∈ {ok, manual_ok}` 且本地存在的 PDF；同标题重复文件按版本归一去重；
- `pdf_health.json` 里截断/无 EOF 的 PDF 单列 `pdf_corrupt`，**不计入成功获取全文**（原先下载脚本只校验 HTTP 200，把 13 篇截断文件记成了成功）；
- 引用者作者名来自可选侧表 `examples/manual/citlist/authors.csv`；没有侧表就留空、身份一律 unverified，不从 PDF 元数据臆测作者；
- 代表作来自 `manual.representatives` 人工核验清单，不重新拉被引数与打分（报告里会注明）。

没有 LLM 密钥时会自动降级为关键词基线，报告仍可生成，但判定质量有限；证据的 `judge_method`（`llm` / `heuristic`）会写入 JSON/CSV，关键词判出的“正向”单列 `heuristic_positive`，不计入正向支持单元。

**注意**：`.env` 里有 `LLM_API_KEY` 时，`run` 会**自动**走 LLM 判定，不需要额外开关；想复现规则基线要先把 `LLM_API_KEY` 置空（`run` 没有 `--heuristic`，那是 `evaluate` 的参数）。`--corpus demo` 例外，它固定不调 LLM——早先 `.env` 配好 key 后，demo 自检会因为连接超时耗光 120 秒墙钟预算，5 条证据掉成 1 条，已改掉。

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

`configs/chenlu.yaml` 里 `fulltext.grobid_url` **当前置空**：本机没起 GROBID，manual 语料也用不到 TEI，显式走 PyMuPDF 纯文本兜底（`is_approx` 全为 True，报告会如实声明“无 ref 锚点”）。要拿到 `ref` 锚点，按上面两步起服务后把该行改回 `"http://localhost:8070"`，代码不用改。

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
| **人工下载语料模式** | 已实现：`--corpus manual` 读清单 + 本地 PDF，损坏文件单列，可完全离线复现 |
| 五跳全文回退框架 | 已实现 URL 候选与原因码；第 4 跳（ACL Anthology / OpenReview / PMLR / arXiv）已按元数据定向推导，用标题检索会议库仍留 TODO |
| GROBID TEI 解析与 ref→biblio 锚定 | 已实现并用合成 TEI 验证 |
| 真实 PDF → TEI | **已接线**：配置 `fulltext.grobid_url` 后，下载的 PDF 交给 GROBID 转 TEI 并落盘为 `.xml`，由 `parser.load_document` 的后缀分流自动走 TEI 解析；服务不可用时退回 PyMuPDF 纯文本并在 `data/fulltext/attempts.jsonl` 记 `grobid_unavailable` |
| 页码 / 坐标 | **已回填**：GROBID 8.x 实测不输出 `<pb>`（0 个），因此用 `paginate.py` 拿原始 PDF 逐页反查句子文本补页码（归一化抹平断行/连字符/大小写）；TEI 自带的 `<pb>` 优先。命中则 `is_approx=False`。坐标（`generateTeiCoordinates`）已请求但尚未消费 |
| LLM 判定 + 短引校验 | 已实现；短引失败自动降级 `unclear` |
| 身份核验 | 已实现：第一+末位作者都查；S2 ORCID 优先，ORCID 需通过 display_name 逐位匹配 + paperCount≥1 校验才给 high；机构别名表匹配（含上海交通大学/SJTU，不做子串包含）；作者重叠 ≥3 为高置信；只查可用 `max_identity_calls`，不抢引文预算 |
| 高影响力引用者口径 | 只有 `individual_positive`（个人明确评价）与 `team_work`（团队工作）进高影响力；`coauthor_only`（仅共同署名）单列且不计入；未核验只列来源编号 |
| 评测 | `citation-agent evaluate` 输出每类 P/R、混淆矩阵、bootstrap 95% CI；支持多标注集并排（真实 PDF 语境集为主集，模板自造集仅作管线自检）；支持 SciCite / ACL-ARC 映射 |
| 消融 | `--ablations` 一键跑：去章节脚手架 / 只给引用句 / 关键词基线对照，写 `ablation_report.json` |
| 复核与投票 | 已实现：四类正向/复用证据二次审查；复核失败标 `skipped` 并记“复核未执行”；`vote_samples > 1` 启用多次采样投票 |
| 报告一致性与编号回查 | 已实现，`validation.json` 必须为 `ok: true`；正文/附录编号集合双向核对，编号连续；摘要/覆盖表/正文统一由支持单元导出 |

### 短引忠实度为什么在关键词模式下写“不适用”

关键词基线直接把引用句本身当短引，回查必然命中；这个 1.0 没有任何信息量。因此 `evaluate` 只在 LLM 模式输出该指标，关键词模式写 `null`，报告显示“不适用”。要证明“短引没编造”，请用 LLM 模式重跑同一批 gold。

## 7. 输出物

每次运行在 `--out` 目录生成：

| 文件 | 内容 |
|---|---|
| `report.html` | 中文调研报告（交付形态，带打印 CSS）：逐篇代表作一节 + 五要素证据块 + 适用条件 + 客观分析（评测错分对 + 运行内异常信号）+ 运行时局限 + 评测结果（含基线限定语） |
| `report.md` | 报告 Markdown 中间产物，结论带 `[E01]` 编号 |
| `evidence.json` / `evidence.csv` | 证据表：来源、所读版本、位置、短引、三维标签、导出类别、身份核验（relation/anchor/confidence/titles）、判定来源、复核状态、链接 |
| `coverage.json` | 七段分母覆盖统计 + 冲突单元、独立来源数、关键词降级计数、损坏 PDF、身份未核验、近似位置、短引失败 |
| `decisions.jsonl` | 触发条件 → 观察 → 动作 → 结论变化（身份降级按汇总记一条，不再逐来源刷屏） |
| `disambiguation.json` | 消歧三态表（确认/排除/待定）；manual 模式下为空表 |
| `validation.json` | 报告一致性校验结果 |
| `run_meta.json` | 预算用量、独立支持单元数、运行模式 |
| `ablation_report.json`（`evaluate --ablations`） | 去章节脚手架 / 只给引用句 / 关键词基线对照的 macro-F1 |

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
| 消歧 | 白名单内正确率 | ≥95% | 单测覆盖三态；真实侧见 `docs/sources/verified_sources.md` 的同名案例（CNKI 8 条仅 1 条本人） |
| 代表作 | 扰动后名单稳定率 | ≥2/3 篇稳定 | 已实现（在线模式）；manual 模式代表作来自核验清单 |
| 采集 | 去重后召回 | ≥90% | S2 和 OpenAlex 合并后，逐篇对照 OpenCitations 的同期 DOI 子集；manual 语料 63 行 → 45 条可用（13 篇截断单列 `pdf_corrupt`） |
| 全文 | 命中率 | ≥70% | 依赖真实 OA 链接 |
| 锚定 | 引用句定位准确率 | ≥80% | 合成 TEI 通过；真实 PDF 走关键词降级，**未人工抽检 30 条**，不能声称达标 |
| 判定 | macro-F1 | 60–75 正常 | 真实 PDF 语境集（34 条）：接交大 `deepseek-chat` **0.4597**，CI [0.3486, 0.7437]，短引忠实度 1.0；同一 batch 的关键词基线 0.1143，CI [0.0400, 0.2083]。模板自造集 0.7454 仅作管线自检，不代表真实质量 |
| 判定 | 计入类精确率 | ≥80% | LLM 模式：data_reuse P=1.000、comparison P=1.000、background P=0.737；method_adopt/negative 在真实集支持为 0，无从计算 |

评测数据说明：

- `examples/eval/gold_pdf_contexts.jsonl`（34 条，**真实 PDF 语境**，主集）：从 44 篇可读被引文献正文定位得到，类别分布 background 15 / data_reuse 9 / comparison 7 / result_positive 2 / method_extend 1，method_adopt、negative、unclear 为 0。这是报告第六节的主集。
- `examples/eval/gold_labels.jsonl`（100 条，模板自造 seed 集）：只验证评测管线，`context == sentence`，短引忠实度对该集不适用；报告里与主集并排但**不作为系统质量结论**。
- canonical 全量运行：`outputs/manual_run24`（接交大 `deepseek-chat`，72 篇 / 定位 39 / 证据 48，`validation_ok=true`）；规则基线对照为 `outputs/manual`。真实语料上类别偏保守（48 条里 background 34、data_reuse 0），原因与后续改法见 `docs/sources/verified_sources.md` §20。

```bash
# 主集评测 + 消融
citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl --out outputs/eval_pdf_gold --heuristic --ablations
# SciCite / ACL-ARC 子集，自动映射到本项目八类
citation-agent evaluate --gold data/scicite_subset.jsonl --mapping scicite --out outputs/eval_scicite
```

已跑出的消融（真实主集，关键词模式，均在修订后 gold 上重跑）：baseline 0.1143 / no_window 0.1323 / no_section 0.1143。
`no_section` 与 baseline 相同是数据性质导致的——真实集 34 条的 `section_title` 全为空，章节脚手架在这份 gold 上无从消融；要测这一项必须先回填章节标题（接 GROBID 或人工补标）。

> 2026-12-13 修了四条 gold 的句界（G010/G026 补上评价对象与结果句、G019 改锚到 p.14 真正点名 WebSRC 的实验设置、G030 裁掉跨双栏残句），category 一条未改。修完关键词基线的 data_reuse 命中从 6 条降到 5 条（G019 的新句子不含 heuristic 依赖的 "dataset/webpage" 词），macro-F1 因此从 0.1333 落到 0.1143。这是按真实引用句计分的结果，不再回到旧值。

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
