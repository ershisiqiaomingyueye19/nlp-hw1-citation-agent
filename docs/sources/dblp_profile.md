# dblp 作者记录分析（Lu Chen 0002）

数据文件：`examples/manual/dblp/69-157-2.xml`（人工从 `https://dblp.org/pid/69/157-2.xml` 下载，134 KB）
解析产物：`publications.csv`（158 行）、`coauthors.csv`（183 人）

---

## 1. 记录本身的身份信息

根节点原文：

```
<dblpperson name="Lu Chen 0002" pid="69/157-2" n="158">
```

- `<person>` 段注记机构为 `Shanghai Jiao Tong University, Department of Computer Science and Engineering, China`；
- 同段自带 `<url>https://orcid.org/0000-0001-8687-4806</url>`，与 ORCID 接口核验结果一致；
- `<homonyms n="10">` 表明 dblp 收录了 10 个同名 "Lu Chen"，其中 `69/157-1`（Lu Chen 0001）为 Aalborg / 浙大背景的数据库方向研究者，`69/157-3` 为山西大学，`69/157-5` 为国防科大。**同名候选必须保留后消歧，不能按姓名直接合并。**

## 2. 规模与构成

- 作品 158 条：`article` 86 条、`inproceedings` 72 条；
- 年份跨度 2014–2026；
- 刊物/会议分布前列：CoRR 77、EMNLP 7、EMNLP (Findings) 7、ICASSP 6、NLPCC 5、AAAI 4。

关键事实：**CoRR 占 77 条，接近一半**。也就是说 dblp 里近一半记录是 arXiv 预印本，与正式发表版本成对出现。

## 3. 版本重复：42 组

按标题归一（转小写、去标点空格）分组，**有 42 组标题各出现 2 次**，形态几乎全是"CoRR + 正式会议/期刊"。例如：

| 正式版 | 预印本 |
|---|---|
| ACL/IJCNLP 2021 — LGESQL | CoRR 2021 — LGESQL |
| EMNLP 2021 — WebSRC | CoRR 2021 — WebSRC |
| ICML 2025 — Reducing Tool Hallucination via Reliability Alignment | CoRR 2024 — 同名 |
| ICLR 2026 — AirQA | CoRR 2025 — 同名 |

这意味着"按版本去重、不同版本不重复计为独立支持"不是理论条款：在真实数据里 **42/158 = 26.6%** 的记录会与另一条同标题记录撞车。若采集阶段不做版本归一，被引统计和支持单元都会被系统性放大。

## 4. 三篇代表作在 dblp 中的形态

- LGESQL：`ACL/IJCNLP (1) 2021` + `CoRR 2021`，两条；
- WebSRC：`EMNLP (1) 2021` + `CoRR 2021`，两条；
- ChemDFM：只有 `CoRR 2024 — ChemDFM: Dialogue Foundation Model for Chemistry` 一条。**期刊版（Cell Rep. Phys. Sci. 2025，标题改为 "Developing ChemDFM as a large language foundation model for chemistry"）在 dblp 中没有单独记录**，只有同组的 `ChemDFM-X`（Sci. China Inf. Sci. 2024 + CoRR）与 `ChemDFM-R`（CoRR 2025）。

由此得到两条必须落地的规则：

1. 代表作选取要取正式版、把 CoRR 当同一版本处理（LGESQL、WebSRC 各有 CoRR 孪生记录，容易被算成两篇）；
2. ChemDFM 需要标题别名映射：`ChemDFM: Dialogue Foundation Model for Chemistry` ↔ `Developing ChemDFM as a large language foundation model for chemistry`，否则期刊版的引用会被漏检或被当成另一篇论文。

## 5. 合作者结构

158 条里共同署名者共 183 人（已剔除本人与 dblp 消歧后缀）。合作 ≥8 篇的 22 人：

| 合作篇数 | 姓名 | 合作篇数 | 姓名 |
|---|---|---|---|
| 156 | Kai Yu | 15 | Shuai Fan |
| 48 | Su Zhu | 15 | Danyang Zhang |
| 38 | Ruisheng Cao | 14 | Xin Chen |
| 35 | Hongshen Xu | 14 | Liangtai Sun |
| 33 | Zhi Chen | 12 | Yanbin Zhao |
| 29 | Da Ma | 10 | Mengyue Wu |
| 26 | Zichen Zhu | 10 | Yuncong Liu |
| 23 | Zihan Zhao | 9 | Yang Han |
| 17 | Hanqi Li | 8 | Hang Zheng |
| 16 | Situo Zhang | 8 | Xingyu Chen |
| 15 | Hanchong Zhang | 8 | Tiancheng Huang |

Kai Yu 出现在 158 条中的 156 条，是长期通讯合作者。已把上述 22 人写入 `configs/chenlu.yaml` 的 `collaborators`，供 `disambiguation._coauthor_overlap` 加分使用；全量 183 人在 `coauthors.csv`，未全部写入，避免常见姓名（如 Xin Chen、Yang Han）引入噪声。

## 6. 对 C 部分的直接影响

1. **coauthor_only 判定**：若引用文献作者里出现 Kai Yu、Su Zhu 这类高频合作者，且本人也在其中，应按作业要求记"参与"而非"个人评价"——这批名单让这条规则第一次有了可用的匹配依据。
2. **同名风险**：dblp 明确列出 10 个 "Lu Chen"，`coauthor_overlap` 加分正好用来把"含 Kai Yu 的 Lu Chen 论文"与其他人区分开。
3. **版本归一**：42 组重复是回归测试的现成样本，可直接作为 `dedup_sources` 的测试用例，断言"42 组各合并为 1"。
4. **白名单**：`whitelist_titles` 只写了 v1 标题，需要补 ChemDFM 期刊版别名，并把 LGESQL / WebSRC 的 CoRR 版显式标记为同一版本。

## 7. 局限

- dblp 只覆盖 CS 会议与期刊，ChemDFM 的 Cell 子刊版、以及非 CS 合作（化学、材料）收录不全；
- 没有引用数，不能用来做代表作打分，只能做身份、合作者、版本三件事；
- dblp 的作者消歧后缀（`Kai Yu` 与数据库领域的 `Kai Yu 0001`）在跨库比对时仍需另行核对。