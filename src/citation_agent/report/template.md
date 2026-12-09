# {{TITLE}}

- 目标学者：{{SCHOLAR}}
- 生成时间：{{DATE}}
- 说明：本报告逐篇总结代表作；每条证据按“短引 / 位置 / 身份核验 / 来源链接 / 所读版本”五要素给出，编号可在附录证据总表回查。HTML 版（`report.html`）带打印样式，可直接在浏览器导出 PDF。

## 一、摘要

{{SUMMARY}}

## 二、代表作筛选

{{REPRESENTATIVES}}

筛选规则：被引、作者位次、venue 等级与方向匹配加权；对每个权重做 ±20% 扰动，只有排序稳定的论文才进入核查。

## 三、适用条件

{{APPLICABILITY}}

## 四、逐篇代表作分析

{{REPRESENTATIVE_SECTIONS}}

> 位置字段为页码 / 段落序号 / 章节标题与字符区间。若页码为 0 或标记“近似”，表示该条位置无精确 pb 坐标。

## 五、客观分析：误判与局限

{{MISJUDGMENT}}

### 覆盖层面的局限

{{LIMITATIONS}}

## 六、评测结果

{{EVALUATION}}

## 七、证据总表（附录）

{{EVIDENCE_TABLE}}

## 八、覆盖统计

{{COVERAGE}}

> 摘要、覆盖表与正文中的数字统一由“来源×代表作”支持单元导出；同一论文的 published / preprint 已按 DOI 或 arXiv id 归一，不重复计数。关键词降级判出的正向单列，不计入正向支持单元。

## 九、由证据触发的决策

{{DECISIONS}}

## 十、复现与校验

```bash
citation-agent run --config configs/demo.yaml --offline --out outputs/demo
citation-agent evaluate --gold examples/eval/gold_labels.jsonl --out outputs/eval
citation-agent validate --evidence outputs/demo/evidence.json --report outputs/demo/report.md
```

- 离线复现请使用 `configs/demo.yaml --offline`；`configs/chenlu.yaml` 是真实运行配置，不要与 `--offline` 混用。
- 报告中的每个编号都会与 `evidence.json` 做正文/附录双向核对；短引必须能在所读版本的原文中定位。
- `report.md` 是中间产物，交付请使用 `report.html`（浏览器打印为 PDF）。
