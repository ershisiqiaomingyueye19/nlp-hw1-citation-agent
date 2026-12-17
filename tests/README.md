# tests 目录说明

这里只有测试，没有任何业务实现：40 个 `test_*.py` 加 1 个 `conftest.py`，共 312 个用例。目录按 `src/citation_agent/` 的分层一一对应，找测试时按被测模块所属的层进去即可。

`conftest.py` 只做一件事：用 autouse fixture 注入占位的 `LLM_API_KEY / LLM_BASE_URL / LLM_MODEL`，让"构造 CitationAgent 会走 preflight"的用例在干净环境（比如 CI）里也能跑。占位值优先于本机 `.env`，因为 `load_env()` 不覆盖已存在的环境变量。

## agent/ — 编排层（跑一轮的骨架）

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_collection.py` | `agent/orchestrator`、`ingestion/{budget,clients,disambiguation,incoming,representative,snapshots,versions}`、`config` | 端到端自动验收：合成 HTTP 响应驱动完整流程，含预算归零时的可审计停机、元数据与重放一致性。测试不走公网 |
| `test_fairness_and_keywords.py` | `agent/orchestrator`、`impact/ecosystem` | 代表作轮转配额是否真被遵守；生态检索关键词的拼装与去重 |
| `test_cache_usage.py` | `agent/orchestrator` | 运行级缓存留痕：`cache_usage.json` 的口径、计数与兜底逐条明细 |
| `test_llm_cache_only.py` | `agent/llm` | LLM 也属于网络请求：`cache-only` 下命中缓存才给结果，未命中报错由上层降级，绝不偷偷联网 |

## fulltext/ — 取全文与定位

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_anchor.py` | `fulltext/{anchor,parser,grobid}` | 把引用语境锚回原文位置：`bibr`/`biblio` 双标签、字符区间、命中/未命中判定 |
| `test_locate_recall.py` | `fulltext/{anchor,parser}` | 召回补丁：社区简称反推、纯"作者—年份"通路 |
| `test_paginate.py` | `fulltext/{paginate,anchor,parser}` | 页码回填：现场用 PyMuPDF 生成可控 PDF，验断行/连字符归一化、不覆盖 `<pb>`、损坏 PDF 降级 |
| `test_parser_robustness.py` | `fulltext/parser` | 不可解析输入（损坏 PDF、非法/空 TEI、HTML、空文件）必须明确标注，不能抛异常掀掉整轮 run |
| `test_tei_resolver.py` | `fulltext/tei_resolver`、`ingestion/budget` | 五跳取全文顺序、会议仓库位置、TEI 落盘、`.xml` 后缀接线、逐跳降级与留痕 |
| `test_grobid.py` | `fulltext/grobid` | TEI 合法性判定、端点归一、超时/500/非法 XML 的重试与降级（全 mock，不依赖真服务） |
| `test_venue.py` | `fulltext/venue` | ACL/arXiv/OpenReview/PMLR 的会议名推导、去重、排序、空元数据 |
| `test_text.py` | `utils/text`、`fulltext/anchor` | 文本归一（空白、全半角、标点）与句子切分 |
| `test_fulltext_cache.py` | `fulltext/resolver`、`ingestion/budget` | 已下载全文的复用与命中缓存后的预算不计费 |
| `test_source_deadline.py` | `fulltext/resolver`、`utils/http` | 单篇来源的时间闸：一个慢站不能把整轮预算吃光 |

## ingestion/ — 找文献、去重、选代表作

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_disambiguation.py` | `ingestion/disambiguation` | 同名作者待核队列的生成与判据 |
| `test_discovery_resolve.py` | `ingestion/discovery` | 作者档案定位：给了机构就必须机构对得上，不能把同名的别人当目标学者 |
| `test_representative.py` | `ingestion/representative` | 代表作筛选：特征填充、跨来源合并、三种口径（score/band/rank）与稳定率门槛 |
| `test_s2_metadata.py` | `agent/stages/aggregate`、`ingestion/{clients,versions}` | S2 引用级元数据（片段/意图/是否具影响力）的采集与消费 |
| `test_snapshot_keys.py` | `ingestion/{snapshots,budget}`、`utils/http` | 重放快照的键：脱敏规则变了，历史快照仍要能读到 |

## judgment/ — 判引用性质、核身份

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_identity.py` | `judgment/identity`、`agent/stages/judge` | 引用者身份核验：同名、机构、头衔、ORCID 的取舍；证据不足必须留成待核 |
| `test_affiliation_confirm.py` | `judgment/identity` | 头衔核验的机构比对：不能靠 "south"/"tech" 这类通用词把同名的人认成 Fellow |
| `test_affiliation_overrides.py` | `judgment/identity` | 人工同名判定表：`same_person` 采信头衔，`different_person` 一律不采信 |
| `test_titles_registry.py` | `judgment/{titles,identity}` | 头衔名册解析：ACL Wiki（只有姓名）与 Wikidata（带任职单位） |
| `test_policy.py` | `judgment/policy` | 引用类别标签体系与判定优先级 |
| `test_dedup.py` | `judgment/{dedup,classifier}` | 同一支持单元内多条证据的合并与冲突消解 |
| `test_quote_scope.py` | `agent/stages/judge` | 短引的句界：截出来的那句话必须真的包含触发词 |
| `test_review.py` | `judgment/{review,classifier}`、`ingestion/budget` | 复核否决路径：被复核推翻的条目不能进正向集合，且要记账 |
| `test_metrics.py` | `judgment/metrics` | 精确率/一致性等指标的口径 |
| `test_evaluation.py` | `judgment/evaluation` | 拿 `examples/eval/gold_labels.jsonl` 评分类器：混淆、漏判、误判归因 |

## report/ — 交付物

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_report.py` | `report/{publish,validate}`、`report/render/{markdown,html}` | 报告渲染与一致性校验：编号连续、短引可回查、覆盖标记对得上、代表作筛选规则动态渲染；并钉死产物文件名 |
| `test_manual_review.py` | `report/review` | 人工复核表：待核要点标注、回填结论的解析、改判台账 |

## web/ — 启动台与看板

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_launcher.py` | `web/{launcher,pages,forms,jobs}` | 先出面板再抓取，不预设学者、不自动开跑；表单校验、进程状态机 |
| `test_open_dashboard.py` | `web/runs` | 看板启动时的运行目录选择：默认跳过 demo/临时目录 |
| `test_dashboard_cache_api.py` | `web/{cache,app}` | 缓存统计口径与清理边界（PDF 一律不动） |

## infra/ — 与业务无关的硬约束

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_no_hardcoded_entities.py` | 全 `src/` + `configs/chenlu.yaml` | 反向检查：配置里的姓名/署名词形/ORCID/机构名不得出现在源码；源码不得含真实 DOI、ORCID、S2 作者 ID |
| `test_cache_layout.py` | `paths`、`utils/cache` | 缓存落盘策略与路径解析（相对/绝对、run 目录） |
| `test_cache_modes.py` | `utils/cache`、`utils/http` | 四种缓存口径的实际网络行为：默认必须每次真联网；失败才用过期缓存兜底并留痕；cache-only 一个请求都不发；off 不读不写。用本地 HTTP 服务数请求次数，不靠读代码 |
| `test_download_guard.py` | `utils/http` | 下载硬闸：体积上限与总耗时上限 |
| `test_redaction.py` | `utils/http` | 快照与日志脱敏：密钥之外，个人邮箱也不能随交付物外流 |
| `test_env_loader.py` | `utils/env` | `.env` 只补空缺、不覆盖已有环境变量（conftest 方案的前提） |
| `test_scholar_override.py` | `cli`、`config` | 换学者：命令行覆盖字段、配置生成、preflight 口径 |

## impact/ 与 tools/

| 文件 | 被测模块 | 验证什么 |
|---|---|---|
| `test_hosting_endpoint.py` | `impact/` | 托管平台（Hugging Face）端点回退与计数口径 |
| `test_fulltext_stats.py` | `tools/fulltext_stats` | 全文命中率统计的口径、不可解析统计、抽检确定性（`scripts/` 下只是薄壳） |

## 约定

- 新增测试按被测模块所属的层放，不要回到 `tests/` 根目录平铺。
- 需要项目根时用 `citation_agent.paths.PROJECT_ROOT`，不要写 `Path(__file__).resolve().parents[N]`——目录一挪 N 就错，而且错得很安静（会去读不存在的路径然后断言一个空结果）。
- 跑法：`pytest`（`pyproject.toml` 里已设 `testpaths = ["tests"]`、`pythonpath = ["src"]`），或按层跑 `pytest tests/fulltext`。
