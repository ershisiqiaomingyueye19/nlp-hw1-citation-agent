# B 线改动对既有代码的影响（协作前必读）

作者：文艺凯（B 线） · 对应分支 `feat/b-fulltext` · 提交 `775efe5`、`80dc6cd`
基线：`main@d222f45`

本文档说明 B 线这两个提交**碰到了谁的代码、改变了什么行为、需要谁配合**。
结论先行：

> **跨线数据契约没有任何变更**（`schemas.py` 一行未动）。所有人共用的文件只动了
> `orchestrator.py` 的 2 行，其余改动全部落在 B 线自有文件与新增文件内。
> **但有一处行为变化会影响 C 的报告数字**，见第 3 节第 1 条。

---

## 1. 改动总览

| 文件 | 归属 | 改动量 | 性质 |
|---|---|---|---|
| `src/citation_agent/agent/orchestrator.py` | **共享编排层** | 4 行（2 增 2 删） | 接线 |
| `src/citation_agent/fulltext/parser.py` | B | +96 | 修缺陷 + 加功能 |
| `tests/test_anchor.py` | B | +55 | 纯追加 |
| `README.md` | 共享文档 | +47 | 文档 |
| `docs/division_of_work.md` | 共享文档 | +19 | 文档 |
| `configs/chenlu.yaml` | 共享配置 | +9（纯新增段落） | 配置 |
| `src/citation_agent/fulltext/{grobid,venue,tei_resolver,paginate}.py` | B | 新增 585 行 | 新模块 |
| `scripts/fulltext_stats.py` | B | 新增 411 行 | 新脚本 |
| `tests/test_{grobid,venue,tei_resolver,paginate,parser_robustness,fulltext_stats}.py` | B | 新增 1145 行 | 新测试 |

**未改动**：`schemas.py`、`utils/`、`ingestion/`、`judgment/`、`report/`、`agent/stages/`、
`fulltext/{resolver,anchor,context}.py`。

---

## 2. 共享文件 `orchestrator.py`：只有 2 行

```diff
-from ..fulltext.resolver import FulltextResolver
+from ..fulltext.tei_resolver import TeiResolver
-        self.resolver = FulltextResolver(
+        self.resolver = TeiResolver(
```

**为什么必须动这里**：这是全文获取的唯一装配点。`TeiResolver` 继承
`FulltextResolver`、构造签名完全一致，属于替换实现而不是改接口。

**与其他人冲突的风险**：如果 A 或 C 也在改 `orchestrator.py` 第 78 行附近
（`self.resolver = ...`），会产生文本冲突。解决办法：**保留 `TeiResolver`**，
其余按对方版本合并即可，无需进一步协调。

**行为差异**（同一份输入下）：

| 项 | 改前 | 改后 |
|---|---|---|
| 第 4 跳"会议库" | 空字符串占位，永远跳过 | ACL Anthology / arXiv PDF / OpenReview / PMLR 定向推导 |
| 下载成功的文件 | 一律 `.pdf`/`.bin` | 真 PDF 存 `.pdf`，再转成 `.xml`（TEI） |
| 非 PDF 载荷 | 当成功下载并落盘 | 判 `not_pdf` 失败，继续下一跳 |
| 下载目录 | 只有 PDF | 多出 `attempts.jsonl`、`parse_failures.jsonl` |

---

## 3. 会被间接影响的代码（重点）

### 3.1 C 线：报告里的「位置近似」数字会变 ⚠️

**这是唯一需要 C 主动配合的改动。**

`load_document()` 现在会在 TEI 旁边存在同名 PDF 时**自动回填页码**
（GROBID 8.x 实测不输出 `<pb>`，页码原本恒为 0）。页码拿到后：

- `CitationPoint.is_approx` 从 `True` 变成 `False`
- `coverage.json` 的 `approx_location` 计数**下降**
- 报告「三、适用条件」/「五、客观分析」里凡是提到"位置为近似值""page=0"的
  固定文案或数字，需要按新结果同步

**给 C 的建议**：报告里不要写死"当前为近似值（page=0）"这类表述，
改为引用 `coverage.json` 的实际计数。演示数据（`configs/demo.yaml --offline`）
不受影响——fixture 没有同名 PDF，不会触发回填，输出与改动前逐项一致。

### 3.2 C 线：可能出现"0 句子的文档"

`load_document()` 现在**永不抛异常**。原本会崩的路径（损坏 PDF、非法 TEI、
HTML 落地页、空 TEI）现在返回一个 `parse_error` 非空、`sentences=[]` 的空文档。

- 对 C 的含义：不会再收到异常，但可能拿到空 `ContextBundle` 序列
- 下游表现：`stage_locate` 找不到引用点 → 计入 `cited_but_no_context`
- **注意语义**：这类来源真正的原因是"解析不出来"，不是"读过正文但没引用"。
  准确口径请以 `data/fulltext/parse_failures.jsonl` 与
  `scripts/fulltext_stats.py` 生成的「不可解析」小节为准

### 3.3 所有调用 `load_document` 的地方

签名变化（**向后兼容**，关键字参数带默认值）：

```python
def load_document(path, source_id, *, backfill_pages: bool = True) -> ParsedDocument
```

不传第三个参数 = 新行为（自动回填页码）。不想回填就显式传 `backfill_pages=False`。
目前唯一的调用方是 `orchestrator.py:302`，未改动。

### 3.4 `ParsedDocument` dataclass 新增字段

```python
parse_error: str = ""      # 非空 = 拿到了文件但解析不出来
@property
def unparseable(self) -> bool
```

**向后兼容**：字段带默认值，所有现有构造方式（含测试里的位置参数）不受影响。
`ParsedDocument` 是 B 线内部类型，不在 `schemas.py`，**不属于跨线数据契约**。

### 3.5 真实运行时多了两个落盘文件

写在 `fulltext.download_dir`（默认 `data/fulltext/`，已被 `.gitignore` 覆盖）：

- `attempts.jsonl`：逐来源的取全文轨迹（每行一个来源）
- `parse_failures.jsonl`：解析失败记录

若有人写脚本遍历 `data/`，需要知道这两个文件的存在。

---

## 4. 配置变化

`configs/chenlu.yaml` **纯新增**一个段落，未改任何既有键：

```yaml
fulltext:
  grobid_url: "http://localhost:8070"   # 置空 = 退回 PyMuPDF 纯文本兜底
  grobid_timeout: 120
  grobid_retries: 1
  download_dir: data/fulltext
```

`demo.yaml` 未改动（离线路径不碰网络与 GROBID）。

**⚠️ 已开启 GROBID 的副作用**：`chenlu.yaml` 默认指向 `localhost:8070`。
如果谁跑真实运行但**没启动 GROBID 容器**：

- 端口无人监听 → 连接立即被拒，每篇 PDF 多花不到 1 秒，随后正常降级
- 容器在跑但模型卡死 → 每篇最多等 `grobid_timeout × (retries+1)` = 240 秒

不想承担这个开销就把 `grobid_url` 置空，代价是全部来源走纯文本、无 ref 锚点。

---

## 5. 兼容性验证证据

| 验证项 | 结果 |
|---|---|
| 离线 demo 输出 | 与改动前**逐项一致**（`fulltext_success=5`、`located=5`、`positive=0`、`approx_location=5`、`validation_ok=true`） |
| 测试 | 55 → **138 全部通过** |
| ruff 错误数 | `main` 38 → 分支 38，**未新增**（那 38 个是 ruff 版本漂移导致的既有问题，见 `docs/b_todo.md`） |
| 跨线数据契约 | `schemas.py` 未改动，`CitationPoint` / `ContextBundle` / `SupportUnit` 字段无变化 |

---

## 6. 给 A / C 的三句话

1. **C**：报告里"位置近似"相关文案与数字改读 `coverage.json`，别写死 page=0。
2. **C**：看到空文档/`cited_but_no_context` 变多时，先查 `parse_failures.jsonl` 区分"解析失败"与"真没引用"。
3. **A / C**：`orchestrator.py` 只有第 78 行装配点变了，合并时保留 `TeiResolver` 即可。
