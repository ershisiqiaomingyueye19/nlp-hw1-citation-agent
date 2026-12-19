# 学者引用影响力调研智能体（citation-agent）

面向 NLP 课程作业一的可复现脚手架：以指定学者为起点，筛选代表作，采集后续被引文献，进入正文定位引用语境，判定引用关系，最终生成**每条结论都能回查原文**的中文调研报告与证据表。

> 设计原则：检索、翻页、限流、缓存、去重、下载、解析、切句、写盘、报告渲染全部交给固定代码；引用语境的判定必须由模型完成，代码只做规则兜底与复核。因此**没有 LLM 时 `run` 会直接拒绝启动**（要求 `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`），只有显式 `--allow-heuristic` 才退化成关键词基线，并在报告里标注“非模型结论”。

## 界面

启动台（填学者 → 开跑 → 看板/报告/证据三件产物）：

![启动台](docs/assets/launcher.png)

看板（代表作卡、引用者关系图谱、逐条证据）：

![看板上半：代表作与关系图](docs/assets/dashboard_top.png)

![看板下半：系统评测与运行缓存](docs/assets/dashboard_eval.png)

运行设置页（`/settings.html`）：数据源开关、联网/缓存口径、判定口径都在这一页（左侧导航 + 开关行 + 底部保存条），存到 `data/ui_settings.json`；启动台只显示一行摘要，命令行仍是最终覆盖（见 4.2）。

运行进度：跑起来后启动台第 2 栏按 6 个阶段（取数 → 选代表作 → 召回 → 读全文 → 聚合 → 出产物）画真实进度条，并给出「已处理 n/N 篇 · 已定位语境 · 已判读 · 预计还需」与当前动作说明。进度由子进程写进 `outputs/<run>/progress.json`（原子替换），页面轮询读它，所以关页面、重启浏览器再打开都能接回同一次运行；进程异常退出时该文件落 `status=failed`，不会留下一根停在 40% 的假条。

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

筛选用到的第三方信号全部来自运行时接口，不读本地预置语料：

- Semantic Scholar 的引用级 `contexts / intents / isInfluential`：只用于排序与交叉核验，片段当线索、不当正文证据；
- OpenAlex 的 `cited_by_count` 与 S2 的 `hIndex`：识别高被引引用者，与“院士/Fellow”头衔分栏；
- 头衔核验仍以公开名单命中为准，名单文件可用 `identity.titles_registry` 置空关闭。

## 2.1 不硬编码任何实体（可检验）

作业允许设置筛选标准，但不允许把“答案”写进程序：学者姓名、论文标题、DOI、ORCID、机构名都只能来自配置与运行时接口。这条约束由测试守着，不靠自觉：

- `tests/infra/test_no_hardcoded_entities.py` 反向读取 `configs/chenlu.yaml`，断言配置里的姓名、署名词形、ORCID、机构名**不出现在 `src/` 任何一行**；
- 同一测试扫描源码里的真实 DOI / ORCID / Semantic Scholar 作者 ID 字面量，只放行两类非实体串：出版商 DOI 前缀（如 `10.18653/v1/`）与全零占位 ORCID；
- 机构别名不是内置表，而是配置项 `identity.affiliation_aliases`（中文机构名 → 英文名/缩写），程序启动时注入；姓名歧义度也不用姓氏表，改为“单词姓名”+“名册里同名者挂靠 ≥2 个机构”两条运行时规则；
- 判定提示词里的示例一律用虚构名称（`GraphNet`/`TabSQL` 这类），不放任何真实论文。

换学者时只改 `configs/generated/<slug>.yaml`（或用 `new-scholar` 生成），流水线参数不动。

## 3. 目录结构

```
assignment1-citation-agent/
├── configs/
│   └── chenlu.yaml               # 上海交通大学陈露，2015–2026
├── docs/
│   ├── architecture.md           # 阶段机、决策规则、失败路径、模块边界与缓存布局
│   ├── methodology.md            # 判定口径与指标解释（看板里不再写原理，统一看这里）
│   ├── api_setup.md              # 密钥与公开接口怎么配（统一放 .env）
│   ├── data_contracts.md         # A/B/C 交接字段与必填校验
│   └── division_of_work.md       # 三人纵切分工与验收标准
├── examples/identity/            # 只放人工同名核验表；头衔名单改为运行时下载，不入库
├── scripts/                      # 全部是薄壳：只把参数转给包内实现，便于直接 python 调用
│   ├── open_dashboard.py         # → citation_agent.web:main
│   ├── fulltext_stats.py         # → citation_agent.tools.fulltext_stats:main
│   ├── check_collection.py       # → citation_agent.tools.check_collection:main
│   ├── check_github.py           # → citation_agent.tools.check_github:main
│   └── verify_gold_quotes.py     # → citation_agent.tools.verify_gold_quotes:main
├── src/citation_agent/
│   ├── schemas.py                # 所有跨模块数据契约
│   ├── config.py                 # YAML 默认值 + 深度合并 + .env 读取
│   ├── paths.py                  # 缓存/数据/产物位置策略（相对路径按项目根）
│   ├── cli.py                    # run / collect / evaluate / validate / env-check / cache / library
│   ├── agent/
│   │   ├── llm.py                # OpenAI 兼容客户端（无密钥时 preflight 失败）
│   │   ├── prompts.py            # 判定 / 复核 / 身份核验提示词
│   │   ├── orchestrator.py       # 显式阶段机与端到端编排
│   │   └── stages/               # collect / locate / judge / aggregate 四个阶段
│   ├── ingestion/                # A：采集与范围
│   │   ├── clients.py            # Semantic Scholar / OpenAlex
│   │   ├── clarivate.py          # Clarivate WoS Starter（可选源，默认关闭、未联调）
│   │   ├── sources.py            # 数据源开关（关掉的源一次请求都不发）
│   │   ├── discovery.py          # 候选池补充（ORCID / Crossref / DBLP / WoS）
│   │   ├── disambiguation.py     # 标题为主键的三态消歧
│   │   ├── representative.py     # 代表作打分（score / band / rank 三口径）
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
│   │   ├── evaluation.py         # macro-F1 / 消融 / 通用大模型对照
│   │   ├── dedup.py              # 支持单元去重
│   │   └── policy.py             # 显式策略机与决策日志
│   ├── impact/                   # 论文之外的影响力（GitHub / 托管平台 / 产业界）
│   ├── report/                   # 报告这一件事，按“写 / 发 / 查 / 校”切开
│   │   ├── render/               # 产出物渲染
│   │   │   ├── markdown.py       # 报告各节
│   │   │   ├── html.py           # Markdown → 自包含 HTML
│   │   │   ├── dashboard.py      # 交互看板（单文件）
│   │   │   └── template.md       # 报告模板与 {{SLOT}} 槽位
│   │   ├── publish.py            # 渲染 + 落盘（report.md/html、dashboard.html）
│   │   ├── validate.py           # 提交前一致性检查（编号、字段、类别白名单）
│   │   └── review.py             # 人工复核表（review_evidence.csv 读写与汇总）
│   ├── web/                      # 本地看板服务：状态 / 表单 / 任务 / 目录 / 缓存 / 页面 / 路由
│   │   ├── state.py              # 唯一可变状态（目录常量 + JOBS），其余模块只读它
│   │   ├── forms.py              # 启动台表单 → 配置落盘 → 命令行拼装
│   │   ├── jobs.py               # 后台跑 run、日志尾、状态查询
│   │   ├── runs.py               # 扫描/选择/解析运行目录
│   │   ├── cache.py              # 缓存统计、裁剪、清理
│   │   ├── pages.py              # 启动台整页 HTML
│   │   ├── launcher.py           # 启动台模板与前端脚本
│   │   ├── launcher_body.py      # 启动台正文片段
│   │   ├── settings.py           # 运行设置（数据源开关 / 取数口径）→ data/ui_settings.json
│   │   ├── settings_page.py      # 设置页 HTML（/settings.html）
│   │   ├── app.py                # HTTP 路由与 handler
│   │   └── __main__.py           # python -m citation_agent.web
│   ├── tools/                    # 诊断与验收脚本的实现（不再是游离文件）
│   │   ├── fulltext_stats.py     # B 线全文/定位验收统计
│   │   ├── check_collection.py   # A 线召回与范围核验
│   │   ├── check_github.py       # impact 线 GitHub 信号抽查
│   │   └── verify_gold_quotes.py # 短引能否在原文回查
│   └── utils/                    # HTTP 限流退避、磁盘缓存、.env 读取、文本工具、进度快照（progress.py）
├── tests/                        # 只放测试，按 src 的层次一一对应，见 tests/README.md
│   ├── conftest.py               # 占位 LLM 环境变量，让用例不依赖本机 .env
│   ├── agent/                    # 编排层端到端（合成响应，不走公网）
│   ├── fulltext/                 # 取全文、TEI、页码、定位
│   ├── ingestion/                # 发现、去重、代表作筛选
│   ├── judgment/                 # 引用性质判定、身份核验
│   ├── report/                   # 报告渲染与一致性校验、人工复核表
│   ├── web/                      # 启动台、看板、缓存接口
│   ├── infra/                    # 与业务无关的硬约束（无硬编码、脱敏、下载闸）
│   └── tools/                    # 诊断脚本的单元测试
├── open_dashboard.bat            # Windows 双击打开启动台（输入学者用）
├── .github/workflows/ci.yml
├── pyproject.toml
├── requirements.txt
├── .env.example
└── LICENSE
```

分层原则只有两条：**同一个包里的模块只依赖它下游的包**（`web`/`report` 可以用 `judgment`/`fulltext`，反过来不行），**可变状态只允许出现在 `web/state.py`**——看板测试通过 `monkeypatch.setattr(web.state, "OUTPUT_ROOT", ...)` 改目录，其余模块一律 `state.X` 现读，拆分后这 15 处打补丁仍然有效。

## 4. 快速开始

要求 Python 3.10+。

```bash
cd assignment1-citation-agent
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate

pip install -e ".[dev,pdf]"

# 运行：按配置里的学者信息与年份范围实时抓取（唯一的语料来源）
citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/chenlu

# 一键打开启动台（先填学者与范围，点“开始分析”才抓取）
python scripts/open_dashboard.py --new
# Windows 双击根目录 open_dashboard.bat 即可（与上面这条等价）

# 在真实引用语境标注集上评测（并跑消融）
citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl --out outputs/eval --ablations

# 校验报告与证据表
citation-agent validate \
  --evidence outputs/live_1218_full/evidence.json \
  --report outputs/live_1218_full/report.md

# B 线全文与定位验收统计（命中率 / 锚定抽检 / 失败案例集）
python scripts/fulltext_stats.py --run outputs/live_1218_full --out outputs/b-fulltext

# 单元测试
pytest
```

覆盖数字随网络与配额变化，不存在固定预期值。当前有两轮可对照的运行：

- `outputs/live_1218_full`（2026-12-18，联网模式）：4 篇代表作、1481 篇候选施引、去重后 825 篇；取全文尝试 395 篇、成功 347 篇；定位 244 篇、判定 238 篇并全部由 LLM 判定；327 条正文证据归并 238 个支持单元，正向支持 5 个，`validation_ok=true`。该轮的 Wikidata 名册查询失败（`titled_sources=0`），是高影响力头衔线的覆盖缺口。
- `outputs/live_1218_titles4`（同日，`prefer-cache`）：名册抓到 2 份、7760 人，`titled_sources=14`；取全文 415 篇、成功 359 篇，334 条证据归并 243 个支持单元，正向支持 5 个。该轮只有 4 次真实 HTTP、LLM 真调 0 次：材料全部取自此前联网下载并落盘的全文与快照，本轮的差别只在“没有新发检索请求”，用到的地址与年龄见该目录 `cache_usage.json`。

### 4.1 一键打开看板

展示时不用记命令行，两种方式等价：

```bash
python scripts/open_dashboard.py            # 起本地服务并自动开浏览器（默认落在启动台）
python scripts/open_dashboard.py --run outputs/live_1218_titles4   # 直接看某次运行
python scripts/open_dashboard.py --file     # 不起服务，直接 file:// 打开
python scripts/open_dashboard.py --list     # 列出所有可打开的运行
citation-dashboard                          # 装过包后的等价命令（pip install -e .）
```

Windows 双击根目录 `open_dashboard.bat`：**不带参数时先打开启动台**（可输入学者），只有传 `--run DIR` 才直接进某次运行的看板（内部按 `py -3` → `python` 的顺序找解释器）。

实现全在 `citation_agent/web/`：`app.py` 是 HTTP 路由，`pages.py` 出启动台整页，`jobs.py` 起子进程跑 run，`runs.py` 扫目录，`cache.py` 管缓存，`state.py` 存唯一一份可变状态（目录常量与 `JOBS`）。`scripts/open_dashboard.py` 与根目录 `open_dashboard.bat` 都只是入口薄壳，等价于 `python -m citation_agent.web`。

- 不带 `--run` 且未加 `--new` 时，命令行直连会把最近一次非临时运行当默认目录；双击入口已固定为启动台，避免一打开就落到上一次的学者。
- 默认跳过 `_smoke*` 等临时运行，避免展示时点开半成品；`--list` 会标出 `[临时]`。
- `--new` 强制先打开启动台（不看历史结果），不带参数的 `open_dashboard.bat` 用的就是它。
- 默认在 `127.0.0.1:8765` 起静态服务，端口被占用会自动往后试 20 个；同时给出 `report.html` 的地址。
- 用本地服务而不是 `file://`，是因为部分浏览器会限制 `file://` 下的脚本，看板的筛选、搜索、溯源跳转可能失效。

看板底部有一块"运行缓存"（`GET /api/cache`、`POST /api/cache/prune|clear`、`POST /api/analyse`）：

- 显示接口响应（`http-*`）、模型判定（`llm_*`）、论文 PDF、本次运行快照四类的文件数与体积；
- 可按 200 MB 上限裁剪（最旧优先），或只清接口缓存——PDF 与判定缓存不在清理范围内；
- 可一键再分析：`replay` 重放本次运行的接口快照（最快），`online` 正常联网但复用已下载且标题核对一致的 PDF。两条路都不读预置语料，候选、定位、判定重新执行。
- `--file` 打开时这些按钮不生效，面板会提示改用本地服务。

### 4.2 启动台：先出面板，再开跑

双击根目录的 `open_dashboard.bat` 后只起本地服务并打开启动台（`GET /`），**不会直接开跑**。页面里填：学者姓名、机构、主页或 ORCID、年份范围；署名词形、研究主题关键词、高被引门槛在"高级选项"里。**在点"开始分析"之前，页面不会发出任何抓取请求**；默认学者陈露只作为"填入默认学者"按钮的提示值。

运行设置（`/settings.html`）是**唯一**的取数与判定配置入口：启动台里只留一行摘要（当前口径、启用几个源）和一个"修改设置"链接，不再重复放同样的下拉框。设置存成 `data/ui_settings.json`（普通 JSON，可删可手改，不进 git）：

- **数据源开关**：OpenAlex、Semantic Scholar、Crossref、ORCID、DBLP、OpenCitations、Clarivate Web of Science 各一个开关。关掉的源**一次请求都不发**——候选召回、施引枚举、按 DOI 补计数、身份核验里该源的分支全部跳过；决策日志与 `run_meta.cache.sources` 会写明"本轮没启用哪些源"，不会把少数据说成"检索为空"。
- **取数口径**：`network`（默认，联网优先、失败才用旧缓存）/ `prefer-cache` / `cache-only` / `off`，与命令行 `--cache-mode` 同一套语义。
- **判定口径**：`auto` / `cache-only`，与 `--llm-mode` 同一套语义。
- 页面左侧导航分"数据源 / 论文数据怎么取 / 判定调用 / 生效方式"四段，底部常驻保存条（未保存会提示，"恢复默认"一键回到内置默认）。
- 单次运行仍可用 `--disable-source <源>` / `--enable-source <源>` 覆盖设置页（命令行 > 设置页 > 各源默认）。
- Clarivate 需要机构订阅密钥（`.env` 的 `CLARIVATE_API_KEY`，请求头 `X-ApiKey`）。**代码已接入但尚未联调，默认关闭**；勾选但没配密钥时只会记一条"缺密钥、跳过"，不会伪造请求成功。

提交后与启动台的行为：

- 提交后后台执行 `citation-agent run --config … --corpus online --out outputs/live_<slug>_<时间>`，页面每 4 秒拉一次进度（状态、候选判定条数、正文证据条数、日志末尾），完成后给出看板与报告链接。
- 学者是陈露时沿用 `configs/chenlu.yaml`；换人时以它为模板生成 `configs/generated/<slug>.yaml`，只改身份与范围，不动流水线参数（预算、判定窗口、消融等）。
- 换人时模板里属于陈露的东西会被清掉：主页、ORCID、`Lu Chen` 署名词形、题目白名单、锚点 DOI/dblp、16 个 NLP 主题词、会议词表；引用年份跟随面板填的年份。否则会拿陈露的身份去检索别人。
- 身份线索放宽为"机构 / 主页 / ORCID 至少一项"：姓名 + 机构即可开跑，`_preflight` 会写一条降级告警（同名风险与漏检率上升），而不是拒绝启动；三者都没有时才报错。
- 主题关键词留空则不启用"题名不含主题词"的同名挡板；填了才按关键词过滤。
- 高被引门槛（默认 40）只影响"高被引引用者"标注，跨学科可调（如经济学 20、医学 60）。
- 历史运行在启动台下方列出（按该轮 `report.md` 的产出时间从新到旧，附时间列），链接形如 `/runs/<目录>/dashboard.html`，由同一个本地服务代理，不需要另起进程。

改了看板模板或前端脚本后，不必重跑抓取，直接按同一次运行的产物重渲染：

```bash
PYTHONPATH=src python -m citation_agent.cli republish --run outputs/live_1218_titles4
```

`republish` 只读该目录已有的 `run_meta.json`、`representatives.json`、`evidence.json`、`citing_papers.json`、`coverage.json`、`ecosystem.json`、`snippet_leads.json`，数字与结论完全不变，只换页面。

### 4.3 看板怎么读

看板只回答"这是什么、能点哪里"，判定口径与指标定义集中在 [docs/methodology.md](docs/methodology.md)（启动台与看板页脚的"口径说明"链接指向同一份文件，由本地服务以 `GET /docs/<file>` 直接读出）。

- **顶部 KPI**：代表作数、独立施引来源、正文证据、正向支持、S2 具影响力引用、高被引引用者（h-index ≥ 门槛）、S2 意图一致。每个数字都能在下方证据区落到具体条目。
- **代表作卡**：分数由被引 / 通讯作者 / 首位作者 / 末位作者 / 会议期刊 / 方向匹配 / 综述降权七项加权，条形图右侧是该项的贡献值。通讯标记取数据源 `is_corresponding`，不按位次推断；一作与通讯同权 0.5，通讯与末位互斥，同一人不重复拿分。完整权重表与被引归一的两套口径见 `docs/methodology.md`。
- **引用者关系图**：圆心是代表作，外环是去重后的施引文献，颜色是引用性质；每个节点都带"第一作者 + 年份"标签，悬停显示完整标题、作者、年份与会议、h-index 或已核验头衔，以及该处引用原文的片段。支持滚轮缩放、拖动平移、"显示/隐藏标签"。
- **图例可当筛选器**：点击任一颜色图例只看该性质，括号里是节点数；再点一次取消。
- **右侧"高影响力引用者"榜**：把图上最难读的信息列成条目（按已核验头衔 > S2 影响力 > h-index 排序），点任一条只看它名下的证据，再点取消。
- **点节点 = 筛证据**：点外环节点筛选该来源的证据并跳到证据区，点圆心筛选该代表作；证据卡上的黄色高亮是已核验短引，"溯源到原文"直达 DOI / arXiv / OpenAlex。
- **系统评测**：只放一条主口径（真实 PDF 语境的 46 条人工标注），给出 macro-F1、95% 区间、短引忠实度与三维准确率；分类别列精确率/召回率/F1，没有标注样本的类别显示"—"而不是 0。支持通过 `--external NAME:PATH` 加载 SciCite / ACL-ARC 等公开数据集做外部对照。
- 页面不写原理性长文；要改口径或写报告时看 `docs/methodology.md`，要改样式看 `src/citation_agent/report/render/dashboard.py`。

### 4.4 缓存与"精确位置"的口径

看板上只剩一句"只存下载物、不参与结论"，具体规则写在这里：

- **默认联网优先，但要说清"哪一层"**：`http.cache_mode` 与 `--cache-mode` 默认都是 `network`。这里有两层缓存，口径不同：HTTP 层每次真发请求、成功即回写；采集层的快照（`outputs/<run>/cache/`、`data/snapshots/`）在 `network` 下会**优先复用**，只有快照记的是 429/超时这类失败时才补发。所以 `network` 不等于"全部重新抓"。
- **三层账本**：`run_meta.json` 里分开记 `http_live_requests` / `http_stale_fallbacks`、`snapshot_live_fetches` / `snapshot_reused` / `snapshot_misses`，并给出 `snapshot_freshness`（`fresh` 全抓 / `mixed` 新旧混用 / `reused` 全复用）。例如 `live_1218_network_verify` 这轮是 `http_live_requests=729`、`snapshot_live_fetches=0`、`snapshot_reused=87`、`snapshot_freshness=reused`——结论重算了，接口响应是旧快照。报告引用数字时必须带这一条。
- **五种口径可选**：`network`（默认，复用旧快照、失败兜底）/ `fresh`（不复用任何已有快照，全部重抓，"要证明这次真抓了"时用）/ `prefer-cache`（未过期命中就不联网，省配额）/ `cache-only`（不新发检索请求，复用此前真实下载并落盘的论文数据，来源与时间见 `cache_usage.json`）/ `off`（不读不写缓存，纯联网，用来验证取数没有被缓存替掉）。启动台"数据抓取方式"与命令行 `--cache-mode` 走同一条路。
- **两段可分开设**：`cache_mode_profile`（个人信息获取：作者档案、ORCID/DBLP 发表记录、机构页、头衔名册）与 `cache_mode_fulltext`（相关论文全文：检索、施引枚举、PDF/TEI、引用上下文）各有自己的口径，留空即跟随 `cache_mode`。命令行是 `--cache-mode-profile` / `--cache-mode-fulltext`，设置页对应"相关论文全文下载"和"个人信息获取"两组单选。典型用法：`--cache-mode cache-only --cache-mode-profile network` = 全文一点不联网、只放行作者身份查询。
- **cache-only 不再逐篇试探**：全文这一路设成 `cache-only` 时，先查本地全文库（`data/fulltext`），盘不到就直接收口成 `no_fulltext`（`reason_codes=cache_only_no_local`），不再对每篇候选的四五个来源地址依次查缓存/等退避——旧行为在几百篇规模上纯粹是把"确实没有"重算一遍。同理，采集层快照缺失与 HTTP 层过期兜底都只对前 20 条打日志，明细与计数（`http_stale_fallbacks`、`snapshot_misses`、`fallbacks[]`）一条不少。
- **可清缓存与长期存档分两处**：接口响应（`.cache/citation_agent/http/`）、模型判定（`.cache/citation_agent/misc/` 下的 `llm_*`）、本次运行快照（`outputs/<run>/cache/`）属于可清缓存，按 TTL 与体积治理；论文原文 PDF 与 GROBID TEI（`data/fulltext/`）与解析结果（`data/fulltext/parsed/`）是长期存档，不设 TTL、不随运行回收，只有显式 `library --prune-*` 才会删。只存程序自己抓回来、自己算出来的东西，不含任何人工整理的语料或答案。
- **解析结果也缓存**：同一份原文复跑不再重抽文本，键是内容指纹 + 解析器版本；TEI 是否还配得上当前 PDF 也按内容指纹核对，不再用 mtime 猜。省掉的是重复计算，定位与判定每轮照跑。
- **文件化治理**：全部是普通 JSON 文件，按命名空间分目录，写入先落 `.tmp` 再 `os.replace`，进程被杀不会留半截。`citation-agent cache` 可看体积与命名空间分布，`--list [N]` 逐条看年龄与是否过期，`--export 路径` 打包成 zip，`--prune-mb` 按上限裁剪（最旧优先），`--clear` 清空。目录本身可用 `CITATION_AGENT_CACHE` 换位置。
- **全文库治理**：`citation-agent library` 看全文存量（篇数、体积、TEI 覆盖率、按学者与年代分布），`--list` 列篇目（可加 `--scholar` / `--year-from` / `--year-to` / `--query` 筛选），`--export` 导出 CSV，`--prune-days` / `--prune-mb` 按"最近使用时间"清理并支持 `--dry-run` 预演，`--backfill-run` 用某轮 `handoff.csv` 给早期文件补标题与年份。
- **全文库是长期存档，不是可清缓存**：`data/fulltext` 没有 TTL、不会被程序自动回收；只有显式 `--prune-*` 才会删，删之前可 `--dry-run` 预演。一篇论文在盘上只有一份，按内容指纹 `src-<hash>` 命名，同一篇被两位学者引到、被十轮运行读到都复用这同一份。
- **按学者与年份可浏览、可筛选**：`library --index` 会生成 `data/fulltext/by-scholar/<学者>/<年份>/<题名>--<hash8>.pdf` 这层浏览视图（硬链接，与正文本体是同一份数据，不占额外空间），并写出 `catalog.csv` / `catalog.json` 全库清单（学者、年份、题名、DOI、来源 ID、体积、TEI/解析状态、首次下载与最近使用）。`library --assign-scholar 姓名` 把早期没记归属的条目补到某人名下（只补空值），`library --list --scholar X --year-from 2020 --year-to 2024` 就是一次统一筛选。
- **分层看的是"谁、哪年"，不是"哪轮运行"**：`run_id` 只留在 `meta/` 侧车与 `attempts.jsonl` 里做溯源，不参与目录组织；`attempts.jsonl` 是逐来源的取全文轨迹（跨运行追加），删库不会动它。
- **不进缓存**：代表作排序、引用语境、引用性质都不落缓存，每轮重新计算；`replay` 只是把这一轮的接口响应原样喂回去，判定仍重新调用模型。
- **精确位置怎么判**：只有"本句的引用标记能落到目标论文自己的参考文献条目"（方括号按编号核对，作者-年份按姓 + 年份 + 标题核对）且句子有页码时，才标 `is_approx=false`；否则一律 `is_approx=true`（近似位置）。参考文献区里的句子不算引用语境。
- **为什么不放宽**：早期版本只要句子带引用标记就算"精确"，曾出现 40/40 全精确的假象，属于过度宽松，已回退。宁可标近似，也不把"可能是"写成"就是"。

### 4.5 锚定召回的一次修复（有数可查）

`v4` 那一轮 139 篇全文里只有 35 篇定位到语境，回头查是两条召回漏洞，已修并加了两条回归测试（`tests/fulltext/test_anchor.py`）：

- **枚举句被当成表格行**：Related Work 里"RATSQL [1], LGESQL [23], …"这类句子标记多、数字多，被旧的表格过滤器整句丢弃。现在按"是否含成句小写单词、字母占比"区分，只淘汰真正的表格行。
- **正文只写编号**：很多论文正文不重复论文名，只给 `[23]`；纯文本兜底解析没有 GROBID 的 callout 链接，关键词路径就整段丢失。新增 `ref_entry` 兜底：编号能落到标题相似度 ≥0.85 且年份兼容的参考文献条目，就算这句在引用目标论文，有页码即精确。

用 `v4` 同一批 139 篇已下载全文、不重新联网重跑定位，前后对比：可定位来源 **41 → 52**，语境点 **56 → 75**，其中精确位置 **25 → 43**。该修复后来进入联网运行：`v6` 一轮 141 篇全文里 55 篇定位到语境（锚定率 39.0%，修复前 25.2%），正文证据 42 → 79 条。`v4`、`v6` 与当时的离线对照产物已随运行目录清理，这里保留的是结论；当前可复核的数据在 `outputs/live_1218_full` 与 `outputs/live_1218_titles4`。

### 4.6 运行录像

演示要看到"这一轮是怎么跑出来的"，录像做进了程序本身，不靠外部录屏：

| 口径 | 做法 | 适用 |
|---|---|---|
| `off`（默认） | 不录像，不产文件，不多占 CPU | 日常复跑 |
| `render` | 每帧读本轮的 `progress.json` 与 `run.log`，重绘 1280×720 画面：阶段、进度条、计数、日志尾行都取自这一轮真实文件 | 后台、锁屏、远程会话 |
| `window` | 用 `PrintWindow` 向目标窗口直接要位图，录的是浏览器里那一页真实界面；窗口被别的窗口盖住照样能录，全程不置顶、不抢焦点 | 要"真实页面"又不想被打断 |
| `screen` | 抓主屏，缩到 1280 宽后裁切；抓不到桌面时自动退回 `render`，并在 `recording.json` 里写明原因 | 现场演示 |

- **开关在网页上**：`运行设置 → 运行录像`，四个单选项落到 `data/ui_settings.json` 的 `record_video`，下一轮运行生效；单次覆盖用命令行 `--record-video window`，两者是同一个参数。`window` 模式默认按标题片段 `--record-window "Citation Agent"` 找窗口，页面标题就是这一串。
- **画面要么完整，要么不交**：进程启动时先按 per-monitor v2 声明 DPI 感知。不声明的话 `GetWindowRect` 会按系统缩放折回逻辑像素（150% 下 2582×1550 的窗口只报 1721×1033），而 `PrintWindow` 按真实尺寸往小位图上画，结果只拍到窗口左上角、右侧栏与底部日志整条丢失。抓到的帧等比缩进 1280×720 并居中补底色，不裁任何一边；`recording.json` 的 `window_geometry` 记下位图尺寸、窗口尺寸、DPI 与感知级别，尺寸对不上能当场看出来。
- **先确认录的是"在动"的那一页**：浏览器一个窗口只画活动标签，标题命中的很可能正是静态看板。开录前对每个候选窗口隔 2.5 秒取两帧、比"变了多少像素"（灰化后差超 8 个灰阶的像素占比），挑在刷新的那个；全都不动就自己开一个只显示运行页的 app 窗口（`--start-minimized` 起，还原时 `SW_SHOWNOACTIVATE` 并压到 z 序底部，不抢焦点），跑完自动关掉并清掉临时 profile。判断依据写进 `recording.json` 的 `window_candidates`、`window_spawned`、`window_url`。
- **不把静止画面当录像交出去**：连续 60 帧一模一样会在 `notes` 里记一笔，90 帧还没动就换一个正在刷新的窗口重录；画面尺寸与窗口尺寸不一致同样能在 `window_geometry` 里查到。
- **录像不等于占桌面**：`window` 模式只读目标窗口的位图，窗口可以待在后台；万一它被最小化，抓帧前会用 `SW_SHOWNOACTIVATE` 静默还原并按到 z 序底部，焦点仍在你正在用的窗口上。真抓不到（窗口关了）就记 `missed_frames`，不拿黑图充数。
- **产物落在本轮目录**：`run_recording.mp4` 与同名口径的 `recording.json`（帧数、秒数、所用字体、`missed_frames`、降级原因），`run_meta.json` 里也带一份 `recording`；任务跑完后启动台与 `/api/job` 会给出"运行录像（mp4）"入口。
- **片尾切到结果页**：主流程跑完不再取运行画面，改为另开一个同源 app 窗口指向 `/runs/<本轮>/dashboard.html`，录 `--record-result-seconds`（默认 8 秒，0 关）后立刻收窗口——片尾那一屏是服务真实吐出来的结果页，不是补画的示意图。开窗前先 GET 一次该地址，探不通就跳过并在 `notes` 里写明，免得把"无法访问此网站"录进片尾。只对 `window` 模式生效（其余模式没有可切换的真实窗口）。
- **画面底部叠运行日志**：`window`/`screen` 模式每帧把 `run.log` 的实时尾部压一条终端样式的带子（`--no-record-log-overlay` 可关，默认开，读盘按 1 秒节流），画面里直接能读到这一轮正在写什么；文本原样取自文件，不再补写任何一行。`render` 模式本来就有日志区，不受此开关影响。
- **另存一份定长副本**：`--record-target-seconds 300`（网页设置里同一项）会在原片收尾后按等距抽帧重写一份 `run_recording_300s.mp4`，原片保留、逐帧可对。帧数不足目标时长就不做并在 `notes` 里说明；编码器不可用、成片是逐帧 PNG 时同样跳过。副本的帧数、秒数、抽样步长写进 `recording.json` 的 `timelapse`，启动台多给一个"定长副本（mp4）"入口。**片尾不参与抽帧**：结果页与定帧停留整段原速保留，目标时长按"过程 + 片尾"折算，过程压缩到剩余额度——否则一压缩，结论页就被抽成半秒。
- **片尾定帧停留**：`--record-hold-seconds 5`（网页设置里同一项，默认 5 秒，0 关）把最后一帧（有结果页就是结果页那一帧）按帧率原样复制若干份，播放时画面定住几秒。只闪一帧等于没录到，人眼还没认出结论页片子就结束了。定帧帧数写进 `recording.json` 的 `tail_hold`。
- **开销**：默认 2 fps（`--record-fps` 可调 0.5–10，网页上按 1 fps 提交）。实测一次 62 秒的缓存轮多花约 20 秒 CPU；一次 35 分钟的联网轮按 2 fps 约多 10 分钟量级，嫌慢就 `--record-fps 1`。定长副本只读一遍成片再写一遍，秒级完成；片尾多录那几秒与一次 Edge 冷启动同量级。
- **不会假装录到了**：mp4 编码器不可用时退成 `recording_frames/frame_*.png` 并写进 `notes`；超过 `--record-max-seconds`（默认 14400，正常是运行结束就停，这个值只是兜底）停止取帧并标注"已按上限截断"；录像线程的任何异常都只记一行日志，不打断运行本身。
- **录像与"要不要联网"是两件事**：`cache_mode` 只管搜索类 API 走不走网（`cache-only` 下 OpenAlex/S2/Crossref 一律吃本地快照），`llm_mode` 只管判定环节的模型调用——`live` 表示每条判定都真发一次请求、只跳过缓存读，所以"全缓存"那一轮依然会打出真实的模型调用与真实耗时。

## 5. 输入配置

完整字段见 [docs/data_contracts.md](docs/data_contracts.md)。最小示例：

```yaml
scholar:
  name: 陈露
  name_variants: [Lu Chen]
  homepage: https://cs.sjtu.edu.cn/en/jiaoshiml/chenlu.html
  affiliation: Shanghai Jiao Tong University
  orcid: "0000-0001-8687-4806"
  year_from: 2015
  year_to: 2026
  # whitelist_titles 可选：有公开来源的已核验题名，用于身份核对；缺了不影响运行
  # 代表作由程序运行时按打分与扰动稳定性选出，不由用户指定
  budget:
    max_searches: null      # 默认都不设上限：能检索到多少就取多少
    max_downloads: null
    max_llm_calls: null
    max_wall_seconds: null  # 想给一轮加闸就写成数字（秒）
```

关键约束：

- **不要用 authorId 当入口**。S2 的 author 记录会串号；本实现以标题集合 + 白名单为主键，姓名只作弱信号。
- 更换学者时应重新核对主页、题名、合作者、ORCID、DBLP 档案和锚点 DOI。
- 预算默认**不设上限**：`max_searches / max_downloads / max_llm_calls / max_wall_seconds` 写 `null`（或不写）
  表示"能检索到多少就取多少"，施引候选会全部展开、全文逐篇尝试下载。写数字即恢复闸门，
  用尽后停止并在覆盖统计里注明中断位置（`budget_interrupted` + `decisions.jsonl` 的 `phase=stop`）。
  除了这些额度，`fulltext.per_source_seconds`（默认 90）限制**单篇**来源的累计下载时间：五跳里有一跳是慢站时，
  后面的跳直接记 `budget:source` 跳过，避免一篇论文吃掉十分钟、让其它代表作一条证据都没有。
- 不设上限时仍然会停的两处都是**数据触发**而非配额：连续 `judgment.max_consecutive_no_new` 篇没有新增证据单元
  就收口（收口前还会先看剩余候选里有没有 S2 标具影响力/方法·结果型的，有就延展）；`no_fulltext` 比例越过
  `judgment.no_fulltext_ratio_stop` 也收口。这两条都会在决策日志里留痕，不是"悄悄少读"。
- **预算按代表作轮转分配**：读完一篇代表作的一条来源后，先照顾下一篇代表作，再回到第一篇的第二条候选。
  否则被引最多的那篇会把预算吃光，报告里另外两篇只能写"无证据"。
- **每篇代表作可单独设读全文上限**：`retrieval.max_per_target`（命令行 `--read-per-target N`，设置页"读取额度"同名项），
  默认 0 表示不限。额度按**真的取到正文的篇数**计，不按候选标题计——候选里拿不到正文的（付费墙、
  只有摘要片段、下到的 PDF 与标题不符）不占额度，所以设 20 就是"读到 20 篇正文为止"，
  而不是"看 20 个标题、实际只读到 3 篇"。满额后才跳过该篇代表作后面的候选、把额度让给其他代表作；
  联网下载与本地全文库命中同样记一篇，缓存口径不影响额度记账。触发时 `decisions.jsonl` 记一条
  `phase=retrieve` 的满额决策，`coverage.json` / `cache_usage.json` 带 `per_target_read_cap`、
  `per_target_reads`、`per_target_cap_skipped`、`per_target_capped_targets` 四项，`run_meta.json`
  带 `read_max_per_target`，事后能回查这一轮每篇代表作到底读到几篇正文。
- 引用者身份按姓名缓存（含"查不到"的空结果）：同名作者不会在 S2/OpenAlex 反复重查；
  剩余墙钟不足 90 秒时自动停用在线作者档案查询，改用文献作者名单 + 本地头衔名单，并在决策记录里写明。
- **GitHub 只按仓库名与简介做精确短语检索**，不搜 README：`AgentGraph` 这类通用词搜 README 会命中近千个无关仓库。
  命中数超过 50 时 `ecosystem.json` 会带 `scope_note`，报告按"上界"表述，不当成"被 N 个项目复用"。

### 5.1 换一位学者（默认仍是陈露）

不带任何参数时跑的就是 `configs/chenlu.yaml` 里的陈露。要检索别人，有两条路，都不用改默认配置：

```bash
# 路子一：命令行临时覆盖，换人不换文件（语料仍然每次联网抓）
citation-agent run --config configs/chenlu.yaml --corpus online \
  --scholar 张伟 --affiliation 清华大学 --orcid 0000-0002-1825-0097 \
  --homepage https://www.tsinghua.edu.cn/zhangwei \
  --variant "Wei Zhang" \
  --out outputs/zhangwei

# 路子二：生成独立配置，之后只改 yaml
citation-agent new-scholar --scholar 张伟 --affiliation 清华大学 \
  --homepage https://www.tsinghua.edu.cn/zhangwei --orcid 0000-0002-1825-0097
# 生成 configs/张伟.yaml（已存在则要求 --force）
```

换人时程序会自动作废旧学者的 `name_variants`、`whitelist_titles`、`orcid` 与报告标题。合作者集合不写在配置里，而是运行时从本次抓到的发表记录派生（>= 3 篇共同署名），因此换人无需清理任何人工名单。

语料线只有一种，且不读任何本地论文语料：

- `--corpus online`（唯一入口）：先按 ORCID 反查 OpenAlex 作者档案，再用已收集论文的作者列表反查 S2 作者档案（作者 ID 靠标题重叠 >= 2 验证），候选池由接口实时返回；代表作由程序按打分与扰动稳定性选出。`--homepage` 必填；`--whitelist-file` 只作补充调查清单，缺了不影响运行。配置里的 `anchor_doi` / `dblp_pid` 默认为空，填了也只当消歧线索并写进决策日志。

## 6. 真实运行

只执行 A 采集与范围时，使用下面两条命令。第二条会检查交接字段，并用相同原始响应分别按完整和减半预算重放。详见 [A 模块说明](docs/a_ingestion.md)。

```bash
citation-agent collect --config configs/chenlu.yaml --out outputs/chenlu-2015-2026
```

语料入口只有 `online` 一种：

| 入口 | 数据 | 是否联网 | 用途 |
|---|---|---|---|
| `online` | S2 / OpenAlex / ORCID / Crossref 实时采集 + 实时下载 | 是 | 正式运行（唯一） |

`--offline` 只在配合 `--replay` 时可用，用于重放**同一次运行**留下的元数据快照；它不会读任何预置论文语料。

仓库里不存放任何预先整理的论文语料、署名清单或代表作清单：代表作由程序从运行期抓到的发表记录里筛，
引用者与引用语境全部来自当次抓取，`--replay` 也只是复用**同一次运行**产生的缓存目录。

```bash
cp .env.example .env
# 密钥统一放 .env，逐项说明见 docs/api_setup.md；体检用 env-check
python -m citation_agent.cli env-check

citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/chenlu
```

`env-check` 会列出每个密钥是否就绪（只显示掩码）、各公开数据源的 HTTP 状态、LLM 是否真的能调通；
`.env` 由 `src/citation_agent/utils/env.py` 统一加载，shell 里显式 export 的同名变量优先。

在线线第一跳是 ORCID / Crossref（dblp 对本机返 202 反爬页，已降级为可选源），
某个源被限流时按 `discovery` 的补充逻辑换源继续，不会把用户推回离线语料。

已有采集快照时，在 run/collect 命令末尾追加 `--replay outputs/chenlu-2015-2026` 即可复用 A 的结果，B、C 仍按配置执行。

没有 LLM 密钥时 `run` 会在 preflight 阶段失败；演示时可用 `--allow-heuristic` 跑关键词基线，证据的 `judge_method`（`llm` / `heuristic`）会写入 JSON/CSV，关键词判出的“正向”单列 `heuristic_positive`，不计入正向支持单元。

**注意**：`.env` 里有 `LLM_API_KEY` 时，`run` 会**自动**走 LLM 判定，不需要额外开关；想复现规则基线要先把 `LLM_API_KEY` 置空（`run` 没有 `--heuristic`，那是 `evaluate` 的参数）。没有 demo 语料分支：每一轮都要联网抓，因此 LLM 判定始终生效（缓存命中的判定不重复计费）。

真实运行前会做输入体检：`scholar.homepage` 仍是 `example.org` 占位会直接报错并提示补齐；ORCID 缺失只记“输入配置告警”，不阻塞流程。`whitelist_titles` 为可选补充（有公开来源的已核验题名），缺了不影响运行。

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

`configs/chenlu.yaml` 里 `fulltext.grobid_url` 当前填的是本机服务 `"http://127.0.0.1:8070"`（`grobid_timeout: 120`、`grobid_retries: 1`）：本机起过 GROBID 后，下载的 PDF 会转成 TEI 并落盘为 `.xml`，定位走 `ref` 锚点；服务没起时取全文会记 `grobid_unavailable` 并退回 PyMuPDF 纯文本兜底（`is_approx` 为 True）。要纯文本运行就把该行置空。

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
| **语料来源** | 只有 `--corpus online`：论文、引文、全文一律运行时下载；仓库内没有任何论文语料或代表作清单 |
| 五跳全文回退框架 | 已实现 URL 候选与原因码；第 4 跳（ACL Anthology / OpenReview / PMLR / arXiv）已按元数据定向推导，用标题检索会议库仍留 TODO |
| GROBID TEI 解析与 ref→biblio 锚定 | 已实现并用合成 TEI 验证 |
| 真实 PDF → TEI | **已接线**：配置 `fulltext.grobid_url` 后，下载的 PDF 交给 GROBID 转 TEI 并落盘为 `.xml`，由 `parser.load_document` 的后缀分流自动走 TEI 解析；服务不可用时退回 PyMuPDF 纯文本并在 `data/fulltext/attempts.jsonl` 记 `grobid_unavailable` |
| 页码 / 坐标 | **已回填**：GROBID 8.x 实测不输出 `<pb>`（0 个），因此用 `paginate.py` 拿原始 PDF 逐页反查句子文本补页码（归一化抹平断行/连字符/大小写）；TEI 自带的 `<pb>` 优先。命中则 `is_approx=False`。坐标（`generateTeiCoordinates`）已请求但尚未消费 |
| LLM 判定 + 短引校验 | 已实现；短引失败自动降级 `unclear` |
| 身份核验 | 已实现：第一+末位作者都查；S2 ORCID 优先，ORCID 需通过 display_name 逐位匹配 + paperCount≥1 校验才给 high；机构别名表匹配（含上海交通大学/SJTU，不做子串包含）；作者重叠 ≥3 为高置信；只查可用 `max_identity_calls`，不抢引文预算 |
| 高影响力引用者口径 | 只有 `individual_positive`（个人明确评价）与 `team_work`（团队工作）进高影响力；`coauthor_only`（仅共同署名）单列且不计入；未核验只列来源编号 |
| 评测 | `citation-agent evaluate` 输出每类 P/R、混淆矩阵、bootstrap 95% CI；支持多标注集并排（真实 PDF 语境集为主集，模板自造集仅作管线自检）；支持 SciCite / ACL-ARC 等公开数据集外部对照（`--external NAME:PATH`，输出独立分区报告） |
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
| `disambiguation.json` | 消歧三态表（确认/排除/待定） |
| `validation.json` | 报告一致性校验结果 |
| `run_meta.json` | 预算用量、独立支持单元数、运行模式 |
| `run_recording.mp4` / `recording.json` | 开了运行录像才有：这一轮的过程视频与本轮录像元数据（帧数、秒数、是否降级） |
| `run_recording_<N>s.mp4` | 设了 `record_target_seconds` 才有：压到 N 秒的等距抽帧副本，原片保留 |
| `ablation_report.json`（`evaluate --ablations`） | 去章节脚手架 / 只给引用句 / 关键词基线对照的 macro-F1 |

报告是**由证据表渲染**的，不是自由生成；模板槽位见 `src/citation_agent/report/render/template.md`。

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
| 消歧 | 白名单内正确率 | ≥95% | 单测覆盖三态；真实侧按“同名 + 机构”双重核验，机构对不上就记待核，不计入高影响力 |
| 代表作 | 扰动后名单稳定率 | ≥2/3 篇稳定 | 已实现（在线模式）：分库重排 + 逐项扰动 |
| 采集 | 去重后召回 | ≥90% | S2 和 OpenAlex 合并后，逐篇对照 OpenCitations 的同期 DOI 子集 |
| 全文 | 命中率 | ≥70% | 依赖真实 OA 链接 |
| 锚定 | 引用句定位准确率 | ≥80% | 合成 TEI 通过；真实 PDF 走关键词降级，**未人工抽检 30 条**，不能声称达标 |
| 判定 | macro-F1 | 60–75 正常 | 真实 PDF 语境集（46 条）：接交大 `deepseek-chat` **0.5752**（34 条时，12-17 扩充前），CI [0.416, 0.875]，短引忠实度 1.0；关键词基线 0.1603（46 条）。模板自造集 0.7454 仅作管线自检，不代表真实质量 |
| 判定 | 计入类精确率 | ≥80% | LLM 模式：data_reuse P=1.000、background P=0.833、comparison P=0.800（34 条时）；12-17 扩充后 method_adopt/negative 有样本，待 LLM 模式重评 |

评测数据说明：

- `examples/eval/gold_pdf_contexts.jsonl`（46 条，**真实 PDF 语境**，主集）：从已下载被引文献正文定位得到，类别分布 background 19 / data_reuse 13 / comparison 4 / method_adopt 2 / negative 6 / result_positive 1 / method_extend 1。这是报告第六节的主集。
- `examples/eval/gold_labels.jsonl`（100 条，模板自造 seed 集）：只验证评测管线，`context == sentence`，短引忠实度对该集不适用；报告里与主集并排但**不作为系统质量结论**。
- 最近一次完整在线运行：`outputs/live_1218_full`（接交大 `deepseek-chat`，4 篇代表作 / 395 次取全文尝试 / 347 篇成功 / 244 篇定位 / 327 条证据、238 个支持单元、正向支持 5 个，`validation_ok=true`），看板与报告同目录；同日 `outputs/live_1218_titles4` 在既有论文数据上补抓了头衔名册，取数与判定都留了痕。

```bash
# 主集评测 + 消融
citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl --out outputs/eval_pdf_gold --heuristic --ablations
# 外部数据集对照（输出独立分区报告，不与主集混比）：
# --external 可重复，格式 NAME:PATH，NAME 须匹配已注册映射（scicite / aclarc）
citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl --external scicite:data/scicite/dev.jsonl --out outputs/eval_pdf_gold --heuristic
```

已跑出的消融（真实主集，关键词模式）：baseline 0.1603（46 条）。扩充后新增的 12 条覆盖 negative、method_adopt 等此前缺失类别，heuristic 基线 macro-F1 从 0.1143 升至 0.1603。

> 2026-12-13 修了四条 gold 的句界（G010/G026 补上评价对象与结果句、G019 改锚到 p.14 真正点名 WebSRC 的实验设置、G030 裁掉跨双栏残句），category 一条未改。修完关键词基线的 data_reuse 命中从 6 条降到 5 条（G019 的新句子不含 heuristic 依赖的 "dataset/webpage" 词），macro-F1 因此从 0.1333 落到 0.1143。这是按真实引用句计分的结果，不再回到旧值。

> 2026-12-17 复核了 34 条 gold 的标签正确性（6 条修正：G010 result→background、G022/G029/G033 data→method/comparison、G030/G031 comparison→method_adopt），并从已下载 PDF 中新增 12 条真实引用语境（G035–G046），覆盖此前缺失的 negative（6 条）、method_adopt（2 条）、method_extend（1 条）类别。主集从 34 条扩到 46 条，heuristic 基线 macro-F1 从 0.1143 升至 0.1603。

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
- 提交前必须跑：`pytest`、`ruff check src tests`、以及一次小预算在线运行（`--out outputs/_smoke`，确认联网抓取与产物齐全）。
- **禁止提交**：`.env`、API key、`data/`、`outputs/`、下载的 PDF、`.cache/`。`.gitignore` 已覆盖。
- 数据契约变更必须同时更新 `docs/data_contracts.md` 和相关单测。
- 报告中的每个数字都必须能由脚本复现；不允许手改 `coverage.json` 或 `evidence.json`。
- 人工修正证据时，在 `note` 写明“人工修正 + 理由”，并在报告中单列。
- 交作业打包用 `tools\pack_submission.ps1`：只拷源码/测试/配置/文档/报告产物，排除 `.env`、缓存与 PDF，并在打包前扫一遍疑似密钥形态的字符串；`-Check` 只检查不产包。

## 12. 后续路线

1. B：接入 GROBID，产出 TEI；用 `<pb>` 回填页码与坐标。
2. B：补 ACL Anthology / OpenReview / PMLR 的定向检索；区间引用展开接入真实解析。
3. C：接 NLI 复核与三跑投票；身份核验接入官方名单页并保存页面片段。
4. A：由 C 独立核对消歧抽样表，保留复核理由。
5. 全员：自标 100–200 条测试集，报 macro-F1、每类 P/R 与混淆矩阵。
6. 可选：证据表单页 HTML、代表作-引用者二分图。

## 13. 许可

MIT，见 [LICENSE](LICENSE)。
