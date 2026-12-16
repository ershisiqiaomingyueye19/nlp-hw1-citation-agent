# 三条分支的价值核对与“去本地资料”改造

本文件回答两件事：GitHub 上 `main`、`feat/a-ingestion`、`feat/b-fulltext` 三个分支各自有什么值得保留的方法，现在落在代码哪里；以及哪些做法依赖本地预下载资料，已被删除或改成运行时下载。

核对方式：`git merge-base --is-ancestor origin/feat/a-ingestion origin/main` 与 `origin/feat/b-fulltext` 均返回 0，说明两条特性分支的提交都已经在 `main` 的历史里。`git diff --diff-filter=A origin/main <branch>` 对两条分支都没有输出，即分支上没有 `main` 缺失的新文件。因此实际工作是**逐项确认方法仍在、且已改成在线**，而不是再做一次合并。

## 一、分支方法与当前位置

| 来源 | 方法 | 现在的位置 | 在线化后的行为 |
|---|---|---|---|
| `feat/a-ingestion`（b27d97b） | 学者消歧三态表 | `ingestion/disambiguation.py:112` | 候选来自 ORCID / Crossref / dblp / 锚点引文的实时检索，确认/排除/待定三态落 `disambiguation.json` |
| 同上 | 双源引文采集 | `ingestion/citations.py`、`ingestion/incoming.py:40` | S2 与 OpenAlex 各翻页，按 DOI/arXiv 归一后合并；单源缺数据时记“单源或施引材料不足” |
| 同上 | 范围核验与可复现交接 | `ingestion/pipeline.py:18`、`scripts/check_collection.py` | 每轮把范围、候选、召回写成 `scope.json` / `recall.json` / `handoff.csv`，可复算 |
| `feat/b-fulltext`（75ea7a7） | 五跳全文回退 + 原因码 | `fulltext/resolver.py:40`、`:72` | 运行时候选 OA/落地页/arXiv/ACL 等 URL 逐跳尝试，失败原因写 `paywall`/`network`/`too_large`/`budget:*` |
| 同上 | 引用锚点定位（标题、DOI、作者-年份、方括号） | `fulltext/anchor.py:126` | 只从**当次下载**的正文里定位，定位不到就记“有全文但无目标语境”，不猜 |
| 同上 | 页码回填与分段 | `fulltext/paginate.py`、`fulltext/parser.py` | 用原始 PDF 逐页反查句子，命中则 `is_approx=False` |
| 同上 | GROBID TEI 解析与 ref→biblio 锚定 | `fulltext/grobid.py`、`fulltext/tei_resolver.py:99` | 配 `fulltext.grobid_url` 才启用；不可用时退回 PyMuPDF，并记 `grobid_unavailable` |
| d222f45（C 部分，两条分支共同祖先） | ORCID 校验 | `ingestion/clients.py`、`agent/orchestrator.py` 的 `_preflight` | ORCID 只作锚点之一，缺失则降级并写告警，不阻塞 |
| 同上 | 误判分析与限定语 | `report/renderer.py` 第六节、`judgment/review.py` | 复核否决逐条进 `decisions.jsonl`，报告明写“未抽检不能声称达标” |
| 同上 | 证据编号连续 | `agent/orchestrator.py` 判定收尾 | 并发判定后按原始顺序重排编号，`E01…` 不留空号 |
| 同上 | 头衔名单拆分 | `judgment/identity.py` 的 `load_title_registry` / `title_registry_from_payload` | 原“快照文件”改为配置给 URL、运行时下载后合并（见第二节） |
| 同上 | 机构匹配修正 | `judgment/identity.py:343` 的 `verify_identity` | 名单机构必须出现在引用文献首页才算同人，否则记 `unconfirmed` |
| 同上 | 高影响力分组 | `agent/stages/aggregate.py:185` 的 `identity_eminence` | 正式头衔与“h-index ≥ 40 且锚点 ≥ medium”分两栏统计，不混算 |

## 二、被淘汰的“本地预下载资料”做法

| 已删除 | 原来怎么用 | 现在 |
|---|---|---|
| `examples/manual/`（361MB，含 citlist、PDF、HTML 快照） | `--corpus manual` 读清单与本地 PDF 出结论 | 目录与读取器（`ingestion/manual_corpus.py`）均已删除；`--corpus` 只剩 `online` |
| `examples/demo/`（合成论文、被引清单、TEI） | `--corpus demo --offline` 跑管线自检 | 目录、`configs/demo.yaml`、`run_demo.bat` 全部删除；离线只允许 `--replay` 重放同一次运行的元数据快照 |
| `examples/identity/*.json`、`raw/`（Turing/ACL/AAAI/院士名单快照） | 程序直接读本地名单认头衔 | 文件删除；`identity.titles_registry` 默认空，可填 URL，程序运行时下载并缓存到 `.cache/`，再按“同名 + 机构”核验 |
| `scripts/` 下的离线语料工具（`download_pdfs.ps1`、`fetch_citations.ps1`、`screen_citers.py`、`build_ieee_fellows.py`、`build_nobel.py`、`merge_registry.py`、`repair_pdfs.py`、`backfill_authors.py` 等 14 个） | 先手工/脚本下载，再让智能体读本地结果 | 已删除；等价能力只在 `run --corpus online` 的运行时链路里 |
| `docs/sources/*.md`、`docs/manual_followups.md` | 记录本地语料的核查过程 | 已删除，避免文档暗示存在本地语料 |

`examples/identity/affiliation_overrides.csv` 只是**可选的人工纠偏样例**，默认不启用（`identity.affiliation_overrides` 为空）：它记录人工写下的同名判定（same_person / different_person 及理由），运行时只用于决定"是否采信头衔"，不提供任何论文内容。启用时会在决策日志与报告里单列"人工修正"，不参与打分与代表作排序；默认运行完全依赖运行时证据（题名、机构、Crossref 署名 ORCID）。

## 三、改造后的硬约束

- `CitationAgent.__init__` 只接受 `corpus="online"`，其它值直接抛错；`offline=True` 且没有 `replay` 也抛错。
- `--corpus` 的 argparse 取值只剩 `online`；`--offline` 的帮助文本明确“只能与 `--replay` 搭配”。
- 头衔名单缺失不再静默：会在 `decisions.jsonl` 写一条“未配置正式头衔名单”，报告与看板按“只动态声望”口径呈现。
- 名单下载失败（例如 IEEE 站点 202）只记一条决策，不影响整轮；不会退回任何本地快照。

## 四、验证

- `pytest`：196 passed（原 demo 冒烟用例随 demo 语料一起删除）。
- 在线冒烟：`outputs/live_nodemo`，用 `configs/chenlu.yaml` 的在线链路、10 次下载 / 420 秒墙钟，确认没有名单文件、没有合成语料也能跑完并产出 `report.md`、`dashboard.html`、`evidence.json`、`validation.json`。
- 名单运行时下载的单测覆盖在 `tests/test_identity.py`（`title_registry_from_payload` 与合并逻辑），下载失败路径由 `orchestrator` 的异常分支兜底。