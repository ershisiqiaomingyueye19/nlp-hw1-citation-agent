# 架构与决策规则

## 1. 端到端阶段机

```
[输入配置]
   │
   ▼
A1 resolve ──► A2 disambiguate（三态）──► A3 representative（打分+扰动）
   │                                              │
   │                                              ▼
   └──────────────► A4 collect citations（双源、分页、去重、预算）
                                                  │
                                                  ▼
B1 resolve fulltext（五跳）──失败──► no_fulltext 桶
   │成功
   ▼
B2 parse（GROBID TEI / PyMuPDF 兜底）
   │
   ▼
B3 anchor（ref→biblio 终判、区间展开、假阳性过滤）
   │无目标语境──► cited_but_no_context 桶
   ▼
B4 context（±1 → ±3 → 整段）
   │
   ▼
C1 classify（三维标签 + 短引校验）──unclear──► 扩窗重判
   │
   ▼
C2 identity（头衔必须有来源）
   │
   ▼
C3 dedup support units（来源 × 代表作）
   │
   ▼
C4 policy / decision log（条件 → 动作 → 结论变化）
   │
   ▼
C5 report（模板 + 槽位）──► C6 validate（编号/短引/白名单）
```

## 2. 关键设计选择

| 选择 | 原因 |
|---|---|
| 以标题集合为主键，不以 authorId 为主键 | 中文姓名转写不一致会把同一人拆成多个 ID；author 记录还会串号 |
| 消歧输出三态表 | 唯一能证明“没有瞎猜”的方式；待定项进附录 |
| 代表作用权重扰动而非硬阈值 | 名单稳定才可写“结论对权重不敏感” |
| 引用锚定用 GROBID 的 `ref target=#biblio` | callout 与参考文献条目天然对齐，不靠猜 |
| 窗口 ±1 → ±3 → 整段 | 由“判不出”触发，属于作业要求的证据驱动决策 |
| 输入拼章节标题 | 结构脚手架，降低“相关工作”被误判为正面评价 |
| 三维标签再导出类别 | 避免“用了数据集”被写成“采用了方法” |
| 报告由证据表渲染 | 防止自由生成导致报告与证据脱节 |
| 单智能体 + 显式策略机 | 评分不奖励智能体数量；多 agent 增加状态不一致 |

## 3. 判决规则

### 3.1 引用是否指向目标论文

```text
ref 必须能解析到 biblio 条目
且 条目标题相似度 >= 0.85
且 年份差 <= 1（容忍预印本）
否则该句子不算证据
```

### 3.2 三维标签 → 业务类别

```text
method_adopt    = object=method 且 function=use    且 stance != negative
method_extend   = object=method 且 function=extend 且 stance != negative
result_positive = stance=positive 且 object != none
data_reuse      = object=data 且 function=use
comparison      = function=compare
background      = function=background 或 object=none
negative        = stance=negative
unclear         = 证据不足或短引校验失败
```

### 3.3 停止条件

| 条件 | 动作 |
|---|---|
| 单篇连续 10 条无新增正向证据 | 该篇提前收尾 |
| 无全文比例 ≥ 阈值（默认 0.8） | 整体收口，报告中解释覆盖限制 |
| 检索/下载/LLM/墙钟预算耗尽 | 立即停止并记录中断位置 |
| unclear 三次扩窗仍无法判定 | 落 `unclear`，不强行归类 |

## 4. 失败路径

| 失败 | 处理 | 是否进入统计 |
|---|---|---|
| S2 429 / 网络错误 | 指数退避 + 重试 + 磁盘缓存；仍失败换 OpenAlex | 是，记录预算与覆盖 |
| 全文五跳全失败 | `no_fulltext`，原因码（paywall/403/no_match/network） | 只在覆盖中计数，不进判定 |
| PDF 不可结构化 | PyMuPDF 纯文本兜底；无 ref 锚点 | 若定位不到 → `cited_but_no_context` |
| 短引回查失败 | 重试一次；仍失败判 `unclear` | 是，标 `quote_verified=false` |
| LLM 不可用/输出非法 | 降级关键词基线，`note` 标明 | 是，报告中声明 |
| 消歧仍冲突 | 保留 `pending`，进三态表附录 | 不进代表作打分 |

## 5. 留痕

`decisions.jsonl` 每条至少包含：

```json
{
  "decision_id": "D01",
  "trigger": "判定为 unclear",
  "observation": "窗口 ±1 下证据不足",
  "action": "扩展上下文窗口到 3",
  "before": "unclear",
  "after": "重新判定",
  "phase": "judge",
  "timestamp": "..."
}
```

答辩时至少展示两次真实触发：一次成功（扩窗后判定成功），一次失败（扩窗后仍 unclear 或全文不可得）。
