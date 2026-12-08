# {{TITLE}}

- 目标学者：{{SCHOLAR}}
- 生成时间：{{DATE}}
- 说明：本报告由证据表渲染而成，文中 `[E01]` 等编号可在附录证据表中回查。

## 一、摘要

{{SUMMARY}}

## 二、代表作筛选

{{REPRESENTATIVES}}

筛选规则：被引、作者位次、venue 等级与方向匹配加权；对每个权重做 ±20% 扰动，只有排序稳定的论文才进入核查。

## 三、逐条证据

{{EVIDENCE_TABLE}}

> 位置字段为页码 / 段落序号。若页码为 0 或章节标题为空，表示该条位置为近似值。

## 四、覆盖统计

{{COVERAGE}}

## 五、由证据触发的决策

{{DECISIONS}}

## 六、局限

{{LIMITATIONS}}

## 七、复现与校验

```bash
citation-agent run --config configs/chenlu.yaml --offline --out outputs/demo
citation-agent validate --evidence outputs/demo/evidence.json --report outputs/demo/report.md
```

报告中的每个编号都会与 `evidence.json` 做双向核对；短引必须能在所读版本的原文中定位。
