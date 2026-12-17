# 密钥与公开数据接口配置

所有个人密钥、邮箱、镜像地址只放一个地方：**仓库根目录 `.env`**。
`.env` 已在 `.gitignore` 里，不会被提交；模板是 `.env.example`，逐项注释了获取方式。
代码侧只有一个读取入口 `src/citation_agent/utils/env.py`（`load_env`），导入 `citation_agent.config` 时自动加载一次；
已存在的环境变量优先，shell 里 `export` 的值不会被 `.env` 覆盖。

体检：`python -m citation_agent.cli env-check`，只打印掩码与连通性，不回显密钥。

邮箱类字段只有两个，填同一个地址即可：`CONTACT_EMAIL`（Crossref / arXiv / GROBID 的 User-Agent）
与 `OPENALEX_MAILTO`（OpenAlex 礼貌池）。

## 一、必填

| 变量 | 用途 | 怎么拿 |
|---|---|---|
| `LLM_API_KEY` | 引用意图判定、报告生成、消融评测 | 上海交大模型服务控制台申请，随 key 拿到 base url |
| `LLM_BASE_URL` | OpenAI 兼容端点 | 如 `https://models.sjtu.edu.cn/api/v1` |
| `LLM_MODEL` | 调用名 | `deepseek-chat`（快）/ `deepseek-reasoner`（慢、贵） |

缺任一项时 `LLMClient.available == False`，系统会整体降级成关键词基线，报告里会显示 `judge_method=heuristic`。

## 二、建议配（直接决定能不能扛住限流）

| 变量 | 作用 | 怎么拿 | 配额变化 |
|---|---|---|---|
| `S2_API_KEY` | Semantic Scholar 引文检索 | 填表申请 https://www.semanticscholar.org/product/api#api-key-form ，人工审核，通常 1–3 个工作日发到邮箱 | 匿名共享池约 1 RPS 且经常 429；带 key 独立配额 |
| `OPENALEX_MAILTO` | OpenAlex 礼貌池 | **不用申请**，填本人邮箱即可 | 免注册，但 2026-12 起免费额度按出口 IP 共享，用尽后礼貌池同样 429 |
| `OPENALEX_API_KEY` | OpenAlex 独立配额 | 登 https://openalex.org/ 用邮箱或 ORCID 建账号 → Settings → API key，免费 | 共享池额度耗尽后的唯一解法；配了之后所有请求自动带 `api_key` |
| `GITHUB_TOKEN` | 论文之外的影响力：GitHub 仓库/星标 | https://github.com/settings/tokens → Fine-grained token，只勾 Public repositories 的 Read-only | 匿名 60 次/小时 → 5000 次/小时 |
| `CONTACT_EMAIL` | Crossref / arXiv 的 User-Agent 联系方式 | 填本人邮箱 | 公开接口的礼貌要求，不加容易被限流 |
| `HF_ENDPOINT` | Hugging Face 端点（一般不用填） | 留空即可：代码用真实查询探路，先试 `huggingface.co`，取不到就自动换 `https://hf-mirror.com` 并记住能用的那个；想强制指定（自建反代）才填 | 解决 `getaddrinfo failed` 11002（直连 DNS 被拦）；实际使用的端点与原因会写进报告第五部分脚注 |

## 三、可选

| 变量 | 作用 | 怎么配 |
|---|---|---|
| `CLARIVATE_API_KEY` | Clarivate Web of Science Starter API（可选补充源，代码已接入但**未联调、默认关闭**） | 需机构订阅后由 Clarivate 分配，填进 `.env` 即可；请求走 `X-ApiKey` 头。启用需把 `sources.clarivate.enabled` 设为 true（或在 `/settings.html` 勾选）。缺密钥时程序只记“缺密钥、跳过”，不伪造成功 |
| `GROBID_URL` | PDF 结构化解析（正文 + 参考文献锚点），比 PyMuPDF 纯文本多出段落/章节定位 | 见下方“GROBID 三步走”；**注意真正生效的是 `configs/*.yaml` 的 `fulltext.grobid_url`，yaml 留空会覆盖这个环境变量** |

### GROBID 三步走（Windows）

1. 准备 Docker 引擎，两条路任选一条（`tools\grobid_start.ps1` 会自动探测用的是哪条）：
   - **A. Docker Desktop**：装上并启动，`docker version` 能出 Server 段。
   - **B. WSL2 发行版里装 Docker Engine**：`wsl --install -d Ubuntu` 之后
     `wsl -d Ubuntu-24.04 -u root -- apt-get update && apt-get install -y docker.io`，
     再 `wsl -d Ubuntu-24.04 -u root -- systemctl enable --now docker`（需要 `[boot] systemd=true`）。
     本机实测走的是这条：Docker Desktop 4.103 起 WSL 引擎时报
     `creating distribution storage: creating vhdx: ... failed to create virtual disk: The filename, directory name, or volume label syntax is incorrect`，
     换 DataFolder、unregister 重建都没用，于是改用发行版内的 Docker。
   GROBID 默认只发 Docker 镜像；官方 zip 里的 `grobid-service-*.jar` 没有主清单，`java -jar` 直接跑会报“没有主清单属性”。
2. 仓库根目录跑：
   ```
   powershell -ExecutionPolicy Bypass -File tools\grobid_start.ps1 -WriteEnv
   ```
   脚本会拉 `lfoppiano/grobid:0.8.1`、等 `/api/isalive` 返回 true、写 `GROBID_URL` 进 `.env`；
   走 WSL 方案时还会挂一个隐藏会话保活（发行版没有活动会话就被回收，容器会跟着停）。
   只想看环境是否就绪用 `-Check`；停掉用 `-Stop`；换端口 `-Port 8080`。
3. 把 `configs\chenlu.yaml` 的 `fulltext.grobid_url` 改成 `http://127.0.0.1:8070`（这一步不能省），
   然后 `python -m citation_agent.cli env-check` 应出现
   `GROBID: http://127.0.0.1:8070（来自 yaml）→ true（可用）`。

**拉镜像会撞墙**：本机 `registry-1.docker.io` 的 TLS 握手被重置（Windows 与 WSL 里都是
`Recv failure: Connection reset by peer`，但 TCP 443 是通的）。可用代理实测只剩
`docker.1panel.live`（返回 200）、`dockerproxy.net`（200）、`hub.rat.dev`（302）；
`docker.m.daocloud.io` 返 403，`docker.1ms.run` 把 blob 重定向到 `cloudfront-docker-cf.mrs.1ms.run` 后 TLS 超时。
脚本在直连失败时按 `docker.1panel.live/<镜像>` 拉一次再打回官方 tag，配置里不固化代理地址。
WSL 方案的 `~/.config` 侧也建议在 `/etc/docker/daemon.json` 里配 `registry-mirrors`。

没装 Docker 也能跑主程序：引用定位退化为 `approx_location`（页码 + 字符区间），报告与校验会如实标注，不影响结果可复现；
但 B 线“定位精度”会打折，能装就装。GROBID 常驻约 3–4 GB 内存，长任务期间别和 IDE 抢。

## 四、不需要密钥的公开接口

- Crossref：`https://api.crossref.org/works`（配 `CONTACT_EMAIL` 进礼貌池）
- ORCID 公共 API：`https://pub.orcid.org/v3.0/`（读公开记录不需要 token）
- arXiv API：`https://export.arxiv.org/api/query`（用于预印本兜底下载）
- OpenCitations：`https://opencitations.net/index/api/v2/`
- dblp：`https://dblp.org/search/publ/api`（当前对本机返回 202 反爬页，已降级为可选源）

## 五、当前实测状态（2026-12-15，上海）

```
dblp=202（反爬）  OpenAlex=429（Insufficient budget，需自带 api_key）  SemanticScholar=200
Crossref=200  OpenCitations=200  ORCID=200
LLM=可用（models.sjtu.edu.cn / deepseek-chat）
```

已填 `CONTACT_EMAIL` / `OPENALEX_MAILTO` 之后 OpenAlex 仍是 429：返回体明确写着
`Insufficient budget ... add ?api_key=YOUR_KEY`，即免费池按出口 IP 共享、当日额度已被耗尽（重置时间 46418 秒后，UTC 零点）。
此时必须补 `OPENALEX_API_KEY`；未补之前系统会自动退回 S2 + ORCID + Crossref 三条线，不阻塞运行。

`S2_API_KEY` 仍是提升候选池规模的首选：匿名共享池 1 RPS 且频繁 429，申请通常 1–3 个工作日。