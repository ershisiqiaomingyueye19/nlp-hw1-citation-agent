# 引用语境标注集（来自已下载 PDF 原文）

- 规模：34 条，覆盖 34 篇被引文献
- context / sentence 均为 PDF 正文抽取文本，逐字照抄未改写；页码是 PDF 物理页
- 规则基线（未接 LLM）在本集 macro-F1 = 0.1333，逐条一致 5/34
- 2026-12-13 复查：G010 / G026 的 sentence 从单句扩到含评价对象与结果的两句（原句以 It 指代、正向措辞在下一句）；G019 改锚到 p.14 真正点名 WebSRC 的实验设置句（原 p.4 概述句未出现 WebSRC）；G030 裁掉跨双栏误拼的右栏残句。所有 category 未改，34 条仍全部逐字回查命中（exact 21 / dehyphen 13）。

## 怎么复核（约 40 分钟）

1. **看哪两栏**：只看 `原文短引`（第 46 行起，与表格同 ID）和 `category`。`object / function / stance` 是导出八类时的中间字段，改 category 时若三维也要改，一并写在备注里。
2. **判什么**：这句话是不是"在评价/使用这篇代表作"，而不是"这句话本身说得对不对"。只有明确采用（method_adopt / method_extend）、复用数据（data_reuse）、复述其正面结果（result_positive）才算正向；并列举例、related work 综述、结果表里当基线 → background / comparison。
3. **改哪里**：直接改 `examples/eval/gold_pdf_contexts.jsonl` 里对应 `id` 的 `category`（可选 `object/function/stance`），`label_basis` 补一句你的理由，`id` 不要动。`meta.json` 是同一批数据的可读版，改不改都不影响评测。
4. **改完怎么验**：`python -m citation_agent.cli evaluate --gold examples/eval/gold_pdf_contexts.jsonl --heuristic --out outputs/eval_pdf_gold`，macro-F1、逐类 P/R/F1 与混淆矩阵会重新生成；与 `examples/eval/eval_pdf_gold/eval_report.json` 对比就知道你的改动让哪几条翻了。
5. **两类容易吵的**：`G030`（把 ChemDFM 当被诊断对象，看着像负向，实为工具性使用）、`G025`（先褒后贬，只截前半句会误判正向）。这两条建议组内三人各自先判、再对答案。

## 逐条清单

| ID | 论文 | 页 | object / function / stance | category | 规则基线 | 判定依据 | 备注 |
|---|---|---|---|---|---|---|---|
| G001 | lgesql_02_av-sql-decomposing-complex-text.pd | p.2 | method / background / neutral | **background** | method_extend（不一致） | 放在 related work 里描述图编码这条技术脉络，未采用、未比较。 |  |
| G002 | lgesql_03_kadp-sql-knowledge-augmented-gener | p.3 | method / background / neutral | **background** | unclear（不一致） | 作为前置工作一笔带过；且“把 schema 存进图数据库”与原论文的 line graph 编码并不一致，属概述性误述。 | 概述不精确，但仍是背景引用 |
| G003 | lgesql_04_a-governed-nl-to-sql.pdf | p.3 | method / background / neutral | **background** | unclear（不一致） | 技术演进叙述中的一个节点，无采用与评价。 |  |
| G004 | lgesql_09_drl-a-deterministic-relational-mid | p.20 | method / background / neutral | **background** | result_positive（不一致） | 枚举式背景引用，与 SmBoP、ShadowGNN 等并列。 |  |
| G005 | lgesql_10_sane-schema-aware-natural-language | p.1 | method / background / neutral | **background** | method_extend（不一致） | 领域发展脉络式背景引用。 |  |
| G006 | lgesql_11_mdb-link-hierarchical-schema-linki | p.2 | method / background / neutral | **background** | method_extend（不一致） | related work 里与 RAT-SQL、S2SQL 并列归为编码器类方案。 |  |
| G007 | lgesql_14_text2ql-multi-target-natural-langu | p.2 | method / background / neutral | **background** | method_adopt（不一致） | 一句技术谱系描述。 |  |
| G008 | lgesql_16_chs-sql-a-text-to.pdf | p.4 | method / background / neutral | **background** | unclear（不一致） | “类似工作包括”，最弱的背景提及。 |  |
| G009 | lgesql_17_a-review-of-schema-representation. | p.1 | method / compare / neutral | **comparison** | unclear（不一致） | 综述把 LGESQL 的公开报告结果并入横向对比，未复现、无褒贬。 | 对比对象是报告数值，不是同一实验 |
| G010 | lgesql_19_generating-sql-queries-in-the.pdf | p.2 | result / use / positive | **result_positive** | unclear（不一致） | “进一步改进”+“Spider 上超过 75%”+“confirming the advantage”连读，是正面引用报告结果。 | 原句只截前半，已并入结果句 |
| G011 | websrc_02_treeagent-structure-aware-memory-a | p.5 | data / use / neutral | **data_reuse** | data_reuse（一致） | 把 WebSRC 的网页与 DOM 记录当作自建数据集的数据来源。 |  |
| G012 | websrc_03_toward-skill-native-llms-skill.pdf | p.4 | data / use / neutral | **data_reuse** | data_reuse（一致） | 把 WebSRC 作为种子数据集构造新基准。 | 语境为表格行 |
| G013 | websrc_04_hierarchical-compression-of-vision | p.18 | data / use / neutral | **data_reuse** | unclear（不一致） | 在基准清单里收录 WebSRC 作为网页理解评测集。 | 语境为表格行 |
| G014 | websrc_06_mage-vl-an-efficient-codec.pdf | p.18 | data / use / neutral | **data_reuse** | background（不一致） | 在结果表中报告 WebSRC-val 指标，即实际使用了该数据集。 | 语境为表格行 |
| G015 | websrc_07_axe-low-cost-cross-domain.pdf | p.4 | data / use / neutral | **data_reuse** | comparison（不一致） | 整张表在 WebSRC 上评测并与他法对比。 |  |
| G016 | websrc_08_traceicl-thread-resolved-demonstra | p.6 | data / use / neutral | **data_reuse** | data_reuse（一致） | 五个评测基准之一，只用到数据。 |  |
| G017 | websrc_11_pix2evidence-a-multimodal-rag-syst | p.2 | data / background / neutral | **background** | method_adopt（不一致） | 介绍该数据集是什么，作为领域背景，未使用。 | 描述对象是数据集 |
| G018 | websrc_15_exbind-a-controlled-diagnostic-ben | p.4 | data / background / neutral | **background** | unclear（不一致） | 同为背景介绍，与 Pix2Struct 并列。 |  |
| G019 | websrc_16_scaling-law-for-multimodal-large.p | p.14 | data / use / neutral | **data_reuse** | data_reuse（一致） | p.14 实验设置把 WebSRC 列入 OCR 类评测基准（与 OCRBench、TextVQA 并列）。 | 原锚点 p.4 概述句未出现 WebSRC，已改锚 |
| G020 | websrc_19_a-multimodal-cross-modal-explainab | p.1 | data / use / neutral | **data_reuse** | comparison（不一致） | 四个评测基准之一。 |  |
| G021 | websrc_20_unitoken-harmonizing-multimodal-un | p.4 | data / use / neutral | **data_reuse** | data_reuse（一致） | 把 WebSRC 数据并入预训练语料。 | 语境为表格行 |
| G022 | chemdfm_01_enhancing-multi-step-chemical-mec | p.6 | method / compare / neutral | **comparison** | method_adopt（不一致） | 作为领域专用基线参加同一张表的横向比较，得分低但未作文字评价。 | 语境为结果表 |
| G023 | chemdfm_03_science-edge-evaluation-see-the.p | p.3 | method / background / neutral | **background** | method_extend（不一致） | 把 ChemDFM 列入科学大模型综述式枚举。 |  |
| G024 | chemdfm_04_matter-to-mechanism-a-benchmark.p | p.5 | method / compare / neutral | **comparison** | method_extend（不一致） | 明确作为领域专用基线纳入评测，属方法对比而非采用。 |  |
| G025 | chemdfm_05_a-dual-mode-large-language.pdf | p.2 | method / background / neutral | **background** | result_positive（不一致） | 先说“展现了越来越强的能力”，紧接着指出其在表面化学场景不适配，属混合态背景，不计正向。 | 先褒后贬，不能只截前半句 |
| G026 | chemdfm_06_chemprompt-a-genetic-algorithm-ba | p.3 | result / use / positive | **result_positive** | method_adopt（不一致） | 复述其“在分子表示、反应解释、实验问答上优于通用 LLM”。 | 原句以 It 指代，已并入前一句 |
| G027 | chemdfm_07_matverse-a-foundation-model-for.p | p.2 | method / background / neutral | **background** | result_positive（不一致） | 按模型类型分类时的举例。 |  |
| G028 | chemdfm_08_fine-tuning-deepseek-ocr-2.pdf | p.2 | method / background / neutral | **background** | negative（不一致） | 与 ChemLLM、BatGPT-Chem 并列举例。 |  |
| G029 | chemdfm_09_scentgen-hierarchical-multimodal- | p.6 | method / compare / neutral | **comparison** | method_extend（不一致） | 作为基线出现在结果表中（该任务上表现很差），无文字评价。 | 语境为结果表 |
| G030 | chemdfm_12_same-molecule-different-knowledge | p.2 | method / compare / neutral | **comparison** | result_positive（不一致） | 把 ChemDFM 当作被诊断对象展示跨标识符绑定失败现象；不是对原方法贡献的批评，故不记 negative。 | 边界案例；已裁掉跨栏残句 |
| G031 | chemdfm_13_m-4olgen-multi-agent-multi.pdf | p.6 | method / extend / positive | **method_extend** | method_adopt（不一致） | 直接以 ChemDFM-v1.5-8B 为基础模型继续训练，并称其在 8B 以内化学生成任务上整体表现最好。 | 全语料中最强的一条正向证据 |
| G032 | chemdfm_15_new-opportunities-for-the-integra | p.10 | method / background / neutral | **background** | method_extend（不一致） | 介绍其构建方式（基于 LLaMA-13B 两阶段训练），属背景。 |  |
| G033 | chemdfm_16_molhop-scaffold-hopping-molecular | p.6 | method / compare / neutral | **comparison** | data_reuse（不一致） | 作为对比模型出现在表格中。 | 语境为表格行 |
| G034 | chemdfm_19_rethinking-molecular-text-represe | p.5 | method / compare / neutral | **comparison** | method_adopt（不一致） | 被列为受评测的领域专用模型之一。 | 语境为表格行 |

## 原文短引（逐条核对用）

**G001**　lgesql_02_av-sql-decomposing-complex-text.pdf　p.2　→ background

> RASAT [33], and LGESQL [4] further refined graph-based schema-question modeling, while CatSQL [11] combined rule-based and neural approaches via a sketchbased framework.

**G002**　lgesql_03_kadp-sql-knowledge-augmented-generation.pdf　p.3　→ background

> SchemaGraphSQL [37] and LGESQL [38] store schemas in a graph database and retrieve relevant sub-schemas from it.

**G003**　lgesql_04_a-governed-nl-to-sql.pdf　p.3　→ background

> Additional advances such as Semi-autoregressive Bottom-up Semantic Parsing (SmBoP) and Line Graph Enhanced Text-to-SQL (LGESQL) reinforced the importance of compositional parsing and richer schema encoding [17,18].

**G004**　lgesql_09_drl-a-deterministic-relational-middleware.pdf　p.20　→ background

> A substantial literature reduces hallucination via constrained decoding, grammar-based generation, or explicit schema-question graph encoders: IRNet [10] and RAT-SQL [23] introduced relation-aware schema encoding; global reasoning over database structure [2] and editing-based generation for context-dependent questions [31] extended schema linking to conversational settings; TranX [26] generalized transition-based abstract-syntaxtree decoding across semantic parsing tasks; BRIDGE [18] and IGSQL [3] further integrate textual and tabular representations, the latter specifically for multi-turn context-dependent generation; LGESQL [4], SmBoP [21], ShadowGNN [6], S2SQL [11], and RESDSQL [16] refine graph encoders and ranking/decoding strategies for higher Spider-class accuracy; PICARD [22] constrains decoding to grammatically valid SQL via incremental parsing; UnifiedSKG [25] unifies structured-knowledgegrounding tasks (including text-to-SQL) under a single text-to-text interface.

**G005**　lgesql_10_sane-schema-aware-natural-language.pdf　p.1　→ background

> Text-to-SQL research has evolved from early neural parsers such as Seq2SQL [21] and SQLNet [17] to schema-aware and graph-based models like RATSQL [16], PICARD [13], and LGESQL [3].

**G006**　lgesql_11_mdb-link-hierarchical-schema-linking.pdf　p.2　→ background

> Encoder-based parsers, including RAT-SQL (Wang et al., 2020), LGESQL (Cao et al., 2021), and S2SQL (Hui et al., 2022), model question–schema relations through relational or graph-based representations.

**G007**　lgesql_14_text2ql-multi-target-natural-language.pdf　p.2　→ background

> ShadowGNN [10] and LGESQL [11] advanced schema linking via graph neural networks.

**G008**　lgesql_16_chs-sql-a-text-to.pdf　p.4　→ background

> Similar works include LGESQL[2] and SADGA[1] .

**G009**　lgesql_17_a-review-of-schema-representation.pdf　p.1　→ comparison

> This paper compares the publicly reported results of representative methods, including RESDSQL, CHESS, RSL-SQL, CodeS, DAIL-SQL, and MAC-SQL, as well as RAT-SQL, SDSQL, and LGESQL, and points out that schema compression is not simple text deletion.

**G010**　lgesql_19_generating-sql-queries-in-the.pdf　p.2　→ result_positive

> LGESQL and SADGA [6] further improve this approach by applying graph neural networks to model structural relationships between questions and schemas. This approach enables more precise understanding of complex relational structures, and both models achieve accuracy above 75% on the Spider dataset, confirming the advantage of this approach over sequential architectures.

**G011**　websrc_02_treeagent-structure-aware-memory-agent.pdf　p.5　→ data_reuse

> The HTML data include web pages and DOM records from sources such as WebSRC, while the 5

**G012**　websrc_03_toward-skill-native-llms-skill.pdf　p.4　→ data_reuse

> Toward Skill-Native LLMs: Skill Entropy for Benchmarking and Training Long-Horizon Reasoning Domain Seed Dataset Verifiable # Skills Example Skills Math OpenR1-Math [20] ✓ 186 Geometric Proofs, Trigonometric Functions Science MMLU-Pro [51] ✓ 137 Statistical Modeling, Financial Mathematics Coding LiveCodeBench [21] ✓ 46 Graph Theory, String Manipulation Logic ZebraLogicBench [32], ✓ 14 Constraint Satisfaction, Deductive Reasoning Guru-RL-92k [9] Information WikiTable [37], ✓ 92 Table Data Analysis, Information Retrieval Extraction WebSRC [8] Planning NaturalPlan [69] ✓ 34 Activity Scheduling, Travel Itinerary Planning Creative Writing — × 12 Brainstorming, Storytelling Context Retrieval — × 12 Context Recall, Entity Tracking Instruction Following — × 25 Include Keywords, JSON Format Table 1 | Skill2-Bench includes 9 Domains with 558 labeled skills in total.

**G013**　websrc_04_hierarchical-compression-of-vision-language.pdf　p.18　→ data_reuse

> fCOCOg (Mao et al., 2016; Yu et al., 2016) BLEU (region caption) 5,023 Spatial Reasoning CV-Bench (Tong et al., 2024) Exact match 2,638 SPARBench (Zhang et al., 2025a) MRA 2,842 Image Understanding SEEDBench (Li et al., 2023a) MCQ exact match 14,233 RealWorldQA (xAI, 2024) Exact match 765 LLaVA-W (Liu et al., 2023) GPT 60 Image Captioning COCO-Cap (Chen et al., 2015) BLEU 5,000 NoCaps (Agrawal et al., 2019) BLEU 4,500 TextCaps (Sidorov et al., 2020) BLEU 3,166 Hallucination Detection POPE (Li et al., 2023b) Accuracy 9,000 HallusionBench (Guan et al., 2024) aAcc 951 AMBER (Wang et al., 2023) Cover 1,004 Commonsense OK-VQA (Marino et al., 2019) Exact match 5,046 Multi-Turn/Multilingual MMT-Bench (Ying et al., 2024) MCQ exact match 3,127 MIA-Bench (Qian et al., 2025) GPT 400 Web/UI Understanding ScreenSpot (Cheng et al., 2024) Centre accuracy 1,272 VisualWebBench (Liu et al., 2024a) F1 314 WebSRC (Chen et al., 2021) SQuAD F1 52,826 Object Recognition ERQA (Team et al., 2025a) Exact match 400 Instruction Following LLaVA-Bench-COCO (Liu et al., 2023) GPT 90 18

**G014**　websrc_06_mage-vl-an-efficient-codec.pdf　p.18　→ data_reuse

> Benchmark Mage-VL-4B Qwen3-VL-4B [5] Phi-4-MM-5.6B [21] Phi-4-R-V-15B [22] Document understanding DocVQA-val [126] 95.14 94.69 92.79 76.20 InfoVQA-val [127] 80.33 79.50 71.84 55.41 AI2D w/ Mask [128] 83.16 81.54 81.83 82.87 AI2D w/o Mask [128] 91.87 92.20 91.35 93.81 ChartQA [129] 84.88 83.96 83.76 83.40 OCRBench [130] 81.80 81.60 81.70 73.90 CC-OCR Doc [131] 32.25 39.69 4.99 17.65 MultiDocVQA-val [132] 87.46 87.21 46.84 58.35 DUDE [133] 46.44 50.98 3.78 34.34 WebSRC-val [134] 92.80 95.40 71.30 76.60 ChartQAPro [135] 32.57 26.79 0.13 25.38 TextVQA-val [136] 77.28 80.55 39.93 76.06 CharXiv-Description [137] 75.85 74.40 18.65 75.98 CharXiv-Reason [137] 35.20 26.10 0.10 36.10 General VQA MMBench-EN-dev [138] 84.02 83.25 65.81 84.19 MMBench-CN-dev [138] 82.04 80.58 75.17 79.47 RealWorldQA [139] 70.46 70.85 60.65 70.72 MMStar [140] 67.32 62.04 61.24 59.63 MME-Perception [141] 1709.54 1703.50 1409.66 1590.21 SeedBench (All) [142] 76.78 75.65 68.28 73.70 SeedBench-Image [142] 79.32 78.87 74.48 77.97 SeedBench2-Plus [143] 69.21 69.65 68.38 69.48 MMT-val [144] 64.47 66.52 59.19 64.89 CV-Bench [10] 87.79 85.37 57.09 81.31 MME-RealWorld [145] 66.52 63.20 32.45 57.80 MME-RealWorld-CN [145] 61.33 63.09 21.19 46.07 Spatial intelligence CV-Bench-2D [146] 82.13 81.00 56.12 80.11 CV-Bench-3D [146] 94.75 92.30 56.92 82.50 BLINK [147] 65.11 65.10 35.24 57.80 Emb

**G015**　websrc_07_axe-low-cost-cross-domain.pdf　p.4　→ data_reuse

> Table 1: Performance Comparison on WebSRC Dataset, *all methods are using Large variants of their methods if many variants of same method exist.

**G016**　websrc_08_traceicl-thread-resolved-demonstration-curation.pdf　p.6　→ data_reuse

> We evaluate on five vision–language benchmarks spanning VQA, captioning, and classification: VQAv2 (Goyal et al., 2017), VizWiz-VQA (Gurari et al., 2018), Flickr30K Entities (CIDEr) (Plummer et al., 2015), Hateful Memes (AUC) (Kiela et al., 2020), and WebSRC (Chen et al., 2021); zero-shot generalization uses ScienceQA-IMG (Lu et al., 2022).

**G017**　websrc_11_pix2evidence-a-multimodal-rag-system.pdf　p.2　→ background

> WebSRC pairs page screenshots with HTML and questions that require structural understanding (Chen et al., 2021).

**G018**　websrc_15_exbind-a-controlled-diagnostic-benchmark.pdf　p.4　→ background

> WebSRC evaluates structural reading comprehension using webpages with screenshots, HTML, and metadata, while Pix2Struct exploits the alignment between webpage screenshots and HTML as a general pretraining signal for visually situated language (Chen et al., 2021; Lee et al., 2023).

**G019**　websrc_16_scaling-law-for-multimodal-large.pdf　p.14　→ data_reuse

> Optical Character Recognition (OCR) Tasks: This includes OCRBench (Liu et al., 2023c), TextVQA (Singh et al., 2019), and WebSRC (Chen et al., 2021), focusing on extracting text information and reasoning over textual content.

**G020**　websrc_19_a-multimodal-cross-modal-explainable.pdf　p.1　→ data_reuse

> Evaluation on four benchmarks (MMTabQA, WebSRC, ChartQA, MIMIC-CXR-VQA) shows that MXRAG achieves state-of-the-art. +21.4% points (p.p.) exact match accuracy, − 38.6% relative reduction in hallucination rate (− 12.1 p.p. absolute) versus the best multimodal RAG baseline, and 89.4% modality coherence score.

**G021**　websrc_20_unitoken-harmonizing-multimodal-understanding-an.pdf　p.4　→ data_reuse

> Caption ShareGPT4V(200K) [9], SA1B-DenseCap(100K) [12] GeneralQA LLaVA-1.6(1.5M) [35], M3IT(920K) [31], ALLaVA(1.35M) [6] Doc/Chart/Math ChartQA(390K) [46], UReader(1.1M) [60], ScigraphQA(296K) [32], Geo170K(118K) [18] OCR TextOCR(25K) [51], PDFA(3M) [1], SynthDoG(800K) [28], WebSRC(100K) [10] Image Gen.

**G022**　chemdfm_01_enhancing-multi-step-chemical-mechanism.pdf　p.6　→ comparison

> Method ChemMechQA↑ oMe-Gold↑ Validity (%) MPA (%) I-hit (%) PA (%) Validity (%) MPA (%) I-hit (%) PA (%) General LLMs for mechanism reasoning GPT-5.2 [28] 70.3±0.09 10.0±0.09 8.1±0.51 5.0±0.22 90.1 23.1 29.1 23.6 GPT-5.2 + Few-shot [33] 78.9±0.85 13.1±0.27 13.0±0.00 0.0±0.35 90.6 17.8 11.3 18.3 Gemini-3.1-Pro [31] 90.1±0.30 52.2±0.20 7.3±0.31 10.0±0.27 90.5 57.8 37.9 34.9 DeepSeek-V4-Pro [8] 95.0±0.24 48.0±0.30 12.9±1.01 5.0±0.40 87.6 45.3 25.0 22.5 Llama-3.1-8B [10] 40.0±0.77 0.0±0.00 0.81±0.00 0.0±0.00 73.5 12.6 3.3 2.7 Qwen2.5-7B [16] 55.5±0.50 1.0±0.00 1.0±0.22 0.0±0.00 58.4 14.9 4.7 3.2 ChemDFM [37] 44.2 0.0 0.0 0.0 17.4 0.0 0.0 0.0 Mechanistic models for multi-step mechanism prediction Reactron [5] 93.0 68.6 29.3 11.8 91.8 8.6 33.6 5.2 Graph2SMILES [18] 96.7 61.9 37.6 33.5 93.9 7.0 28.3 5.2 FlowER [17] 100.0 51.8 31.4 27.2 – – – – Graph-aligned framework GRMP∗ (w/o general LLMs) 92.1 48.3 50.3 36.9 83.4 53.6 61.3 41.8 GRMP (Gemini-3.1-Pro) 93.9 67.8 64.3 48.1 89.3 73.8 63.6 57.9 its PA falls to 11.2% on Hard reactions.

**G023**　chemdfm_03_science-edge-evaluation-see-the.pdf　p.3　→ background

> Representative examples include general scientific and biomedical models such as Galactica [40], BioGPT [41], BioMedLM [42], GatorTronGPT [43], Med-PaLM [44], and Meditron [45]; chemistry-, molecule-, andmaterials-orientedmodelsorinstructionresourcessuchasChemLLM[46], ChemDFM[47], MolInstructions [48], LlaSMol [49], HoneyBee [50], and MatterChat [51]; and multimodal biomedical or scientific models such as LLaVA-Med [52], Med-PaLM M [53], BioMedGPT [54], Intern-S2 [55], Intern-S2 Preview-35B [56], Intern-S2 Preview-397B [57], and Intern-S1 Pro [58].

**G024**　chemdfm_04_matter-to-mechanism-a-benchmark.pdf　p.5　→ comparison

> We evaluate ChemDFM-8B as a domain-specialized baseline [Zhao et al., 2025]; GEMINIWEAK and GEMINI-DIRECT as direct-generation baselines with weaker and stronger prompting; GEMINI-RETRIEVAL as a retrieval-augmented variant; OPEN CO-SCIENTIST as an open LangGraph implementation of a Google co-scientist-style workflow inspired by [Gottweis et al., 2025]; and AI-RESEARCHER [Tang et al., 2025] as a general scientific-agent baseline.

**G025**　chemdfm_05_a-dual-mode-large-language.pdf　p.2　→ background

> time, recent language models and domain-adapted foundation models have demonstrated strong capabilities in adjacent areas.24–29 For example, SciBERT and ChemBERT have improved scientic text understanding and chemical language modeling,30,31 while CrystaLLM and MOFTransformer have shown the potential of domain-specialized architectures for crystal structure modeling and materials property prediction.32,33 Chemistry-oriented assistants such as Chemma and ChemDFM further illustrate the growing ability of large language models to support synthesis planning and chemical reasoning.34,35 However, these models are generally developed for broader scientic language understanding, molecular property prediction, bulk-material modeling, or conventional solution-phase chemistry, and thus do not adequately reect the distinctive experimental logic and knowledge organization of surface chemistry and on-surface reactions.36–43 As a result, the continued lack of suﬃciently structured and domainspecic data remains a central obstacle to the development of robust machine-learning frameworks for reaction prediction and experimental condition optimization in surface chemistry.

**G026**　chemdfm_06_chemprompt-a-genetic-algorithm-based.pdf　p.3　→ result_positive

> For instance, ChemDFM, proposed by [34], was pre-trained on large-scale data collected from chemical literature and textbooks, followed by instruction tuning. It demonstrated performance surpassing that of general LLMs in tasks such as molecular representation, reaction interpretation, and experimental question-answering.

**G027**　chemdfm_07_matverse-a-foundation-model-for.pdf　p.2　→ background

> For example, chemistry-oriented LLMs such as ChemDFM, ChemDFM-X, and ChemLLM concentrate on molecular strings, reactions, and chemical text (Zhao et al., 2024, 2025; Zhang et al., 2024), while chemistry-focused VLMs such as ChemVLM emphasize molecular recognition and chemical reasoning over molecular imagery (Li et al., 2025).

**G028**　chemdfm_08_fine-tuning-deepseek-ocr-2.pdf　p.2　→ background

> This success inspired chemistry-specific fine-tuned models—such as ChemLLM (Zhang et al., 2024), ChemDFM (Zhao et al., 2025), and BatGPT-Chem (Yang et al., 2025)—which adapt robust pretrained backbones to specialized chemical corpora.

**G029**　chemdfm_09_scentgen-hierarchical-multimodal-olfactory-seman.pdf　p.6　→ comparison

> Method Text Semantic Level Odor Label Level BLEU↑ METEOR↑ ROUGE↑ BERTScore-F1↑ FCM↑ F1↑ GLM-5.1 5.710 0.204 0.234 0.738 0.527 0.535 Qwen-8B 0.189 0.069 0.126 0.695 0.432 0.477 Qwen-3.6 4.520 0.181 0.242 0.745 0.558 0.558 DeepSeek-V4 3.730 0.175 0.247 0.751 0.549 0.564 Gemini-3.1 1.480 0.184 0.220 0.744 0.538 0.549 Claude-Opus 2.390 0.202 0.240 0.747 0.587 0.571 GPT-4.1 0.991 0.157 0.210 0.734 0.509 0.522 GPT-5.5 5.416 0.201 0.281 0.755 0.572 0.575 ChemDFM 0.073 0.077 0.127 0.636 0.099 0.113 SFT 14.200 0.330 0.320 0.768 0.549 0.542 Ours 15.500 0.351 0.353 0.776 0.605 0.616 and highly imbalanced, we first adopt the Asymmetric Loss (ASL) LASL [47] to supervise multi-label odor prediction, which assigns different focusing mechanisms to positive and negative samples and has been shown to be effective for highly imbalanced multi-label classification tasks [48], [49].

**G030**　chemdfm_12_same-molecule-different-knowledge-cross.pdf　p.2　→ comparison

> Representative results are shown for ChemDFM-v2.0-14B (Zhao et al., 2025).

**G031**　chemdfm_13_m-4olgen-multi-agent-multi.pdf　p.6　→ method_extend

> For the Stage II training, we select ChemDFM-v1.5-8B (Zhao et al., 2025) as the base model, which achieves overall great performance among chemical generation tasks among models within 8B.

**G032**　chemdfm_15_new-opportunities-for-the-integration.pdf　p.10　→ background

> For instance, Chen et al. developed the Chemical Dialogue Foundation Model (ChemDFM) [117, 118].

**G033**　chemdfm_16_molhop-scaffold-hopping-molecular-design.pdf　p.6　→ comparison

> (a) Drug dataset Model Joint@H1 ↑ Tanimoto ↓ MCS ↓ COPY 0 1.000 1.000 ChemLLM-7B 0.005 1.000 1.000 Qwen3.5-2B 0.02 1.000 1.000 Llama-8B 0.04 0.135 0.727 Llama-70B 0.05 0.430 0.946 ChemDFM-v2-14B 0.055 1.000 1.000 Qwen3.5-4B 0.055 0.467 1.000 phi-4 0.07 0.191 0.833 Qwen3.5-9B 0.075 0.227 1.000 Qwen3.5-27B 0.11 0.405 1.000 DeepSeek-Flash-v4.1 0.155 0.381 0.966 Gemma4-31B 0.195 0.194 0.867 MolHop-2B (Ours) 0.285 0.108 0.632 Grok-4.6 0.41 0.292 0.913 GenMol 0.415 0.103 0.889 Gemini-3.1-Pro 0.435 0.291 0.938 MolHop-4B (Ours) 0.480 0.107 0.633 GPT-5.6-Sol 0.495 0.178 0.833 Claude-5-Opus 0.535 0.200 0.882 MolHop-9B (Ours) 0.555 0.123 0.660 (b) Commercial dataset Model Joint@H1 ↑ Tanimoto ↓ MCS ↓ COPY 0 1.000 1.000 ChemLLM-7B 0 1.000 1.000 Qwen3.5-2B 0.025 1.000 1.000 Llama-8B 0.045 0.131 0.641 ChemDFM-v2-14B 0.05 1.000 1.000 Qwen3.5-4B 0.06 0.572 1.000 Llama-70B 0.06 0.450 0.900 phi-4 0.095 0.186 0.818 Qwen3.5-9B 0.13 0.343 0.943 Qwen3.5-27B 0.165 0.468 0.964 DeepSeek-Flash-v4.1 0.175 0.357 0.885 Gemma4-31B 0.225 0.244 0.778 MolHop-2B (Ours) 0.335 0.096 0.578 Grok-4.6 0.

**G034**　chemdfm_19_rethinking-molecular-text-representations-for.pdf　p.5　→ comparison

> Family #Param Model R Qwen3 4B Qwen3-4B ✓ Qwen3-4B ✗ 30B Qwen3-30B-A3B ✓ Qwen3-30B-A3B ✗ Phi-4 14B Phi-4 ✓ Phi-4-Reasoning ✓ Phi-4-Reasoning-Plus ✓ OLMo 32B OLMo-3.1-32B-Instruct ✗ OLMo-3.1-32B-Think ✓ Specialized 14B ChemDFM-v2.0-14B ✗ ChemDFM-R-14B ✓ 24B Ether0 ✓ Base models of 14B Qwen2.5-14B ✗ specialized 24B Mistral-Small-24B ✓ Closed frontier Unknown GPT-5.4-Mini ✓ Claude-Haiku-4.5 ✓ Table 4: All LLMs evaluated across five model families.
