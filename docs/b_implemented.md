# B 线已实现功能说明

作者：文艺凯（B 线） · 分支 `feat/b-fulltext` · 提交 `775efe5`、`80dc6cd`

本文档说明 B 线**做了什么、怎么用、怎么验证**。接口影响见 `docs/b_impact.md`，
未完成项见 `docs/b_todo.md`。

覆盖面：`docs/division_of_work.md` 中 B 线的 5 项职责已全部落地，
3 项验收物中 2 项可自动生成、1 项（锚定抽检的人工判定）需人填写。

---

## 1. 新增模块

### 1.1 `fulltext/venue.py` — 第 4 跳：会议仓库定向检索

原实现在 `resolver.py` 里是 `("venue_repository", "")` 空占位，这一跳永远跳过。
现在从元数据**离线推导**可下载地址，不发任何请求、不消耗检索预算。

| 推导来源 | 规则 | 产出 |
|---|---|---|
| DOI `10.18653/v1/<id>` | ACL Anthology 编号即 DOI 后缀 | `https://aclanthology.org/<id>.pdf` |
| `arxiv_url` / DOI `10.48550/arXiv.<id>` | 剥 `.pdf` 后缀与 `vN` 版本号 | `https://arxiv.org/pdf/<id>.pdf` |
| 已有链接含 `openreview.net` | `/forum?id=X` 归一 | `https://openreview.net/pdf?id=X` |
| 已有链接含 `proceedings.mlr.press` | PMLR 无 DOI，只能沿用 | 原地址 |

对外只有一个函数：

```python
venue_candidates(source: CitationSource) -> list[tuple[str, str]]   # [(strategy, url)]
```

按可信度排序、按 URL 去重（ACL → arXiv → OpenReview → PMLR）。
辅助函数 `acl_anthology_identifier()` / `arxiv_identifier()` 可单独复用。

测试：`tests/test_venue.py`（12 条）。

### 1.2 `fulltext/grobid.py` — GROBID 客户端

把 PDF 交给 GROBID 换成 TEI，从而拿到 `<ref type="bibr" target="#b3">` 这类
正文 callout 与参考文献条目的直接对齐关系。

```python
client = GrobidClient(url="http://localhost:8070", timeout=120, retries=1)
client.enabled              # url 是否非空
client.endpoint             # 允许传服务根地址或完整端点
client.pdf_to_tei(pdf_path) # -> str | None
```

- 请求参数：`consolidateHeader=0`、`consolidateCitations=0`、`generateTeiCoordinates=ref,biblio`
- **失败即降级**：服务未起、超时、非 200、非法 XML、正文无段落 → 一律返回 `None`，
  记 warning，不抛异常
- `looks_like_tei()` 要求合法 XML + 根为 TEI + 有 `<body>` + 至少一个 `<p>`
  （防止"解析成功但正文为空"的 TEI 顶掉 PyMuPDF 兜底）
- `tei_has_biblio_anchors()` 判断 TEI 是否真的有可用锚点

测试：`tests/test_grobid.py`（13 条，全部 mock，不依赖真服务）。

### 1.3 `fulltext/tei_resolver.py` — 五跳 + 会议仓库 + TEI 升级

`TeiResolver(FulltextResolver)`，构造签名与父类完全一致，因此
`orchestrator.py` 只需换一行装配。

```python
resolver.ordered_candidates(source)   # 五跳顺序，会议仓库插在 author_homepage 之前
resolver.resolve(source, fixture_path=None) -> FulltextResult
```

三件事：

1. **保持五跳语义**：顺序、原因码、预算口径与父类一致；
   会议仓库插在第 4 位（`docs/architecture.md` 记录的原始顺序）
2. **TEI 落盘为 `.xml`**：这是关键接线技巧——`parser.load_document()` 本来就按
   后缀分流，`.xml` 自动走 `parse_grobid_tei`，所以 **`parser.py` 的 TEI 分支
   无需为接线做任何改动**
3. **降级留痕**：写 `<download_dir>/attempts.jsonl`，逐来源记录
   `status / file / reason_codes / attempts`。原因：`grobid_unavailable`、
   `no_biblio_anchors` 都属于**成功路径上的降级**，不会进 `decisions.jsonl`
   （那里只记失败收口），不留痕的话统计和报告会看不见

测试：`tests/test_tei_resolver.py`（18 条）。

### 1.4 `fulltext/paginate.py` — 页码回填

**起因（真实数据才发现）**：GROBID 8.1 对一份 9 页 PDF 输出 **0 个 `<pb>`**，
带不带 `generateTeiCoordinates` 都一样。于是所有句子 `page=0`、`is_approx` 恒 `True`。

做法：用原始 PDF 逐页反查句子文本。

```python
stats = backfill_pages(document, pdf_path, overwrite=False) -> PageBackfill
stats.filled / stats.missed / stats.skipped / stats.fill_rate / stats.pages_in_pdf
```

- 归一化：`[^0-9a-z\u4e00-\u9fff]` 全部剔除后小写，抹平断行、连字符、标点、大小写差异
- needle 阶梯 `120 → 80 → 60 → 40` 字符，先长后短，长的更不容易误配
- 只回填 `page<=0` 的句子，**不覆盖 TEI 里 `<pb>` 已经给出的页码**
- PDF 缺失 / 损坏 / 无 PyMuPDF → 记 `error` 并返回，不抛异常

测试：`tests/test_paginate.py`（16 条，用 PyMuPDF 现场生成可控 PDF）。

---

## 2. 改动既有文件 `fulltext/parser.py`

| 改动 | 作用 |
|---|---|
| `BIBLIO_REF_TYPES = {"biblio", "bibr"}` | **修缺陷**：GROBID 0.6+ 把正文引用标签从 `@type="biblio"` 改成 `@type="bibr"`，只认旧标签会让锚定在真实数据上整体失效 |
| `PDF_MAGIC` / `is_pdf_payload()` | 按魔数判定是否 PDF。PyMuPDF 对 HTML 落地页也会"成功打开"并抽出垃圾文本，必须前置挡住 |
| `ParsedDocument.parse_error` + `.unparseable` | **明确标注**"拿到了文件但解析不出来"，与"读过正文但没引用"区分开 |
| `load_document(..., *, backfill_pages=True)` | 有同名 PDF 时自动回填页码；**永不抛异常**，异常路径统一转成带 `parse_error` 的空文档 |
| `_record_parse_failure()` | 解析失败写 `<download_dir>/parse_failures.jsonl` |

---

## 3. 修复的两个真实数据缺陷

这两个都是**合成测试样本测不出来、真实 PDF 一跑就暴露**的问题。

### 3.1 GROBID `bibr` / `biblio` 标签变更

- 现象：真实论文解析出 47 条参考文献、目标论文在 `b3`，但**定位到 0 处引用**
- 原因：`parser` 只认 `@type="biblio"`，而 GROBID 0.6+ 输出 `@type="bibr"`；
  仓库的合成 TEI 样本用的正是旧标签，所以单测一直是绿的
- 修复后同一份 PDF：`带锚点句 22 / 57`，定位到 **3 处** LGESQL 引用语境，
  章节标题分别为 `Results on Robustness Settings`、`Graph Encoder`、
  `Schema Item Classification`
- 防回归：`test_anchor.py` 加了 `@pytest.mark.parametrize("ref_type", ["bibr", "biblio"])`

### 3.2 arXiv 落地页被当成全文（会让整轮 run 崩）

- 现象：A 线填的 `arxiv_url` 是 `https://arxiv.org/abs/<id>`（**落地页**）
- 原逻辑：下载拿到 HTML → 非空 → 判成功 → 存成 `.bin` →
  `load_document` 把 HTML 交给 `fitz.open()` → 抛 `FileDataError` →
  `orchestrator.py:302` 没有 try → **整个 run 崩溃**
- 修复：`normalise_pdf_url()` 把 `/abs/` 归一成 `/pdf/<id>.pdf`（并剥版本号），
  且下载后校验 `%PDF` 魔数，非 PDF 判 **`not_pdf`** 原因码并继续下一跳
- 附带收益：把原 arxiv_url 与第 4 跳推导出的 PDF 地址去重，只下载一次

---

## 4. `scripts/fulltext_stats.py` — B 线三项验收物

```bash
python scripts/fulltext_stats.py --run outputs/chenlu --out outputs/b-fulltext
# 可选：--trace data/fulltext/attempts.jsonl  --sample 30  --seed 20241210
```

一次生成 4 个文件：

| 产物 | 内容 |
|---|---|
| `fulltext_hit_rate.json` | 命中率、锚定率、TEI 结构化率、原因码分布、坐标/页码覆盖、不可解析统计 |
| `anchor_spotcheck.csv` | 确定性抽 30 条（同 seed 同结果），位置字段已从 `evidence.json` 的 `location` 子对象摊平，**人工判定列为空** |
| `locate_failures.json` | 五跳失败来源、有全文但未产出证据的候选、决策日志中的取全文条目 |
| `fulltext_report.md` | 以上内容的中文可读汇总，含口径提醒，可直接贴进报告 |

设计要点：

- 全文命中率的分母是 `fulltext_attempted`，**离线 fixture 不计入各项比例**
  （避免自检数据污染真实统计）
- `fulltext_but_not_located` 明确标注为**待人工确认的候选集**，不等号于锚定失败
- 不可解析单独成节，按失败类型分组

测试：`tests/test_fulltext_stats.py`（10 条）。

---

## 5. 配置

`configs/chenlu.yaml` 新增（纯新增，未改既有键）：

```yaml
fulltext:
  grobid_url: "http://localhost:8070"   # 置空 = 退回 PyMuPDF 纯文本兜底
  grobid_timeout: 120
  grobid_retries: 1
  download_dir: data/fulltext
```

GROBID 启动方式（含国内镜像源与 cgroup v2 必需的 JVM 参数）见 README 6.1 节。

---

## 6. 测试清单

| 文件 | 条数 | 覆盖 |
|---|---|---|
| `tests/test_venue.py` | 12 | ACL/arXiv/OpenReview/PMLR 推导、去重、排序、空元数据 |
| `tests/test_grobid.py` | 13 | TEI 合法性判定、端点归一、超时/500/非法 XML/重试降级 |
| `tests/test_tei_resolver.py` | 18 | 五跳顺序、会议仓库位置、TEI 落盘、`.xml` 后缀接线、降级、预算、留痕 |
| `tests/test_paginate.py` | 16 | 页码反查、断行/连字符归一化、不覆盖 `<pb>`、损坏 PDF 降级、`is_approx` 翻转 |
| `tests/test_parser_robustness.py` | 11 | 损坏 PDF/非法 TEI/空 TEI/HTML/空文件一律不抛异常并标注 |
| `tests/test_fulltext_stats.py` | 10 | 命中率口径、不可解析统计、抽检确定性、失败案例集、端到端产物 |
| `tests/test_anchor.py` | +3 | `bibr`/`biblio` 双标签定位 |
| **合计** | **+83** | 全库 55 → **138 passed** |

---

## 7. 一句话验收

```bash
pytest                                                     # 138 passed
ruff check src/citation_agent/fulltext/ scripts/ \        # 全过
  tests/test_venue.py tests/test_grobid.py tests/test_tei_resolver.py tests/test_paginate.py tests/test_parser_robustness.py tests/test_fulltext_stats.py tests/test_anchor.py
citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/live_show   # validation_ok: true
python scripts/fulltext_stats.py --run outputs/live_show --out outputs/b-fulltext
```

> 注意：`ruff check src tests`（仓库全量）当前有 38 个既有错误，与 B 线无关，
> 详见 `docs/b_todo.md` 一.2。上面用的是 B 线文件范围。


---

## 8. 报告与看板口径修正（2026-12-17）

启用 GROBID 后（`configs/chenlu.yaml` 的 `fulltext.grobid_url`）产出里的几处表述与
实际行为不符，一并改正；位置信息的真实口径重新写清。

### 8.1 位置口径

- `report/render/markdown.py`：`位置近似证据：N 条（关键词定位，未核对参考文献条目与年份）`
  —— 这些条目的定位方式其实是 `biblio_ref`（已对齐参考文献条目并核对标题与年份），
  只是页码回填未命中（p0）。改为「未定位到具体页码，位置以段落序号与字符区间给出」。
- `report/render/markdown.py` / `report/render/template.md`：删掉「未接 GROBID 时没有
  pb 坐标」这类只在未启用 GROBID 时成立的前提描述，改为「位置以页码 + 段落序号 +
  章节标题与字符区间给出」。
- `report/render/dashboard.py`：脚注「按页 + 字符区间近似 N 条（未接 GROBID 段落解析）」
  同步改写。

### 8.2 看板「取证通路」补正向计数

`_locate_paths()` 原本只统计四条降级通路（作者—年份 / 简称别名 / 作者—年份+书目 /
标题关键词），启用 GROBID 后四条全为 0，整块是空的。补一行 `ref→biblio 终判`
的正向计数（= `in_text_evidence` − 四条降级通路之和），使看板能直接读出
「多少条证据是经 ref→biblio 终判定下来的」。

### 8.3 与 main 对齐说明

- TEI 路径下「下载到的是不是这篇」的整批误判（某轮 `pdf_mismatch` 124/127）已由
  main 的 `bf5cf5e` 修复：`ParsedDocument` 增 `title` 字段（取自
  `teiHeader/titleStmt`），错件校验同时比对 `document.text` 与 `document.title`。
  本 PR 不再重复修改 `fulltext/parser.py`。
- `report/validate.py` 的证据编号连续性校验在 main 上已改为按数值排序（三位编号
  `E001`），并带回归测试，本 PR 不再重复修改。
