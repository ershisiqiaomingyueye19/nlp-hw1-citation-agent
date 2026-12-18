# 数据契约

所有对象定义在 `src/citation_agent/schemas.py`。跨模块传递时缺字段直接抛 `ContractError`，不允许静默补默认值。

## 1. 学者档案 `ScholarProfile`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `name` | str | 是 | 目标学者姓名 |
| `homepage` | str | 条件必填 | 主页、ORCID、机构至少提供一项 |
| `affiliation` | str | 条件必填 | 目标机构。只匹配目标作者本人的署名机构及配置中的别名 |
| `year_from` / `year_to` | int | 是 | 候选论文发表年份，含两端。施引年份由 `collection.citation_year_from` 和 `collection.citation_year_to` 指定，缺省沿用此区间 |
| `orcid` | str | 否 | 有则作为最强锚点 |
| `name_variants` | list[str] | 否 | 姓名转写变体 |
| `whitelist_titles` | list[str] | 否 | 有公开来源的已核验题名，用于身份核对。代表作另行打分 |
| `collaborators` | list[str] | 否 | 已知合作者，用于消歧 |
| `focus` | str | 否 | 关注方向，影响排序不影响判定 |
| `budget` | dict | 否 | 覆盖默认预算 |

## 2. 论文条目 `PaperRecord`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `paper_id` | str | 是 | 来源库 ID |
| `title` | str | 是 | 标题（稳定主键） |
| `year` | int | 是 | 发表年 |
| `venue` | str | 否 | 会议/期刊 |
| `doi` | str | 否 | DOI |
| `authors` | list[str] | 否 | 作者列表 |
| `institutions` | list[str] | 否 | 机构 |
| `citation_count` | int | 否 | 被引数 |
| `open_access_pdf` / `best_oa_location` / `homepage` / `arxiv_url` | str | 否 | 全文候选 URL |
| `author_position` | str | 否 | `first` / `last` / `middle` |
| `is_review` | bool | 否 | 是否综述 |
| `venue_tier` | float | 否 | 0~1 |
| `focus_match` | float | 否 | 0~1 |
| `is_whitelist` | bool | 否 | 是否命中核验清单、主页或 DBLP 题名。ORCID 按作品标识单独核验 |
| `dedup_key` | str | A 交接必填 | 跨版本统一键 |
| `source_ids` | dict[str, list[str]] | 否 | 各库的原始标识集合。OA 使用 W 开头的短 ID，ORCID 保存作品号 put-code |
| `citation_counts` | dict[str, int] | 否 | 按库分列被引量。缺失库省略，零次保留。仅启用的 OA、S2 参与排名，WOS 供补充核查 |
| `author_details` / `locations` | list[dict] | 否 | 各库署名及机构、候选版本链接及来源 |

## 3. 代表作 `RepresentativePaper`

| 字段 | 说明 |
|---|---|
| `paper` | `PaperRecord` |
| `score` | 基准权重下的总分 |
| `components` | 各分项得分 |
| `stability` | 按分数、自然断点或名次规则分库计算入选比例，取有计数的库中较低的比例。计数为零与缺失分开处理 |
| `selected` | 至少一库基准场景入选且稳定率达到阈值。两库均无计数的确认论文仅保留在白名单 |

## 4. 被引来源 `CitationSource`

| 字段 | 必填 | 说明 |
|---|---|---|
| `source_id` | 是 | 来源唯一 ID |
| `title` | 是 | 标题 |
| `year` | 是 | 年份 |
| `doi` | 否 | DOI |
| `dedup_key` | A 交接必填 | 优先 DOI，再用 arXiv，缺失时采用归一化题名、年份和可用的第一作者 |
| `read_version` | 否 | 交接时为空。下载成功后按实际 URL 及版本元数据记录 `published` / `preprint` / `accepted` / `submitted` / `unknown` |
| `alt_versions` | 否 | 备选版本 |
| `url` / `open_access_pdf` / `best_oa_location` / `arxiv_url` / `homepage` | 否 | 全文候选 |
| `s2_id` / `openalex_id` | 否 | 双源 ID |
| `authors` | 否 | 作者列表（身份核验用） |
| `venue` | 否 | 发表 venue |
| `source_ids` / `author_details` / `locations` | 否 | 同 PaperRecord，保留多库版本信息 |
| `observed_in` | 真实采集必填 | 实际报告该条引用关系的库，取 OA、S2 及可选 WOS |
| `prestige_score` / `prestige_basis` / `author_prestige` | 否 | 引用者预筛信息，默认值分别为 0、空列表、空字典。默认值不能证明没有知名作者 |

真实采集的 `citing_papers.json` 是按代表作分组的数组。每组含 `target`（PaperRecord）和 `sources`（CitationSource 数组）。同一篇施引论文可对应多篇代表作。跨组共用文件名安全的 `source_id`，逐对保留 `observed_in`。新增字段都提供默认值，旧运行目录仍可加载。可用 `scripts/check_collection.py` 核对落盘结果。

`recall.json` 每组的 `target` 对应代表作键。附加的 `versions` 逐版本记录 OpenCitations 查询链接和范围内的施引 DOI 数，失败则记录 `error`。同一代表作各版本的施引 DOI 取并集，旧字段 `url` 仍为主记录查询地址。无可用分母时 `recall` 为 null。

### 采集范围与重放

- `scope.json.sources` 保存本次生效的数据源开关。核验脚本沿用这些开关，关闭的计数库不参与稳定率分母。WoS 的订阅请求不在元数据快照内，显式重放跳过该库。
- `scope.json.enrichment_plan` 记录 DOI 补查计划。新版采集为 `orcid_work`。有旧版范围文件但缺此字段时沿用 `topic_gate`，使旧批次的请求可复现。该字段只影响补查范围，消歧、排序均重新计算。
- `source_snapshot.json` 记录请求、响应文件及 SHA-256。OpenAlex 请求标识忽略邮箱、密钥，保留筛选条件、分页和请求体。共享库命中也归档到本轮 `cache/`。仅缓存模式下明确记录的 `cache-only miss` 没有响应文件，重放时复现缺失状态。其他缺页均按错误处理。

## 5. 引用点与语境包

`CitationPoint`：

| 字段 | 说明 |
|---|---|
| `source_id` | 来源 ID |
| `sentence_id` | 句序号（1 起） |
| `page` / `paragraph` | 页码 / 段落序号 |
| `char_start` / `char_end` | 字符区间 |
| `section_title` | 章节标题；为空表示近似 |
| `is_approx` | 位置是否为近似 |
| `matched_ref_id` | 命中的 biblio 条目 ID |
| `sentence` | 引用句原文 |

`ContextBundle`：`point` + `windows`（±1 / ±3 / paragraph 三档）+ `used_level` + `text`。

## 6. 证据条目 `EvidenceItem`

| 字段 | 必填 | 说明 |
|---|---|---|
| `evidence_id` | 是 | `E01` 形式，报告引用它 |
| `source_id` | 是 | 来源 |
| `target_paper_id` | 是 | 被引用的代表作 |
| `read_version` | 是 | 所读版本 |
| `location` | 是 | 页/段/字符区间/章节/是否近似 |
| `quote` | 是 | 原文短引 |
| `labels` | 是 | object / function / stance |
| `category` | 是 | 导出类别，必须在白名单 |
| `identity` | 是 | 引用者身份结论 |
| `verification_source` | 是 | 身份来源链接；为空表示未核实 |
| `link` | 是 | 来源链接 |
| `status` | 是 | 判定状态 |
| `quote_verified` | 否 | 短引是否回查通过 |
| `note` | 否 | 判定理由 / 人工修正说明 |

## 7. 决策记录 `DecisionRecord`

`decision_id`、`trigger`、`observation`、`action`、`before`、`after`、`phase`、`timestamp`。

## 8. 交接检查

- A → B：白名单、代表作集、被引清单必须带 `dedup_key`；缺任一字段报错。
- B → C：证据条目必须带位置与 `quote_verified`；定位失败必须给原因桶。
- C → 报告：每个 `evidence_id` 唯一；正向类别必须通过 `validators.py`。
- 任何字段变更：同步更新本文件、`schemas.py`、相关单测。
