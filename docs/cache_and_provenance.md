# 缓存与数据溯源

程序只在一个地方读"论文正文"：运行时下载并写入 `data/fulltext/` 的 PDF/TEI。其余所有数据都是接口响应，且都可以缓存。缓存的目的不是"预置语料"，而是复跑时不必重复打接口、重复下载、重复解析。

## 五层缓存

| 层 | 位置 | 内容 | 复用条件 | 失效方式 |
|---|---|---|---|---|
| HTTP 响应 | `.cache/citation_agent/http/http-*.json` | OpenAlex / S2 / Crossref / ORCID / dblp / OpenCitations / GitHub / HF 的 JSON | 同 URL + 同参数，且未超过 `http.cache_ttl`（默认 24h） | TTL 到期自动失效；`citation-agent cache --clear` |
| LLM 响应 | `.cache/citation_agent/misc/llm_*.json` | 判定请求的 prompt 哈希 → 模型原文 | 同 prompt 同模型 | 同上 |
| 本次运行快照 | `outputs/<run>/cache/` | 原始响应 + 请求 URL + 尝试码 + `sha256` | `--replay` 重放时必须逐字节一致 | 每次运行独立，不与其他轮混用 |
| 全文 PDF / TEI | `data/fulltext/<source_id>.pdf`、`.xml`、`.tei.json` | 程序下载的 PDF 与 GROBID 转出的 TEI | PDF 存在、非空、文首能找到该来源标题；TEI 的出身记录里的内容指纹与当前 PDF 一致 | `pdf_mismatch` 检查不过则重走五跳；指纹不符则重转 TEI |
| 解析结果 | `data/fulltext/parsed/p-*.json` | 分句、参考文献锚点、页码、章节标题 | 同一份文件的内容指纹 + 同一版 `PARSER_VERSION` | 改解析语义即改版本号；`library` 清理时一并删 |

解析缓存的键是"大小 + 头尾各 64 KiB 的 sha1 + 解析器版本"，不认 mtime：备份工具改过 mtime 但内容没变的文件，缓存照样有效；反过来内容换了、名字没换，指纹就变了，缓存自动失效。它跳过的只有"抽文本"这一步，引用定位与性质判定每轮都照常执行。

## 为什么要缓存解析结果

同一批已下载文献，复跑时重新抽一遍文本是纯浪费：`data/fulltext` 里 300 多篇、1.8 GB，PyMuPDF 逐篇抽文本并回填页码约 42 秒，占掉整轮墙钟的一半。落一份 JSON 之后，这一跳降到 3 秒上下，判定链一行代码都没改。

另一处同类浪费在 TEI：原实现用 `xml.mtime >= pdf.mtime` 判断"这份 TEI 还算不算这份 PDF 的"，备份或索引导致的 mtime 变动会让 27 篇每轮各重跑一次 GROBID，约 55 秒。现在改为比较内容指纹，并把转换失败也记一条带重试期限的记录（`3` 天后自动重试），避免每轮都去撞同一个失败端点。

实测（同一学者、同一批缓存，`--cache-mode cache-only`）：整轮 86 秒 → 9.8 秒；`prefer-cache` 且允许少量联网复核时，241 秒 → 65～93 秒。两次运行的证据条数与支持单元不变（333 条 / 242 单元），因此省下的是重复计算，不是判定深度。


## 看板里的缓存操作

看板底部"本地缓存管理"只在通过本地服务打开时可用（`open_dashboard.bat`，或 `citation-dashboard --run outputs/<run>`），地址是 `http://127.0.0.1`。面板给四类东西的体积与文件数，并支持：

- 刷新统计（`GET /api/cache`，按文件名前缀区分 `http-` 与 `llm_`，PDF 单列）；
- 裁剪到 200 MB（`POST /api/cache/prune`，最旧优先删）；
- 清空接口缓存（`POST /api/cache/clear`，只删 `http-*`，不动模型判定缓存与 PDF）；
- 再分析：`replay` 用本次快照重放接口响应、`online` 正常联网但复用已下载 PDF（`POST /api/analyse`，后台起 `citation-agent run`，日志写在输出目录旁 `_<目录名>.log`）。

两条硬边界：清理动作只碰 `.cache/` 与 `outputs/<run>/cache/`，PDF 目录永不删除；再分析只复用"下载耗时长的资料"，候选发现、引用定位、性质判定依然由程序与模型在运行时重新执行，缓存不产出任何结论。`file://` 打开时面板显示提示，按钮不生效。

PDF 复用写死在 `fulltext/resolver.py` 里：命中缓存时返回 `FetchAttempt("cache", path, "success", "cache_hit")`，不消耗 `max_downloads`、不发网络请求。标题核对用 `utils/text.py::title_in_head`，因为 S2 的 `openAccessPdf` 偶尔指向另一篇论文（实测 25 个 PDF 里 12 个文首对不上），缓存里也可能残留错件。

## 全文库治理：`library`

`data/fulltext` 是长期资产，不是临时目录。每篇旁边有一份元数据，删一篇就是删它自己的几个文件，不影响别人：

```
data/fulltext/
  <source_id>.pdf / .xml / .tei.json    原文、TEI、TEI 的出身记录
  meta/<source_id>.json                  标题、年份、DOI、来源、首次下载、最近使用
  parsed/p-*.json                        解析结果缓存
  attempts.jsonl                         逐来源取全文轨迹
```

```bash
citation-agent library                       # 存量总览：篇数、体积、TEI 覆盖率、按学者与年代分布
citation-agent library --list 30             # 按最近使用时间列篇目，带标题与是否已解析
citation-agent library --export library.csv  # 导出清单，拿去表格里挑
citation-agent library --prune-days 90 --dry-run   # 预演：清掉 90 天没用的
citation-agent library --prune-mb 1200       # 收到 1200 MB 以内（最久没用优先）
citation-agent library --backfill-run outputs/live_1218_titles4  # 用某轮 handoff.csv 给旧文件补标题/年份
```

清理看的是"最近使用时间"，不是文件 mtime：复用的旧 PDF 的 mtime 不会变，只看 mtime 会把正在用的资料当冷门删掉。`--dry-run` 先看清单再决定，删除范围仅限该篇的 pdf/xml/tei/元数据/解析缓存，不动 `attempts.jsonl`，也不碰 `outputs/`。

项目里另有一份按学者分目录的约定（`data/fulltext/<slug>/`）：新学者由 `new-scholar` 生成配置时自动带 slug，多个学者共用一台机器时各自成库，`--scholar` 可按目录单独统计与清理。

## 溯源字段

`run_meta.json` 的 `cache` 段说明这一轮的数字从哪来：

```json
"cache": {
  "llm_live_calls": 25,
  "llm_cache_hits": 24,
  "http_cache_hits": 63,
  "fulltext_cache_hits": 0,
  "llm_cache_entries": 481
}
```

`coverage.json` 另有 `fulltext_cache_hits`（本轮复用了几篇已下载 PDF）、`pdf_mismatch`（下到错件被拦）、`bibliography_prefiltered`（参考文献碎片在送 LLM 前被拦）。

## 密钥不进缓存

快照键与索引里的 URL 先过 `utils/http.py::redact_secrets`（`api_key=…`、`token=…` 等参数替换为 `***`），报错信息同样脱敏。密钥只从 `.env` 读取，`.env` 在 `.gitignore` 内。

## 不做的事

- 不预置任何论文、引文、代表作清单；`--corpus` 只有 `online`。
- 不在配置里写合作者名单、锚点论文、作者 ID：作者档案由 ORCID / 姓名+机构解析，S2 作者 ID 由"已收集论文的作者列表 + 标题重叠 ≥ 2"反查，且都写进 `decisions.jsonl`。
- 不把关键词兜底当判定：没有 LLM 时 `_preflight` 直接失败，除非显式 `--allow-heuristic` 演示。