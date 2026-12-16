# 缓存与数据溯源

程序只在一个地方读"论文正文"：运行时下载并写入 `data/fulltext/` 的 PDF。其余所有数据都是接口响应，且都可以缓存。缓存的目的不是"预置语料"，而是复跑时不必重复打接口、重复下载。

## 三层缓存

| 层 | 位置 | 内容 | 复用条件 | 失效方式 |
|---|---|---|---|---|
| HTTP 响应 | `.cache/citation_agent/http/http-*.json` | OpenAlex / S2 / Crossref / ORCID / dblp / OpenCitations / GitHub / HF 的 JSON | 同 URL + 同参数，且未超过 `http.cache_ttl`（默认 24h） | TTL 到期自动失效；`citation-agent cache --clear` |
| LLM 响应 | `.cache/citation_agent/misc/llm_*.json` | 判定请求的 prompt 哈希 → 模型原文 | 同 prompt 同模型 | 同上 |
| 本次运行快照 | `outputs/<run>/cache/` | 原始响应 + 请求 URL + 尝试码 + `sha256` | `--replay` 重放时必须逐字节一致 | 每次运行独立，不与其他轮混用 |
| 全文 PDF | `data/fulltext/<source_id>.pdf` | 程序下载的 PDF | 文件存在、非空、且文首能找到该来源标题 | `pdf_mismatch` 检查不过则重新走五跳 |

## 看板里的缓存操作

看板底部"本地缓存管理"只在通过本地服务打开时可用（`open_dashboard.bat`，或 `citation-dashboard --run outputs/<run>`），地址是 `http://127.0.0.1`。面板给四类东西的体积与文件数，并支持：

- 刷新统计（`GET /api/cache`，按文件名前缀区分 `http-` 与 `llm_`，PDF 单列）；
- 裁剪到 200 MB（`POST /api/cache/prune`，最旧优先删）；
- 清空接口缓存（`POST /api/cache/clear`，只删 `http-*`，不动模型判定缓存与 PDF）；
- 再分析：`replay` 用本次快照重放接口响应、`online` 正常联网但复用已下载 PDF（`POST /api/analyse`，后台起 `citation-agent run`，日志写在输出目录旁 `_<目录名>.log`）。

两条硬边界：清理动作只碰 `.cache/` 与 `outputs/<run>/cache/`，PDF 目录永不删除；再分析只复用"下载耗时长的资料"，候选发现、引用定位、性质判定依然由程序与模型在运行时重新执行，缓存不产出任何结论。`file://` 打开时面板显示提示，按钮不生效。

PDF 复用写死在 `fulltext/resolver.py` 里：命中缓存时返回 `FetchAttempt("cache", path, "success", "cache_hit")`，不消耗 `max_downloads`、不发网络请求。标题核对用 `utils/text.py::title_in_head`，因为 S2 的 `openAccessPdf` 偶尔指向另一篇论文（实测 25 个 PDF 里 12 个文首对不上），缓存里也可能残留错件。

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