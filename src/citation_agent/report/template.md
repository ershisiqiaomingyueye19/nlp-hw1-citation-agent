# {{TITLE}}

- 目标学者：{{SCHOLAR}}
- 生成时间：{{DATE}}
- 说明：本报告逐篇总结代表作；每条证据按“短引 / 位置 / 身份核验 / 来源链接 / 所读版本”五要素给出，编号可在附录证据总表回查。HTML 版（`report.html`）带打印样式，可直接在浏览器导出 PDF。

## 一、摘要

{{SUMMARY}}

## 二、代表作筛选

{{REPRESENTATIVES}}

筛选规则：代表作由程序在运行时从抓到的发表记录中筛选——按被引、作者位次、venue 等级与方向匹配加权，并对每个权重做 ±20% 扰动，只有排序稳定的论文才进入核查。配置中不预先指定篇目。

## 三、适用条件

{{APPLICABILITY}}

## 四、逐篇代表作分析

{{REPRESENTATIVE_SECTIONS}}

> 位置字段为页码 / 段落序号 / 章节标题与字符区间；没有结构化解析（未接 GROBID）时不给段落序号，只给页码与字符区间，并标记“近似”。

## 五、论文之外的影响力（开源生态与产业界）

{{ECOSYSTEM}}

## 六、客观分析：误判与局限

{{MISJUDGMENT}}

### 覆盖层面的局限

{{LIMITATIONS}}

## 七、评测结果

{{EVALUATION}}

### 消融与对照实验

{{ABLATION}}

## 八、证据总表（附录）

{{EVIDENCE_TABLE}}

### 参考文献条目（单列，不计入正文口径）

{{BIBLIO_EVIDENCE}}

## 九、覆盖统计

{{COVERAGE}}

> 摘要、覆盖表与正文中的数字统一由“来源×代表作”支持单元导出；同一论文的 published / preprint 已按 DOI 或 arXiv id 归一，不重复计数。关键词降级判出的正向单列，不计入正向支持单元。

## 十、由证据触发的决策

{{DECISIONS}}

## 十一、复现与校验

```bash
# 真实运行：运行时按输入范围抓取（发表记录 → 代表作 → 施引文献 → 全文）
citation-agent run --config configs/chenlu.yaml --corpus online --out outputs/manual
citation-agent evaluate --gold examples/eval/gold_pdf_contexts.jsonl --out outputs/eval_pdf_gold
citation-agent validate --evidence outputs/manual/evidence.json --report outputs/manual/report.md

# 合成数据自检：只验证管线，不代表真实结论
citation-agent run --config configs/demo.yaml --offline --out outputs/demo
```

- 数据一律运行时抓取：由 `scholar` 的姓名/主页/ORCID 与 `collection` 的年份范围驱动；HTTP 与 LLM 响应按请求键缓存在 `.cache/citation_agent/`（跨运行）；已下载且文首标题核对一致的 PDF 直接复用。本次有多少判定是新调用、多少来自缓存，写在 `run_meta.json` 的 `cache` 段（`llm_live_calls` / `llm_cache_hits` / `http_cache_hits` / `fulltext_cache_hits`）。
- `configs/chenlu.yaml` 是真实运行配置，不要与 `--offline` 混用；`--offline` 只用于合成数据自检。
- 报告中写出的每个编号都会与 `evidence.json` 做正文/附录双向核对；短引必须能在所读版本的原文中定位。
- 人工复核：每次运行把全部证据写入 `review_evidence.csv`（含“待核要点”列，标出近似定位/短引过短/身份未核验/关键词降级等需盯的地方）。回填“人工结论”“修正理由”后执行 `citation-agent review-report --run <运行目录>`，生成同目录 `人工复核记录.md`；本报告正文数字始终为程序原始输出，人工改判单独成表并注明理由。
- `report.md` 是中间产物，交付请使用 `report.html`（浏览器打印为 PDF）；交互看板是同目录的 `dashboard.html`（代表作总览、引用者关系图谱、语境高亮与一键溯源）。
