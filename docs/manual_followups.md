# 需要你（或组内同学）手动做的事

自动能做的部分已推进到 `outputs/manual_run19`。下面每项都写了：为什么必须你来做、具体怎么做、你交付后我接手做什么。

## 1. IEEE Fellow 2015–2025（按你的决定：放弃，不再列为待办）

- **已解决的部分**：官方公告 PDF 是逐年发布的，我把 2026、2027 两届的 `.pdf` 解析并入注册表，共 **719 条**（2026 届 350 人、2027 届 369 人），注册表变成 3327 条 / 4910 个姓名键。
- **取不到的部分**：2015–2025 各年的公告 PDF。`ieee.org` 全站 AWS WAF 挑战（202，程序拿不到 body），`readdevops.com` 镜像同样被 Cloudflare 挑战，`web.archive.org` 与 `services27.ieee.org` 一个连不通、一个也是挑战页；`cn.ieee.org` 只发当年新晋名单，历史年份的正文仍指向 `ieee.org/dam` 旧路径，取不到字节。**按你的结论，这条路不追了**，缺的年份只会让"未命中"更保守，不影响已有结论。
- **如果以后想补**（可选，非待办）：用自己的 Chrome 打开下面链接手动另存到 `examples/identity/raw/`，我再用 `scripts/build_ieee_fellows.py` 适配版式。

  | 届次 | 链接 |
  | --- | --- |
  | 2025 | `https://www.ieee.org/content/dam/ieee-org/ieee/web/org/about/fellows/2025-fellows-class-announcement.pdf` |
  | 2024 | `https://www.ieee.org/content/dam/ieee-org/ieee/web/org/about/fellows/2024-fellow-class.pdf` |
  | 2023 | `https://www.ieee.org/content/dam/ieee-org/ieee/web/org/about/fellows/2023-newly-elevated-fellows.pdf` |
  | 2022 | `https://www.ieee.org/content/dam/ieee-org/ieee/web/org/about/fellows/2022-newly-elevated-fellows.pdf` |
  | 2021 及更早 | 同目录下按 `<年份>-newly-elevated-fellows.pdf` 或 `<年份>-fellow-class.pdf` 试；打不开就跳过 |

## 2. 34 条 gold 的人工复核

- **为什么**：这是评测的唯一真标注，我按 PDF 正文逐字产出（`examples/eval/gold_pdf_contexts.jsonl` + `review.md`），逐字回查 21 条 exact、13 条换行断字，无一条臆造。但"这句话算不算该引用语境"是判断题，需要人确认。
- **怎么做**：打开 `examples/eval/gold_pdf_contexts.review.md`，抬头新增的"怎么复核（约 40 分钟）"写了具体步骤：只看 `原文短引` 与 `category`，直接把改动写回 `gold_pdf_contexts.jsonl` 对应 `id`，再跑 `evaluate --gold examples/eval/gold_pdf_contexts.jsonl --heuristic`。重点看两类——9 条落在表格/参考文献附近的语境（是否该拆成干净子集）、2 条跨页语境；另外 `G030`、`G025` 是两条容易判反的边界样本。
- **我接手**：改标后重跑 `outputs/eval_pdf_gold/eval_report.json`，macro-F1 与三类子指标一起更新。

## 3. 陈露的 ORCID —— 已查清，不需要你再找了

结论：她的 ORCID 是 **0000-0001-8687-4806**，`configs/chenlu.yaml` 里一直写的就是这条，可以直接用。证据是出版社存缴到 Crossref 的作者 ORCID，两条论文都指向同一个号：

- `10.1109/tpami.2023.3298895`（text-to-SQL 异构图层面的 AST 框架，作者 Ruisheng Cao / Lu Chen / Jieyu Li / Hanchong Zhang / Hongshen Xu / Wangyou Zhang / Kai Yu）
- `10.1109/taslp.2019.2919872`（AgentGraph，作者 Lu Chen / Zhi Chen / Bowen Tan / Sishan Long / Milica Gasic / Kai Yu）

这两条的作者名与配置里那 22 位合作者（Kai Yu、Zhi Chen、Ruisheng Cao、Hongshen Xu…）对得上，Kai Yu 在两条里都是 0000-0002-7102-9826，与 ChemDFM 期刊版存缴的号一致。

在 ORCID 官网按姓名翻页找不到她，原因有两个：姓名全量检索是 329,705 条、6,595 页，第 1 页本来就不会有她；更重要的是**她的 ORCID 记录里没填任何工作单位**，所以按 `affiliation-org-name:"Shanghai Jiao Tong University"` 过滤也筛不出来（我调接口试了，只返回两位同名的博士生/空记录）。

你唯一还需要确认的一句话：ChemDFM 这篇引用文献里的 "Lu Chen" 就是她本人（不是那位做 HarsanyiNet、对抗扰动的 SJTU 博士生）。首页机构是 Suzhou Laboratory / Shanghai AI Lab / 上海交大，作者表里同时有 Kai Yu、Xin Chen，判断为同一人。

## 4. LLM 是否接入

- **为什么**：`chenlu.yaml` 没有 `llm:` 段，34 条判定全是 heuristic；摘要里"正向支持 0"就是这样来的（另有 17 个关键词降级正向被单列、不计入）。接 LLM 才能让三维判定真正跑起来。
- **怎么做**：给一个可用的 base_url + model + key（或明确说不接，维持 heuristic 口径）。
- **我接手**：加 `llm:` 段、跑 run15，与 heuristic 版做逐条差异对照，而不是直接替换。

## 5. 13 篇截断 PDF —— 已全部重下成功，不需要你动手

- 结果：13 篇全部修复（0 失败），`pdf_corrupt` 由 13 归零，语料从 59 篇变成 **72 篇可读**。
- 顺带暴露并修掉一个真 bug：manual 模式下"连续 25 篇无新增正向就停手"的规则把清单后半段整段丢掉了，run15 只跑了 44/72 篇、定位数反而下降。现在 manual 模式一跑到底。
- 由此新增的 12 篇引用文献缺作者表，已用 Crossref（题名相似度 ≥0.85 才采纳）补 3 篇、按 PDF 首页署名逐字补 9 篇，身份 unverified 保持 0。
- 最新运行：`outputs/manual_run19`（72 篇 / 定位 39 / 证据 48；装了 PyMuPDF 后句子切分变化，比 pypdf 版少 1 条，见 `docs/sources/verified_sources.md` §18）。

## 6. 语料取舍口径（数字先对清楚）

- **45 / 63 / 59 / 72 各是什么**（都能在文件里复核）：
  - **63** = `examples/manual/citlist/downloads.bak.csv` 的**行数**（60 条 CITED + 3 条 REP），是加 NOTABLE 之前的清单状态，**不是语料篇数**。原稿写"从 45 扩到 63"把行数当成了篇数，已更正。
  - **45** = run1–run7 的 `coverage.after_dedup`：当时 63 行清单里，可读 PDF 58 条减去 13 篇截断件（`pdf_corrupt`），实际进入定位判定的篇数。
  - **59** = run8–run14：45 + 14 篇 NOTABLE（名单反查补的"高影响力引用者"文献），13 篇仍是截断件。
  - **72** = 现在：`downloads.csv` 77 行 → 去掉 2 条 `fail`、3 条 REP（代表作本身不算引用文献）→ 58 条 CITED + 14 条 NOTABLE，截断件清零。`candidate_total=77 / after_dedup=72` 就是这个口径。
- **为什么还要你表态**：72 篇里 14 篇是"按名单反查补样"，抽样方式与原 58 篇不同，报告里要不要分列统计（原语料 / 补样 / 合计）会影响覆盖率分母与结论措辞。
- **怎么做**：说一句"就用 72 篇"或"只保留原 58、NOTABLE 单列"即可。
- **我接手**：按口径调整报告里的样本描述与覆盖率分母。

## 7. 同名冲突 —— 已由我逐条查证结案（不需要你再判）

- 结论写进 `examples/manual/citlist/affiliation_overrides.csv`（11 条：6 条同一人、5 条不同人），管线已优先采信人工判定，`configs/chenlu.yaml` 的 `identity.affiliation_overrides` 指过去就能生效。
- **改判的**：Min Zhang 原判"同名两人"是错的——张民同时是哈工大（深圳）特聘校长助理与苏州大学未来科学与工程学院院长（个人主页 `https://zhangmin-nlp-ai.github.io/`），SeSQL 那篇的 `minzhang@suda.edu.cn` 就是他本人，现在按 ACL Fellow 2024 计入个人评价。
- **确认不同人的**：Jun Zhu（清华 TSAIL vs 北京 AI-Finance）、Bin Li（天大 vs 微软 Mage）、Jing Liu（西电 vs 百度）、Young Lee（Okanagan 统计教师 vs 中科院外籍院士李永熙/Young Hee Lee）、Hang Li（清华 AIR+字节 vs 小米 MiLM）。
- **确认同一人的**：Dan Roth（换到 Oracle AI）、Ming Zhou（Langboat Technology = Langboat Ltd.）、Kam-Fai Wong（CUHK）、Haifeng Wang（Baidu）、Heng Ji（UIUC）。
- 顺手修掉注册表一个别名 bug：外籍院士"李永熙 Young Hee Lee"曾被自动切成 `Young Lee` 这个别名，导致任何同名统计教师都能命中。
- 复跑结果：`outputs/manual_run20` 与 run19 同为 72 篇 / 定位 39 / 证据 48，"同名待核"由 5 条降为 0；Min Zhang 作为 SeSQL 末位作者转为"个人明确评价（ACL Fellow 2024）"，与 Jimmy Lin、Mohit Bansal 并列为本轮三个"个人层面"高影响力。

## 8. 换学者（默认陈露，现在支持命令行换人）

程序侧已改完：`--scholar / --homepage / --affiliation / --orcid / --variant / --year-from / --year-to / --whitelist-file / --citlist / --fulltext-dir / --authors-csv` 都能覆盖配置，`new-scholar` 子命令能生成独立档案。换人时旧学者的白名单、署名词形、合作者、ORCID 与报告标题会自动作废，不会串到新学者身上（`tests/test_scholar_override.py`）。

- **你只需决定一件事**：换谁、走哪条语料线。走 `--corpus online` 需要能访问 dblp（当前 202）+ 有 S2 key；走 `--corpus manual` 则要自己准备三样：
  1. `downloads.csv`：列名照 `examples/manual/citlist/downloads.csv` 抄，`rep` 列写代表作短名，`idx`、`title`、`year`、`pdfUrl`、`status=ok`、`file` 指向本地 PDF 文件名；
  2. `fulltext/` 目录放 PDF，文件名与 `file` 列一致；
  3. 配置里 `manual.representatives` 按 `rep` 短名填题名、年份、会议、DOI、作者表（作者表决定 (Cao et al., 2021) 这类作者-年份引用能不能定位）。
- **可选**：`authors.csv`（`rep,idx,authors,authors_from` 侧表）——不填则施引作者名留空、身份记未核验，报告里会体现。
- **我接手**：清单和 PDF 到位后跑第一轮，看候选数、定位率、身份核验命中，再决定要不要补代表作或调年份区间。

## 结论性发现（不是待办，写报告时别拔高）

- 补样的 4 篇"知名学者引用"里，引用性质是 **data_reuse 与 negative**，没有一篇是"高影响力 + 正向采用"。这是真实结果，不是失败。
- `chemdfm-07`（MatVerse）有陈露本人署名，现在如实记为"仅共同署名，不计入高影响力"——她团队的论文不能当成第三方对她的评价。
- 高影响力个人层面只确认两位：Jimmy Lin（ACL Fellow 2024，websrc-71）、Mohit Bansal（AAAI 2025 / ACL 2025 / IEEE Fellow 2027，websrc-117），两者的机构都在引用文献首页核对过。IEEE 名单并入后，Bansal 的头衔多了 2027 这一条，结论不变。
- 新增一位只在团队层面计数的：Qingsong Wen（IEEE Fellow 2027，Squirrel Ai Learning），在 websrc-16 是第 7 作者，机构已核对，记 team_member。
