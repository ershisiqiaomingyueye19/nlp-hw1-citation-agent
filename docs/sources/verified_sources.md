# C 部分资料核验记录与出处

核验日期：2026-12-09。规则：只登记本次实际抓取到的官方页面，逐条给出 URL 与原文摘录；任何未取得官方来源的字段一律留空并在"未取得项"中说明，不使用推测值。

---

## 1. 目标学者身份（含一处重要更正）

官方页面：上海交通大学计算机学院教师页
<https://cs.sjtu.edu.cn/en/jiaoshiml/chenlu.html>

英文信息区原文：

> Lu Chen
> Associate Professor
> Email：chenlusz@sjtu.edu.cn
> Institute：Institute of Machine Intelligence
> MainPage：<https://coai-sjtu.github.io>

中文简介原文（节选，未改动措辞）：

> 陈露，上海交通大学计算机学院副教授/博导，上海创智学院全时导师，X-LANCE 实验室成员。研究方向为大语言模型基础技术、智能体及其在科学领域的交叉应用，以第一作者或通讯作者（含共同）在Cell子刊、TPAMI、TACL期刊以及NeurIPS、ICML、ACL等人工智能领域重要国际会议发表论文60余篇。……研发了DFM系列对话大模型（包括ChemDFM化学材料大模型），相关技术已成功在智能手机、汽车智能座舱、科学研究等领域取得大范围推广应用。

结论与更正：

- 机构为**上海交通大学**，职称为**副教授/博导**。`configs/chenlu.yaml` 原写"北京邮电大学"、报告标题原写"教授"，均与官方页面不符，已按官方信息更正。
- 三篇白名单论文的作者署名均为 Lu Chen（ACL Anthology 原文，见第 2 节），且该页面自述研发 ChemDFM、为 X-LANCE 成员，可判定为同一人。
- 个人主页链接（页面给出的 MainPage）：<https://coai-sjtu.github.io>；配置文件中的 `homepage` 采用学院官方教师页，便于回查。

---

## 2. 三篇代表作元数据（ACL Anthology / arXiv 原文）

### 2.1 LGESQL

页面：<https://aclanthology.org/2021.acl-long.198/>
Anthology ID：`2021.acl-long.198`；DOI：`10.18653/v1/2021.acl-long.198`；Year：2021；Month：August；Pages：2541–2555。

Cite (ACL) 原文：

> Ruisheng Cao, Lu Chen, Zhi Chen, Yanbin Zhao, Su Zhu, and Kai Yu. 2021. LGESQL: Line Graph Enhanced Text-to-SQL Model with Mixed Local and Non-Local Relations. In *Proceedings of the 59th Annual Meeting of the Association for Computational Linguistics and the 11th International Joint Conference on Natural Language Processing (Volume 1: Long Papers)*, pages 2541–2555, Online. Association for Computational Linguistics.

### 2.2 WebSRC

页面：<https://aclanthology.org/2021.emnlp-main.343/>
Anthology ID：`2021.emnlp-main.343`；DOI：`10.18653/v1/2021.emnlp-main.343`；Year：2021；Month：November；Pages：4173–4185。

Cite (ACL) 原文：

> Xingyu Chen, Zihan Zhao, Lu Chen, JiaBao Ji, Danyang Zhang, Ao Luo, Yuxuan Xiong, and Kai Yu. 2021. WebSRC: A Dataset for Web-Based Structural Reading Comprehension. In *Proceedings of the 2021 Conference on Empirical Methods in Natural Language Processing*, pages 4173–4185, Online and Punta Cana, Dominican Republic. Association for Computational Linguistics.

### 2.3 ChemDFM（注意标题变体）

页面：<https://arxiv.org/abs/2401.14818>

原文信息（逐字）：

> **arXiv:2401.14818** (cs)
> Submitted on 26 Jan 2024 ([v1]), last revised 2 Jul 2025 (this version, v6)
> Title: Developing ChemDFM as a large language foundation model for chemistry
> Authors: Zihan Zhao, Da Ma, Lu Chen, Liangtai Sun, Zihao Li, Yi Xia, Bo Chen, Hongshen Xu, Zichen Zhu, Su Zhu, Shuai Fan, Guodong Shen, Kai Yu, Xin Chen
> Comments: 10 pages, 12 figures, 12 tables. Published on Cell Report Physical Science, DOI: this https URL
> Journal reference: Cell Rep. Phys. Sci. 6 (2025) 102523
> Related DOI: https://doi.org/10.1016/j.xcrp.2025.102523

v1 版本页面标题（arXiv PDF）：<https://arxiv.org/pdf/2401.14818v1>

> ChemDFM: Dialogue Foundation Model for Chemistry

处理方式：配置的 `whitelist_titles` 采用 v1 标题（这是 2024 年预印本发布时的正式标题，引用者多按此引用）；v6 与期刊版改名为 "Developing ChemDFM as a large language foundation model for chemistry"。**若检索到的候选论文使用新标题，需要在白名单里补充该标题或建立标题别名映射**，否则会漏检期刊版引用。

作者位次提示：三篇中只有 LGESQL、WebSRC 把 Lu Chen 放在第 2 作者；ChemDFM 中 Lu Chen 为第 3 作者。身份核验逻辑需要覆盖"非首末位作者"，否则这三篇的代表作身份判断会不一致。

---

## 3. 头衔名单来源与收录范围

### 3.1 ACM A.M. Turing Award

页面：<https://amturing.acm.org/byyear.cfm>，标题原文：`CHRONOLOGICAL LISTING OF A.M. TURING AWARD WINNERS`。

收录：1966–2025 全部得主，共 **81 人**（2025 年为 Bennett 与 Brassard 两人）。每人条目都带官方个人页链接（如 `https://amturing.acm.org/award_winners/bengio_3406375.cfm`）。

### 3.2 ACL Fellows

页面：<https://aclweb.org/aclwiki/ACL_Fellows>，原文：`Below is the current list of fellows.`；页面底部标注 `This page was last edited on 14 August 2026`。

收录：2011–2025 共 **107 人**。2025 年段落原文写明 `The ACL Nominating Committee has selected 11 ACL fellows for 2025`，与收录的 11 条一致。

条目格式统一为：`title = "ACL Fellow <year>"`，`url = https://aclweb.org/aclwiki/ACL_Fellows#<year>_Fellows`。

### 3.3 未收录（本次未取得可用的官方英文名单）

- IEEE Fellow：官方名录需要登录/交互检索，本次未取得可解析的完整列表。
- AAAI Fellow：未抓取到官方完整名单页。
- 中国科学院院士、中国工程院院士：官方名单为中文姓名，无法直接与英文引用署名匹配；要收录必须先建立"中文名—英文署名"对照，本次未做，避免臆造对照关系。

### 3.4 名单的使用边界

registry 只做"姓名 → 头衔"的静态匹配，**不构成身份核验**。身份仍需 ORCID、机构、共同作者等锚点；同名同姓（如 Min Zhang、Yue Zhang）在名单里只有一条，不能据此断定引用者就是该 Fellow。

---

## 4. 抓取记录

| URL | 用途 | 结果 |
|---|---|---|
| https://cs.sjtu.edu.cn/en/jiaoshiml/chenlu.html | 学者身份、职称、机构、主页 | 成功，全文可读 |
| https://aclanthology.org/2021.acl-long.198/ | LGESQL 元数据 | 成功，含 Cite (ACL) 与 DOI |
| https://aclanthology.org/2021.emnlp-main.343/ | WebSRC 元数据 | 成功，含 Cite (ACL) 与 DOI |
| https://arxiv.org/abs/2401.14818 | ChemDFM 标题、作者、版本、期刊 DOI | 成功 |
| https://amturing.acm.org/byyear.cfm | 图灵奖得主名单 | 成功，1966–2025 |
| https://aclweb.org/aclwiki/ACL_Fellows | ACL Fellow 名单 | 成功，2011–2025（分两次读取，无缺段） |
| https://dblp.org/search/publ/api?... | 论文元数据交叉核对 | 失败：DBLP 对本机直接请求返回反爬页（"Making sure you're not a bot"），改由浏览器人工下载 XML |
| https://pub.orcid.org/v3.0/expanded-search/... | 按姓名+机构检索 ORCID | 成功，但只返回两条无关档案（见第 7 节） |

---

## 5. 未取得项（保持为空，不做推测）

- **ORCID**：已取得，`0000-0001-8687-4806`（核验过程见第 7 节）。
- **合作者名单**：`collaborators` 仍为空；需要从 DBLP/OpenAlex 另行拉取后再填。
- **个人主页内容**（coai-sjtu.github.io）：本次只核到链接存在，未抓取正文。

---

## 7. ORCID 的取得与核验（人工下载 dblp XML 后在本地完成）

### 7.1 来源

由人工在浏览器打开 `https://dblp.org/pid/69/157-2` 并切换到 `https://dblp.org/pid/69/157-2.xml`，页面内容显示该记录为 `Lu Chen 0002`，`n="158"`（158 条发表记录），机构注记为 `Shanghai Jiao Tong University, Department of Computer Science and Engineering, China`，并自带一行：

```
<url>https://orcid.org/0000-0001-8687-4806</url>
```

同页的 `homonyms n="10"` 段落显示同名者共 10 人，其中 `Lu Chen 0001` 为 Aalborg University / 浙江大学背景的数据库方向研究者——**这两位不能合并**，正是作业里"同名候选全部保留再消歧"的实际案例。

### 7.2 交叉核验（ORCID 公共接口原文）

`https://pub.orcid.org/v3.0/0000-0001-8687-4806/record` 返回：

> name = Lu Chen

`https://pub.orcid.org/v3.0/0000-0001-8687-4806/works` 返回 6 组作品，年份与标题如下（原文，未改写）：

- 2026 | Pacer: Blockwise Pre-Verification for Speculative Decoding With Adaptive Length
- 2025 | DFM: Dialogue foundation model for universal large-scale dialogue-oriented task learning
- 2025 | EveMRC: Two-Stage Bidirectional Evidence Modeling for Multi-Choice Machine Reading Comprehension
- 2024 | Hierarchical Multimodal Pre-training for Visually Rich Webpage Understanding
- 2023 | A Heterogeneous Graph to Abstract Syntax Tree Framework for Text-to-SQL
- 2019 | AgentGraph: Toward Universal Dialogue Management With Structured Deep Reinforcement Learning

判定依据：DFM 系列（该教师页自述"研发了DFM系列对话大模型"）、text-to-SQL、网页结构化理解、对话管理，四项方向与该课题组一致；dblp 记录的机构亦为上海交大计算机系。故采纳 `0000-0001-8687-4806` 作为本人 ORCID，已写入 `configs/chenlu.yaml`。

### 7.3 仍待补齐

- dblp XML 全文（158 条）已取得并在本地解析，合作者名单与标题别名表已产出（见 `docs/sources/dblp_profile.md`）。
- ORCID 上只有 6 组作品，覆盖率低，不能替代 dblp/S2 作为完整发表列表来源。

---

## 6. 对项目的直接影响

1. `configs/chenlu.yaml` 的机构、主页、职称、署名词形已按官方页面更正；`name_variants` 只保留官方署名 "Lu Chen"，不再保留未核实的 "Chen Lu / L. Chen"。
2. `examples/identity/titles_registry_production.json` 已按上述两份官方名单重建（188 条：图灵奖 81 + ACL Fellow 107），每条都带官方 URL；demo 用的假条目仍隔离在 `titles_registry.json`。
3. 仍需人工完成、且无法从网页直接取得的部分：ORCID 核实、IEEE/AAAI/院士名单的英文对照、ChemDFM 标题别名映射。

---

## 8. 中文侧记录：CNKI 作者知网节（人工截图 2026-12-11）

页面：`kns.cnki.net` 作者知网节，作者名 **陈露**，单位 **上海交通大学**，学科标注"计算机软件及计算机应用"。

页面原文关键字段：

```
总发文量：1    总下载量：418
作者关注领域：强化学习 / 知识和数据双驱动 / 线性规划 / 任务型对话系统 /
              结构化深度学习 / 对话管理 / 图神经网络
作者文献（最高被引 / 最高下载）：
  [1] 认知型口语交互系统中的对话管理技术[D]. 陈露. 上海交通大学, 2020.
```

同名作者栏另列 5 个"陈露"，分属：贵州日报社（工业经济、宏观经济管理与可持续发展）、贵州中医药大学第二附属医院（中医学、临床医学）、中国政治与国际政治、中化学中科环境科技（北京）有限公司（环境科学与资源利用）、北京小米移动软件有限公司（工业通用技术及设备）。

**判定**：作者导师栏显示 **俞凯**，与 dblp 高频合作者 Kai Yu（158 条中 156 条共同署名）一致，身份闭环。

### 8.1 检索复核（2026-12-11）

高级检索条件：`作者=陈露(精确) AND 作者单位=上海交通大学(精确)`，总库共 8 条。逐条核对：

| # | 题名 | 来源 / 类型 | 是否本人 |
|---|---|---|---|
| 1 | AIGC 赋能剧场艺术的创新实验研究…… | 文化产业研究，2026，期刊 | 否（传播学） |
| 2 | 日语专业四级考试词汇语法的内容效度研究 | 日语教育与日本学，2024，期刊 | 否（日语教学） |
| 3 | 认知型口语交互系统中的对话管理技术 | 上海交通大学，2020-05-17，**博士**，被引 1 / 下载 466 | **是** |
| 4 | 影子跟读练习法在日语口语教学中的应用实践 | 日语教育与日本学研究，2018，期刊 | 否 |
| 5 | 中国股市泡沫与负泡沫的形成及破灭…… | 上海交通大学，2015，**硕士** | 否（金融） |
| 6 | 合理市盈率测度模型之文献综述 | 时代金融，2014，期刊 | 否 |
| 7 | 基于养分供需循环的种养结构耦合…… | 上海交通大学等，2014，科技成果 | 否 |
| 8 | 中国机构投资者与市场稳定性研究 | 中国证券市场发展前沿问题研究(2009)，2010，会议 | 否 |

结论：**8 条中仅 1 条属于本人**（2020 年博士论文），其余 7 条为同名的日语教学、金融/股市、文化产业、农业方向作者。注意第 5 条同为"上海交通大学 + 陈露"，只是 2015 年硕士——**姓名加单位双精确匹配仍会误合并**，这是本项目同名消歧必须保留合作者信号与年份/学科约束的直接证据。

据此确认：CNKI 无她的中文期刊产出，该渠道仅提供 1 条中文学位论文佐证，不进入常规抓取链路。截图存于 `examples/manual/cnki/`（`author_advisor.png`、`search_8hits.png`）。

**用途与边界**：

- 只能作为"中文姓名—机构归属"的一条佐证，以及同名消歧的真实样本（同一中文名对应 6 个不同领域的人），**不能**当作发表列表来源——该节点未认领，仅收录 1 条学位论文，而她 158 条作品几乎全是英文会议/期刊，CNKI 覆盖不到。
- 因此 C 部分的发表列表仍以 dblp（158 条）+ ACL Anthology/arXiv（3 篇代表作）+ ORCID 为主，CNKI 不进入抓取链路。

---

## 9. AAAI Fellows 名单（2026-12-11 取得）

来源页：`https://aaai.org/about-aaai/aaai-awards/the-aaai-fellows-program/elected-aaai-fellows/`
原页另存：`examples/manual/aaai_fellows.html`（221 KB，curl 带浏览器头部取得；`Invoke-WebRequest` 直连返回 403，需带 `Accept` / `Accept-Language` / `Accept-Encoding` 头）。

**页面结构（原文）**：

```html
<h2 class="wp-block-heading" id="1990">Elected in 1990</h2>
<p class="wp-block-paragraph">James F. Allen,<em> University of Rochester and Institute for Human and Machine Cognition</em><br>Ruzena Bajcsy,<em> University of Pennsylvania</em><br>…</p>
```

1992 年及以后为「一条一段」：`Name <em>Affiliation</em><br>For significant contributions to …`；1990–1991 两年是「一段多行」，只有姓名与单位、没有评语，靠 `<br>` 分行。

**解析结果**：378 人，覆盖 1990–2026 共 37 届。逐年人数（部分）：2026 年 12 人、2025 年 16 人、2024 年 12 人、1993 年 23 人、1992 年 20 人、1991 年 21 人、1990 年 55 人。

**已核的处理约定**：

- 每人一条 `{names, title: "AAAI Fellow <year>", source: "aaai-fellows", url: <页面>#<year>, year, affiliation_at_election}`；
- 带括号的姓名展开别名，如 `Maria-Florina (Nina) Balcan` → `Maria-Florina Balcan` / `Nina Balcan`；
- `In Memoriam` 名单（另一页、含重复当选年）**未合入**，解析时在 1990 年标题后截断；
- 原页面的姓名讹误照原样保留、未擅自改写：`Innderjit Dhillon`（2022，通行为 Inderjit）、`Eric Poe Xing`（2016，通行为 Eric P. Xing）、`Csaba Szepesvàri`（2023，重音符位置有误）。若后续这些名字出现在引用者中需要匹配，应显式加别名而不是改原文。

**合并后注册表**：`examples/identity/titles_registry_production.json` 共 566 条 = 图灵奖 81 + ACL Fellow 107 + AAAI Fellow 378，姓名键 607 个。同一人可挂多条头衔，已实测：

```
Judea Pearl   → ACM A.M. Turing Award 2011 + AAAI Fellow 1990
Mohit Bansal  → ACL Fellow 2025 + AAAI Fellow 2025
Yann LeCun    → ACM A.M. Turing Award 2018 + AAAI Fellow 2020
```

**仍未收录**：IEEE Fellow（官方目录需机构登录，且只能交互检索）、中国工程院院士。中科院院士见 §10（本轮已收录，但国内院士只有中文名）。因此报告中只能说「在已覆盖名单内未发现」，不能说「不存在」。

---

## 10. 中国科学院院士名单（2026-12-11 取得）

### 10.1 学部路径（截图里的 `xxjsxb` 是错的）

截图中的信息技术科学部地址写作 `/ysxx2022/ysmd/xxjsxb/`，实测 **404**（页面 1 KB，无名单）。正确路径是 `/ysxx2022/ysmd/xxjs/`。名单根页 `https://casad.cas.cn/ysxx2022/ysmd/` 会 JS 跳到 `./qtys/`，六个学部的真实入口为：

```
/ysxx2022/ysmd/sxwl/   数学物理学部
/ysxx2022/ysmd/hxb/    化学部
/ysxx2022/ysmd/smkx/   生命科学和医学学部
/ysxx2022/ysmd/dxb/    地学部
/ysxx2022/ysmd/xxjs/   信息技术科学部
/ysxx2022/ysmd/jskx/   技术科学部
/ysxx2022/wjys/        外籍院士
```

原页已另存 `examples/manual/cas_{sxwl,hxb,smkx,dxb,xxjs,jskx}.html`、`cas_wjys.html`。

### 10.2 人数：879 人，不是 877

各学部名单里的姓名链接数：数学物理 163、化学 138、生命医学 162、地学 146、信息技术 **113**、技术科学 157，合计 **879**。前一轮按姓名去重得 877，少的 2 人正是两组同名——**官方名单里确实有重名的两位院士**，不是抓重：

| 姓名 | 学部 | 两人分别是谁（简介原文摘句） |
|---|---|---|
| 郭雷 | 信息技术科学部 | 「郭雷（中国科学院），控制科学家……2001 年当选」／「郭雷（北航），控制科学与工程专家，主要从事抗干扰控制理论与应用领域的研究……2023 年当选」 |
| 张旭 | 生命科学和医学学部 | 「神经科学家……2015 年当选」／「泌尿外科学专家，主要从事泌尿外科腹腔镜及机器人领域研究……2021 年当选」 |

因此改为**按个人简介页 URL 去重**（`examples/identity/cas_academicians.json`，879 条，`count` 与 `divisions` 均按 URL 计）。截图里信息技术科学部标注 113 人，与实际链接数一致。

### 10.3 国内院士只有中文名，不做拼音转写

逐页抽查（如包为民 `…/xxjs/200906/t20090624_1807840.html`）正文只有中文简介：「制导与控制专家，主要从事飞行器设计研究。1960 年生于黑龙江哈尔滨……2005 年当选为中国科学院院士。」**页面没有英文姓名字段**，正则也抓不到拉丁字母人名。

结论：879 条按 `names: [中文名]` 入库。拼音转写（如「郭雷」→「Lei Guo」）一律不做——郭雷有两人、张旭有两人，拼音还会与海外同名华人撞车，属于凭印象推断，违反本项目的取证原则。**代价是英文文献侧不会命中这部分名单**，报告里必须写明院士一项的生效范围仅限中文署名。

### 10.4 外籍院士：158 人，官方页自带中英对照

`/ysxx2022/wjys/` 的列表每条就是「中文译名（English Original）」：

```
约翰·霍普克罗夫特（John Edward Hopcroft）
皮埃尔·阿戈斯蒂尼（Pierre Agostini）
易卜拉欣·阿卜杜拉赫莫诺夫（Ibrokhim Abdurakhmonov）
```

解析得 **158 条**，英文名无一条异常、无重名，另存 `examples/identity/cas_foreign_academicians.json`。这是唯一一类**官方直接给出英文原名**的院士数据，英文引用文献可以真正匹配上。

入库时每人 `names` 放三项：英文全名、去中间名的短式（如 `John Edward Hopcroft` → `John Hopcroft`，共 58 个，无一冲突）、中文译名。短式是同一人的书写变体，不是另一个人。

### 10.5 合并后注册表与实测

`examples/identity/titles_registry_production.json` 共 **1603 条** = 图灵奖 81 + ACL Fellow 107 + AAAI Fellow 378 + 中科院院士 879 + 外籍院士 158，姓名键 1855。

```
John Hopcroft          → ACM A.M. Turing Award 1986 + 中国科学院外籍院士
John Edward Hopcroft   → 中国科学院外籍院士（全名单独命中）
郭雷                   → 中国科学院院士（信息技术科学部）   两条合并为一条同头衔
Judea Pearl            → ACM A.M. Turing Award 2011 + AAAI Fellow 1990
Wei Wang               → 0 条
```

`Wei Wang` 返回 0 条是预期行为：`identity._registry_titles` 做归一化后全等匹配，不做模糊/子串匹配，弱名不会靠头衔表"蒙"上。另外头衔只在锚点达到 high/medium 之后才挂（`verify_identity` 在 `confidence in {"none","low"}` 时直接返回、头衔留空），所以新增 1037 条院士记录**不会**把 unverified 洗成"有头衔"。

### 10.6 仍缺

IEEE Fellow（官方目录需机构登录、只能交互检索）、中国工程院院士（未抓）、国内 879 位院士的英文名（无官方来源，只能逐人靠机构页/dblp 核实，成本高且收益低——实际引用者里出现的华人院士以海外任职者居多，多已落入外籍院士或已有名单）。

---

## 11. 已下载语料体检与引用语境标注集（2026-12-11）

### 11.1 PDF 完整性：13 篇是截断的

对 `examples/manual/fulltext/` 62 个 PDF 逐个检查是否以 `%%EOF` 结尾、能否打开：**13 个文件被截断**（文件尾没有 EOF 标记，1.1 MB–11.7 MB，`pypdf` 报 `PdfStreamError: Stream has ended unexpectedly`）。这 13 个在 `downloads.csv` 里全部记为 `status=ok`——原下载脚本只校验 HTTP 200 与字节数，没有校验 PDF 结构，**下载成功率被高估了**。

```
chemdfm_02, chemdfm_17, lgesql_01, lgesql_06, lgesql_07, lgesql_18,
websrc_01, websrc_10, websrc_12, websrc_13, websrc_14, websrc_17, websrc_18
```

按 `status` 统计 63 条：ok 59 + manual_ok 2 + fail 2；其中 ok 里 13 条实为截断，**可用 48 个文件**（含 3 篇代表作与 2 个代表作 arXiv 版）。体检结果存 `examples/manual/citlist/pdf_health.json`。

### 11.2 重复文件

`ChemicalScience10.1039d6sc01168c.pdf` 与 `chemdfm_05` 是同一篇论文（Chemical Science，2026，17:11114–11126）；`Materials Genome Engineering Advances，10.1002mgea.70042.pdf` 与 `chemdfm_15` 是同一篇。删重后可用被引文献 44 篇。

### 11.3 引用语境标注集：34 条，全部来自原文

对 44 篇可读文献做正文关键词定位（LGESQL / WebSRC / ChemDFM），得到 41 篇命中。剔除只出现在参考文献表、没有正文语境的 5 篇与 2 篇重复，最终标注 **34 条**：

- `examples/eval/gold_pdf_contexts.jsonl`：`evaluation.load_gold` 可直接读，字段合规范；额外带 `page`（PDF 物理页）。
- `examples/eval/gold_pdf_contexts.meta.json`：每条对应文件名、代表作、页码、判定依据、备注。
- `examples/eval/gold_pdf_contexts.review.md`：人工审核表，逐条列原文短引与规则基线判定。

类别分布：background 15、data_reuse 9、comparison 7、result_positive 2、method_extend 1；**method_adopt / negative / unclear 均为 0**。分布偏斜是真实语料的性质（LGESQL 几乎全被写在 related work 里，WebSRC 多被当作评测数据集，ChemDFM 多进基线表），不是标注偏好。

### 11.4 规则基线在真实语境上基本失效

同一套 heuristic 判定器：

| 标注集 | n | macro-F1 | function 准确率 |
|---|---|---|---|
| 模板自造 `examples/eval/gold_labels.jsonl` | 100 | 0.7454 | — |
| PDF 真实语境（本表） | 34 | **0.1143** | **0.206** |

> 0.1333 是 2026-12-11 初版 gold 的数字；2026-12-13 修了 G010/G019/G026/G030 四条句界（详见 `examples/eval/gold_pdf_contexts.review.md` 顶部说明，category 未改），重跑后为 0.1143，CI [0.0400, 0.2083]，逐条一致 5/34。消融：no_window 0.1323、no_section 0.1143。

逐条只对 5/34。规则基线把 background 几乎全判成 method_extend / method_adopt / unclear（background 仅预测 1 条，support 15）。结论：**模板集上的 0.7454 是自造的虚高数字**，此前"评测节"引用它站不住；真实语境下不接 LLM 不可用。

### 11.5 其他头衔名单的可达性（本轮实测）

| 名单 | 地址 | 结果 |
|---|---|---|
| 中国工程院院士 | `https://www.cae.cn/cae/html/main/col48/column_48_1.html` | **200**，页面声明"全体院士名单(968人)"，另有外籍院士名单 `/col50/` |
| Academia Europaea | `https://www.ae-info.org/ae/Member` | **200**（793 KB） |
| AAAS Fellow | `https://www.aaas.org/fellows/historic` | `requests` 403，**curl 200**（297 KB） |
| ACM Fellow | `https://awards.acm.org/fellows/award-recipients` | 403；`www.acm.org` 全站 403，curl 同样被拒 |
| IEEE Fellow | `https://www.ieee.org/membership/fellows/index.html` | 202 反爬挑战页 |

即：除 IEEE 外，中国工程院、Academia Europaea、AAAS 三项可免费抓取（后两者是英文名，对本项目的英文匹配更有用），ACM 整个域名当前不可达。

---

## 12 诺奖名单（2026-12-12 抓取）

- 来源：`https://api.nobelprize.org/2.1/laureates`（官方开放数据，实测 200，无需 key）。
- 产出 `examples/identity/nobel_laureates.json`：**1005 条获奖记录、1000 人**（195 人跨年份重复获奖）。
- 分类计数：生理学或医学 235、物理 231、化学 202、文学 123、和平 113、经济学 101。
- 每条字段 `names[官方 knownName + fullName] / title（"Nobel Prize in Physics 2021"）/ source=nobel / url（官方个人页）`，报告里可直接点开回查。
- 合并后注册表 **2608 条、姓名键 3115**：图灵奖 81、ACL Fellow 107、AAAI Fellow 378、中科院院士 879、外籍院士 158、诺奖 1005。
- 合并脚本 `scripts/merge_registry.py` 只增不删，去重键为 (姓名, 头衔, url)——只按 (姓名, 头衔) 去重会把中科院两位同名"郭雷"合并掉一个，已修正并复验（两人均保留）。

## 13 用名单反查引用者（2026-12-12）

原语料按下标顺序取，作者全是无名团队，"高影响力学者引用"这一维度必然为 0。改法不是换样本，而是**先反查、再补样**：

1. `scripts/screen_citers.py` 取 499 条候选的被引文献（DOI/arXiv 批量查 S2，481 条命中记录），把作者名与注册表做全等匹配（不做模糊）。
2. 命中 **16 条 / 15 篇**：lgesql 5、websrc 7、chemdfm 4。涉及 Heng Ji、Mohit Bansal、Dan Roth、Jimmy Lin、Kam-Fai Wong、Qun Liu、Yue Zhang、Min Zhang、Hang Li、Ming Zhou、Haifeng Wang、Jun Zhu、Yixin Chen 等。
3. `scripts/add_notable_papers.py` 下载其中可开放获取的 14 篇，**校验 %PDF 头 + %%EOF 尾 + 页数**（此前 13 篇截断被记成 ok 的漏洞在此处已堵住），失败 0。
4. 与原 45 篇并存，不替换；`downloads.csv` 里 `group=NOTABLE` 可单独统计。

### 13.1 身份核验的三个修正（本轮）

- **不再按姓名搜人**：S2 `author/search` 无 key 时把 "Ruisheng Cao" 返回成 "Cao Rui-sheng"、把 "Percy Liang" 返回成 "L. Percy"，且无 ORCID/机构；OpenAlex 当日 429。改用引用文献**自身书目元数据的作者表**作锚点（`paper_author_list`，confidence=medium）。
- **同名不等于同一人**：头衔只按姓名全等落到人头上时标 `titles_match=name_only`，报告里强制加"同名匹配，未核机构/ORCID"。
- **中间作者只记参与**：知名学者不在第一/末位时记 `team_member`，不计入高影响力（作业原文：出现在共同作者名单只说明参与）。

### 13.2 修正后的运行结果（`outputs/manual_run10`）

- 语料 59 篇（原 45 + 补充 14），可读 59、定位 33、判定 33、证据 42 条、独立支持单元 33。
- 身份：unverified 由 35 降到 **3**（3 条是没有作者侧表的来源）；有头衔命中 **7 条**。
- 高影响力引用者：Min Zhang（ACL Fellow 2024，lgesql-155）、Jimmy Lin（ACL Fellow 2024，websrc-71）、Mohit Bansal（AAAI/ACL Fellow 2025，websrc-117）；Ming Zhou、Yixin Chen 属中间作者，单列"仅记参与"。
- 仍未解决：这 4 篇的引用性质分别是 data_reuse 与 negative，**高影响力 + 正向采用**的组合仍未出现；且头衔均为同名匹配，需人工核实机构后才可写入结论正文。

---

## 14. 身份核验收尾：作者来源标注与"本人团队"判定（2026-12-12，`outputs/manual_run14`）

### 14.1 补上两篇缺作者文献的署名

`chemdfm-07`（MatVerse）与 `websrc-02`（TreeAgent）在 `authors.csv` 里作者为空，导致 3 条证据身份全为 unverified。两篇 PDF 首页都有署名行，`scripts/fill_missing_authors.py` 逐字抄录后**断言每个名字在首页文本中出现**才写入，并给 `authors.csv` 增加 `authors_from` 列：

- `chemdfm-07` → 18 位作者（Xuanyu Zhu, Qian Tan, Bo Chen, … , Tianfan Fu, Kai Yu, **Lu Chen**, Yuqiang Li, Xin Chen）
- `websrc-02` → 8 位作者（Wei Gu, Weiwei Qi, Jiajun Tang, Tianhang Zheng, Bo Chen, Zhibo Zhang, Jinfei Liu, Kui Ren）
- 两者的 `authors_from=pdf_first_page`；其余行缺省 `bibliographic_metadata`。

`manual_corpus._author_sidecar` 改为返回 `(作者列表, 来源标注)`，`CitationSource.authors_from` 如实取值。文档里"谁写了这篇论文"因此有据可查：一为 Crossref/arXiv 书目元数据，二为 PDF 首页署名。

### 14.2 `coauthor_only` 之前永远不会触发（已修）

`verify_identity` 用 `target_scholar in citer_authors` 判"目标学者本人是否也在作者表里"，而 `target_scholar` 传的是中文名"陈露"，英文作者表里只有 "Lu Chen"，比较恒为假。修法：

1. `verify_identity` 增 `target_names` 参数，把 `profile.name_variants`（陈露 / Lu Chen）与 `target_scholar` 一起归一化后比对；
2. 判"本人团队"落在**文献级**（`_verify_identity_cached` 里若目标学者在作者表中，整篇直接返回 `coauthor_only`，name 用英文署名词形），不放到逐作者循环里 —— 否则同一篇里每个普通作者都会被标成"仅共同署名"。实测 run13 就把第一作者 `Xuanyu Zhu` 误标成了共同署名，run14 已纠正为 `Lu Chen`。

`judge stage` 与 `orchestrator` 两处调用均已透传 `target_names=profile.name_variants`。

### 14.3 run14 结果

| 指标 | run12 | run14 |
| --- | --- | --- |
| 语料 / 可读 | 59 / 59 | 59 / 59 |
| 定位 / 判定 / 证据 | 33 / 33 / 42 | 33 / 33 / 42 |
| 身份 unverified | 3 | **0** |
| `coauthor_only` | 0 | 1（chemdfm-07，Lu Chen） |
| 高影响力个人层面 | Jimmy Lin、Mohit Bansal | 不变（二者机构已与首页核对） |

`chemdfm-07` 现在如实记为"仅共同署名（不计入高影响力）"——这篇引用文献本身有陈露署名，属其团队工作，不能作为第三方对她的评价。

### 14.4 截断 PDF 重下（13/13 全部修复）

13 篇截断（仅 `%PDF` 头、尾部无 `%%EOF`，pypdf 报 PdfStreamError）由 `scripts/repair_pdfs.py` 重下，校验 `%PDF` + `%%EOF` + 页数≥3 三条，失败不覆盖原文件。arXiv 直连约 15–30 KB/s，13 篇（约 90 MB）跑了约 1 小时，最终 **13 篇全部修复，0 篇失败**：

```
chemdfm_02 45页  chemdfm_17 84页  lgesql_01 14页  lgesql_06 30页  lgesql_07 14页
lgesql_18 14页  websrc_01 34页   websrc_10 39页  websrc_12 29页   websrc_13 23页
websrc_14 34页  websrc_17 29页   websrc_18 45页
```

`pdf_health.json` 已写回真实页数与 `has_eof`，`pdf_corrupt` 由 13 归零。

---

## 15. 目标学者 ORCID 的确认方式（2026-12-12）

### 15.1 从 ORCID 官网翻页找不到她，是检索方式的问题

- 姓名全量检索 `Lu Chen` 返回 **329,705 条 / 6,595 页**，第一页 50 条里没有任何一条机构含 Shanghai Jiao Tong University——但这只能说明"第一页没有"，不能推出"没有她"。
- 改用 ORCID 公共接口加机构过滤 `given-names:Lu AND family-name:Chen AND affiliation-org-name:"Shanghai Jiao Tong University"` 只返回 2 条：
  - `0009-0002-0674-7730`：2020 年起 SJTU 博士生，作品是 HarsanyiNet、对抗扰动、可解释性（非 NLP）；
  - `0000-0002-3933-2980`：仅机构名、0 篇作品。
- 原因：**她自己的 ORCID 记录没有填写任何 employment/education**，任何按机构过滤的检索都不会命中。

### 15.2 证据链：出版社存缴的 ORCID

`0000-0001-8687-4806`（`chenlu.yaml` 中一直使用的值）在 Crossref 的作者 ORCID 字段里被两篇论文同时存缴：

| DOI | 论文 | 该作者位次 | 同一篇里的其他 ORCID |
| --- | --- | --- | --- |
| 10.1109/tpami.2023.3298895 | A Heterogeneous Graph to Abstract Syntax Tree Framework for Text-to-SQL | 第 2 作者 Lu Chen | Ruisheng Cao、Jieyu Li、Hanchong Zhang、Hongshen Xu、Wangyou Zhang、Kai Yu(0000-0002-7102-9826) |
| 10.1109/taslp.2019.2919872 | AgentGraph: Toward Universal Dialogue Management | 第 1 作者 Lu Chen | Zhi Chen(0000-0003-4180-8455)、Kai Yu(0000-0002-7102-9826) |

两篇的作者名单与 `chenlu.yaml` 里 22 位高频合作者吻合；Kai Yu 的 ORCID 与 ChemDFM 期刊版（10.1016/j.xcrp.2025.102523）存缴值一致。该 ORCID 记录的 6 篇作品（DFM 对话大模型、text-to-SQL AST、AgentGraph、Visually Rich Webpage、EveMRC、Pacer）也全部落在她的研究方向内。

**结论**：`chenlu.yaml` 的 `orcid` 无需修改；"要她提供 ORCID"这项手动任务作废。剩下的只是确认 ChemDFM 论文首页的 "Lu Chen" 就是她（首页机构为 Suzhou Laboratory / Shanghai AI Lab / 上海交大，作者表并列 Kai Yu、Xin Chen，判断为同一人）。

---

## 16. 语料从 59 篇扩到 72 篇（2026-12-12，`outputs/manual_run17`）

### 16.1 13 篇修复后暴露的一个真 bug：manual 模式提前收口

修复完成后第一次重跑（run15）出现反常结果：`after_dedup` 72、`fulltext_attempted` 44、`located` 反而从 33 掉到 24。原因是判定循环里的"连续 25 篇无新增正向 → 材料不足就停手"规则：manual 语料是固定清单，不联网、不花检索预算，而 heuristic 判定下正向恒为 0，这条规则会把清单后半段整段丢掉。语料 59 篇时因为偶发 `result_positive` 重置计数，侥幸跑完；扩到 72 篇后顺序一变就停在 44 篇。

修法：`orchestrator` 里给该规则加条件 `and self.corpus != "manual"` —— 人工语料一跑到底。run16 起 `fulltext_attempted` 与 `after_dedup` 一致。

### 16.2 新增作者的两种来源

13 篇修复后新增的引用文献在 `authors.csv` 里没有行，导致 6–7 条证据身份 unverified。补法分两条路，都不靠猜：

- `scripts/backfill_authors.py`：按题名查 Crossref，**题名相似度 ≥0.85 才采纳**（初版没有这个门槛，把 0.32 相似度的论文作者表写了进去，已回滚重做）。实得 3 篇：lgesql-01、lgesql-18、websrc-01，`authors_from=crossref_metadata`。
- `scripts/fill_missing_authors.py`：Crossref 查不到的 9 篇（多为 2026 年新预印本，Crossref 还没条目），作者名按首页署名逐字抄录，脚本逐个断言"该名字确实出现在首页文本里"，`authors_from=pdf_first_page`。

两篇代表作自身的 PDF（idx=0）不是引用文献，不补作者表。

### 16.3 run17 结果

| 指标 | run14（59 篇） | run17（72 篇） |
| --- | --- | --- |
| 语料 / 可读 | 59 / 59 | 72 / 72 |
| 定位 / 判定 | 33 / 33 | 39 / 39 |
| 证据条数 | 42 | 49 |
| 独立支持单元 | 33 | 39 |
| 身份 unverified | 0 | **0** |
| pdf_corrupt / quote_failed | 13 / 0 | **0 / 0** |

证据类别分布：method_extend 13、data_reuse 10、method_adopt 8、background 7、negative 5、result_positive 3、comparison 2、unclear 1。

高影响力结论未变：个人层面仍是 Jimmy Lin（ACL Fellow 2024，websrc-71）、Mohit Bansal（AAAI/ACL Fellow 2025，websrc-117）；Ming Zhou、Yixin Chen 为中间作者，仅记参与；`chemdfm-07` 仅共同署名（Lu Chen 本人署名）。新纳入的 13 篇里没有再出现头衔命中。

### 17. IEEE Fellow 名单：官方公告 PDF 逐年累积

IEEE 的 Fellow 目录站（`services27.ieee.org/fellowsdirectory/`）与 `ieee.org` 正文页在本机网络下都是 AWS WAF 挑战（HTTP 202、body 为空），`readdevops.com` 这类同路径镜像同样被 Cloudflare/WAF 挑战，`web.archive.org` 连接超时。因此改成"按届收官方公告 PDF"：每年的 class announcement 就是该届全量名单，逐年累积等价于全量名单。

**已入手的两年（官方 widen.net 发布页，200 可达）**

| 届次 | 发布页 | PDF 直链 | 页数 / 人数 |
| --- | --- | --- | --- |
| 2027 | `https://ieee-org.widen.net/s/fpdqvpfzg5/fellow-class-announcement-2027` | `.../content/kvzt8wn0ki/original/fellow-class-announcement-2027.pdf?u=4r4zoc&download=true` | 47 页 / 370 人（解析 369） |
| 2026 | `https://ieee-org.widen.net/s/qqrqr2nrk6/fellow-class-announcement-2026` | `.../content/4tknutatsc/original/fellow-class-announcement-2026.pdf?u=xpiv0m&download=true` | 59 页 / 350 人（解析 350） |

**解析方法**（`scripts/build_ieee_fellows.py`）：以 citation 行（以 `for ` 开头的贡献描述）为锚点，向前回推 3–4 行取姓名、单位、地点。不能反过来用姓名行做锚——`València, Spain`、`Universitat Politècnica de València` 这类大写词组形态与姓名一致，会把条目边界切错（试过，最好情况只剩 11 人、最坏 138 人）。姓名另外生成变体（去中间名缩写、连字符与空格互换），因为公告写全名、引用文献常省中间名；同名风险由机构比对兜底。

**并入结果**：`scripts/merge_registry.py` 的来源表改为支持通配 `ieee_fellows_*.json → ieee-fellows`，注册表变为 **3327 条 / 4910 个姓名键**（ACM 图灵 81、ACL 107、AAAI 378、中科院 879、外籍院士 158、诺奖 1005、IEEE 719）。

**run18 增量**（72 篇 / 定位 39 / 证据 49，unverified 0、pdf_corrupt 0，与 run17 一致）：

- **Qingsong Wen（IEEE Fellow 2027，Squirrel Ai Learning）** 出现在 websrc-16 第 7 作者 → `team_member`，机构与文献首页一致。
- **Mohit Bansal** 头衔由「AAAI 2025、ACL 2025」变为「AAAI 2025、ACL 2025、IEEE Fellow 2027」（IEEE 条目机构 = University of North Carolina at Chapel Hill，与文献首页一致），个人层面结论不变。
- 新增 3 条「同名待核」决策，均因首页未见名单机构而不计入高影响力：D11 Jun Zhu（AAAI 2024）、D12 Bin Li（IEEE 2026）、D13 Jing Liu（IEEE 2027）。

**仍缺**：2015–2025 各届公告 PDF。程序侧取不到（WAF 挑战在 TLS/JS 层，Python 拿不到 body；浏览器能渲染但下载通道拿不到字节），已把逐年链接写进 `docs/manual_followups.md` 第 1 项，需在真实浏览器里手动另存到 `examples/identity/raw/`。这批文件到位后要适配 2022–2025 的单行版式（"姓名 单位 城市 国家" 一行 + `for ...` 一行），再重跑合并与管线。

### 18. PDF 后端差异：PyMuPDF 与 pypdf 会改证据数（canonical = run19）

装上 `requirements.txt` 里声明的 PyMuPDF 之后，同一套代码、同一批 72 篇语料重跑（`outputs/manual_run19`），证据从 49 条变成 **48 条**，其余三项计数不变：定位 39、判定 39、unverified 0、pdf_corrupt 0、quote_failed 0。

逐条比对后差异只有三处，全部落在 `chemdfm-15` 附近：

- `chemdfm-15` 少 1 条证据（4 → 3），消失的那条原本判为 `negative`；
- 另有 2 条改了类别：`lgesql` 一篇的 `data_reuse → background`、`websrc` 一篇的 `method_adopt → background`。

**原因不在判定逻辑**：`fulltext/parser.py` 的纯文本兜底"优先 PyMuPDF，缺依赖时退到 pypdf"，两个库对同一页的行/段切分不同，句子边界随之偏移，判定窗口（默认 1 句，阶梯到段落）取到的句子集合就不同，于是有的证据换了类别、有的整条不再成立。装上 PyMuPDF 之前那些 run（run17 = 49 条、run18 = 49 条）实际跑的是 pypdf 兜底路径。

**口径**：以 `requirements.txt` 声明的依赖为准，**规则模式的基准结果是 run19（72 篇 / 定位 39 / 证据 48）**。类别分布：method_extend 13、background 9、data_reuse 9、method_adopt 7、negative 4、result_positive 3、comparison 2、unclear 1。头衔命中与高影响力结论完全不变（Jimmy Lin、Mohit Bansal、Qingsong Wen、Ming Zhou、Yixin Chen、`chemdfm-07` 共同署名）。

> 2026-12-13 修订：run19 / run20 的输出目录已被清理，规则口径由 `outputs/manual`（同日 01:22 的 72 篇 / 39 单元 / 48 证据快照，`heuristic_judged=39`）代表，逐项计数与 run19 相同。**两者的定位已降为对照基线，canonical 是接 LLM 的 `outputs/manual_run24`，见 §20**；本节保留的是规则基线口径，不要与 §20 的数字混用。

复现：

```
cd D:\homework\自然语言处理\assignment1-citation-agent
$env:PYTHONPATH='src'
py -m citation_agent.cli run --config configs/chenlu.yaml --corpus manual --out outputs/manual_run19
```

**给报告的一句话**：证据总数对 PDF 解析后端敏感（±1 条、2 条类别漂移），因此所有数字都标注了运行目录与解析后端，不把 49 与 48 混用。

### 19. 引用者同名判定：11 条人工结案（2026-12-13，`outputs/manual_run20`）

自动比对只能拿"名单上的当选机构"去文献首页找字符串。学者换过单位、双聘、或公司名写法不同（Langboat Ltd. vs Langboat Technology），都会被误判成"同名不同人"；反之，像 `Young Lee` 这种被自动截短的别名，会把毫无关系的统计教师命中成中科院外籍院士。为此新增人工判定表 `examples/manual/citlist/affiliation_overrides.csv`（`citer,verdict,resolved_affiliation,evidence_url,evidence`），配置项 `identity.affiliation_overrides`；`same_person` 直接采信头衔并写 `confirmed_manual`，`different_person` 一律不采信头衔并写 `different_person`。

判定依据（均可在表内 evidence_url 回查）：

| 引用者 | 判定 | 依据 |
|---|---|---|
| Min Zhang | 同一人（改判） | 张民个人主页同时列哈工大（深圳）特聘校长助理与苏州大学未来科学与工程学院院长；SeSQL 首页为 Soochow、`minzhang@suda.edu.cn` |
| Dan Roth | 同一人 | SQL2NL 论文单位 Oracle AI、`dan.roth@oracle.com`；ACL 2012 / AAAI 2009 为 UIUC 时期头衔 |
| Ming Zhou | 同一人 | AGENT-NEXUS 单位 Langboat Technology，与名单 Langboat Ltd. 同一公司 |
| Kam-Fai Wong | 同一人 | ViTLP 首页 `kfwong@se.cuhk.edu.hk`，CUHK |
| Haifeng Wang | 同一人 | DuReader_vis 首页 `wanghaifeng@baidu.com`，Baidu |
| Heng Ji | 同一人 | 三篇首页均 UIUC（Siebel School / `illinois.edu`） |
| Jun Zhu | 不同人 | CodeS 的 Jun Zhu 属北京 AI-Finance；AAAI 2024 Fellow 朱军为清华 TSAIL |
| Bin Li | 不同人 | Mage-VL 属 Microsoft Mage Team；IEEE 2026 名单记天津大学 |
| Jing Liu | 不同人 | DuReader_vis 属百度；IEEE 2027 名单记西安电子科技大学 |
| Young Lee | 不同人 | 名单条目实为李永熙 Young Hee Lee；该文作者为 Okanagan College 统计教师 |
| Hang Li | 不同人 | Q-Mask 属小米 MiLM Plus；ACL 2019 李航主页列清华 AIR + 字节顾问 |

同时修掉注册表一个别名 bug：`李永熙 / Young Hee Lee` 的 `names` 里混进了一个由截断产生的 `Young Lee`，已删除（注册表条目仍 3327 条）。

**run20 与 run19 对比**：72 篇 / 定位 39 / 证据 48 / 类别分布逐项相同（method_extend 13、background 9、data_reuse 9、method_adopt 7、negative 4、result_positive 3、comparison 2、unclear 1）；"引用者身份同名待核"决策由 5 条降为 0，Min Zhang 与 Ming Zhou 转为机构已核，Min Zhang 作为 SeSQL 末位作者计入个人明确评价（ACL Fellow 2024）。

### 20. canonical 运行口径：接交大模型的 `outputs/manual_run24`（2026-12-13 23:54）

**为什么由本节定口径**：作业要求的是"用 LLM 完成判定"的智能体，规则基线（§18/§19）只是对照。`.env` 里有 `LLM_API_KEY` 时 `run` 自动走 LLM，因此提交版结果以本轮为准。

**配置**：`configs/chenlu.yaml` 的 `llm:` 段指向 `https://models.sjtu.edu.cn/api/v1`，模型 `deepseek-chat`，`temperature=0.0`，`timeout=120`。本轮实耗 76 次 LLM 调用、577 秒（约 15 s/次判定），预算上限 `max_llm_calls 2000`、`max_wall_seconds 1800`，未触发收口。

**结果**：候选 77 → 去重 72 → 全文 72/72 成功 → 定位 39 个支持单元 → 全部 39 个判定 → **48 条证据**，`validation_ok: true`，`validation_issues: []`，`unverified_identity 0`、`quote_failed 0`、`pdf_corrupt 0`。单元数、证据数与规则基线（39/48）逐项一致，差别只在判定来源与类别。

**类别分布**（48 条证据）：background 34、unclear 5、comparison 4、method_adopt 3、method_extend 2；data_reuse、result_positive、negative 均为 0。

**四项必读的局限**（不是 bug，是当前 LLM 口径的真实边界）：

1. `data_reuse` 与 `negative` 在真实语料上被 LLM 判成 0。72 篇引用者里绝大多数是在相关工作或基准清单里罗列 LGESQL / WebSRC / ChemDFM，属于背景引用；但这明显偏保守——`websrc-07` 的 "We evaluate AXE on two primary benchmarks: SWDE and WebSRC"、`websrc-08` 的 "We evaluate on five vision–language benchmarks…" 都是典型的把数据集当评测资源使用，却被判成 unclear。
2. 这 5 条 unclear 全部来自"LLM 两次输出都没通过校验 → 退回 unclear"的兜底路径（`classifier.classify` 末尾）。兜底现在保留原句并做回查，所以证据不会丢、编号不会断，但类别信息是空的。
3. 参考文献表命中未剔除：`lgesql-10`、`lgesql-01` 这类证据的短引是文末条目或标题行。曾在 `fulltext/anchor.py` 加过参考文献章节过滤，会把定位单元从 39 掉到 30、证据从 48 掉到 36，口径变动过大，已回滚，记为已知局限。
4. gold 上的 LLM 表现仍是 0.4597（`examples/eval/eval_pdf_gold/eval_report_llm.json`），background / data_reuse / comparison 三类撑起主要分数，method_extend 与 negative 召回偏低。真实语料上的 0 值与此一致，不矛盾。

**本轮为此修的三处代码**（都影响"能否完整跑通"）：

- `classifier.py` 兜底短引：`quote` 用语境原句并真做 `verify_quote`，不再硬写 `quote_verified=False`。这直接消掉了 run22/run23 唯一残留的"缺 E43"。
- `aggregate.py`：剔除问题证据后就地重排 `E01..E0n`，并让决策记录只写条数和来源、不写旧编号，避免重渲染后又出现断号。
- `orchestrator.py`：demo 语料不实例化 `LLMClient`，`.env` 有 key 时自检不再被 LLM 超时拖死。

**复现命令**：

```
cd D:\homework\自然语言处理\assignment1-citation-agent
$env:PYTHONPATH='src'
& 'C:\Users\10581\AppData\Local\Programs\Python\Python312\python.exe' -m citation_agent.cli run --config configs/chenlu.yaml --corpus manual --out outputs/manual_run24
```

规则基线对照请清空 `LLM_API_KEY` 后重跑，或直接读 `outputs/manual`。

### 21. 修订后 canonical：`outputs/final_check`（2026-12-15）

§20 的 `manual_run24` 已清理，由本节 `outputs/final_check` 取代。

**修了什么**（相对 §20 的代码变更）：

1. **LLM 客户端加磁盘缓存 + 指数退避重试**（`agent/llm.py`）：429/5xx 自动退避，缓存 key = model + prompt 哈希 + 温度，同参数复跑近乎瞬时。
2. **point 级判定 ThreadPool 并发**（`agent/orchestrator.py`）：`max_workers=4`，source 级 identity 保持串行。
3. **is_approx 条件判定**（`fulltext/anchor.py`）：`page<=0 or not section_title` 才标近似，不再恒 True。
4. **data_reuse 提示词强化**（`agent/prompts.py`）：规则 3 补 "evaluate/train on X's dataset" 等显式句式 + 2 正 1 反 few-shot；规则 9 加"不含 evaluate/train/use 动词"前提。
5. **第三次降级调用**（`judgment/classifier.py`）：LLM 两次不过校验后放宽 quote 要求，只校验三维标签。
6. **复核范围修正**（`judgment/review.py` + `prompts.py`）：去掉 `object=data + function=background` 的复核（background 是过滤类不需要确认）；`REVIEW_SYSTEM` 区分类别标准（method_adopt 认"采用方法"、comparison 认"基线对比"等），不再一刀切用 data_reuse 白名单。
7. **参考文献条目单列**（`report/renderer.py` + `agent/stages/aggregate.py`）：`in_bibliography` 标记，不计入正文统计。
8. **短引回查容错**：回查失败先裁到"能回查的最长前缀"再判失败，不再整条剔除。
9. **语境高亮**（`EvidenceItem.context` 字段 + `<mark>` 标签）：报告里短引高亮，读者不用回 PDF 自己找。
10. **evaluate 接磁盘缓存**：同参数复跑从 5 分钟降到 3 秒。

**结果**（与 §20 逐项对比）：

| 指标 | §20 (run24) | §21 (final_check) |
|---|---|---|
| 候选 → 去重 | 77 → 72 | 77 → 72 |
| 全文成功 | 72/72 | 72/72 |
| 定位 | 39 | 39 |
| 支持单元 | 39 | **31**（参考文献条目不算单元） |
| 证据 | 48 | **48**（正文 39 + 参考文献 9） |
| 正向 | 0 | **3**（method_extend 1 + method_adopt 2） |
| data_reuse | 0 | **3** |
| background | 34 | **26** |
| unclear | 5 | **1**（单元级） |
| pdf_corrupt | 0 | 0 |
| quote_failed | 0 | 0 |
| validation | ok | ok |
| macro-F1 (LLM) | 0.4597 | **0.4665** |
| 短引忠实度 | 1.0 | 1.0 |
| 位置近似 | 48/48 | **39/48**（正文有 page+section，参考文献条目无） |

**高影响力结论不变**：Jimmy Lin（ACL Fellow 2024）、Mohit Bansal（AAAI/ACL/IEEE Fellow 2025）个人层面；Qingsong Wen（IEEE Fellow 2027）、Ming Zhou、Yixin Chen（AAAI Fellow 2025）中间作者仅记参与；`chemdfm-07` 仅共同署名（Lu Chen 本人署名）。

**复现命令**：

```
cd D:\homework\自然语言处理\assignment1-citation-agent
$env:PYTHONPATH='src'
python -m citation_agent.cli run --config configs/chenlu.yaml --corpus manual --out outputs/final_check
```

