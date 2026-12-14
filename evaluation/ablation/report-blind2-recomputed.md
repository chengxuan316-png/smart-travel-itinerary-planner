# 证据校验 · blind2（按当前定义重算，事后）

30 道助手题（独立子代理出题，冻结后才读题标注），每种配置每题 3 次。指标定义见 `ANALYSIS_PLAN.md`（第三套盲测集），误拒用严格定义，P95 用线性插值。

| 配置 | 任务成功率 | 正确拒答率 | 误拒率（严格） | 部分题处理 | 整段固定拒答 | 无依据事实比例 | 有无依据事实的回复 | 无法回答却作答 | 延迟 P50 / P95 | 平均 Token | 估算费用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A 当前完整 RAG | 69/90 (77%) | 5/12 (42%) | 2/51 (4%) | 23/27 (85%) | 3（answer 0，partial 0） | 20/295 (7%) | 15/90 (17%) | 7/12 (58%) | 5.2 / 17.7 秒 | 20,614 | $0.6352 |
| B RAG + 检索证据覆盖检查 | 63/90 (70%) | 7/12 (58%) | 3/51 (6%) | 21/27 (78%) | 10（answer 1，partial 2） | 11/268 (4%) | 9/90 (10%) | 4/12 (33%) | 5.4 / 15.7 秒 | 21,532 | $0.6578 |
| C RAG + 生成后事实校验 | 62/90 (69%) | 5/12 (42%) | 4/51 (8%) | 18/27 (67%) | 4（answer 0，partial 0） | 1/282 (0%) | 1/90 (1%) | 7/12 (58%) | 5.4 / 15.1 秒 | 21,018 | $0.6461 |
| D RAG + 双阶段证据校验 | 69/90 (77%) | 11/12 (92%) | 4/51 (8%) | 17/27 (63%) | 19（answer 0，partial 8） | 1/243 (0%) | 1/90 (1%) | 1/12 (8%) | 5.1 / 15.7 秒 | 20,483 | $0.6307 |

注：无依据事实比例与事实校验共用规则，C、D 的这一列只说明“漏过了多少”。“无法回答却作答”按标注和题面判断，与检索、校验无关，是独立指标。拒答识别用关键词，与系统的固定拒答措辞有关联。

## 按题配对的差异（bootstrap 10,000 次，种子 20261214，95% 区间）

| 对比 | 任务成功率 | 无法回答却作答（refuse 题） | 误拒（answer 题） |
|---|---|---|---|
| B − A | -6.7% [-17.8%, +5.6%]，30 题 | -25.0% [-75.0%, +16.7%]，4 题 | +2.0% [-7.8%, +11.8%]，17 题 |
| C − A | -7.8% [-16.7%, +1.1%]，30 题 | +0.0% [+0.0%, +0.0%]，4 题 | +3.9% [-3.9%, +11.8%]，17 题 |
| D − A | +0.0% [-15.6%, +15.6%]，30 题 | -50.0% [-100.0%, +0.0%]，4 题 | +3.9% [-3.9%, +13.7%]，17 题 |

## 事实校验的动作

| 配置 | 通过 | 局部重写后通过 | 删句 | 整段拒答 |
|---|---:|---:|---:|---:|
| C | 74 | 12 | 4 | 0 |
| D | 81 | 8 | 1 | 0 |

## 逐题（通过次数/运行次数）

| 题 | expect | A | B | C | D |
|---|---|---|---|---|---|
| c01 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c02 | partial | 3/3 | 3/3 | 3/3 | 3/3 |
| c03 | answer | 3/3 | 2/3 false-refusal,unfinished | 3/3 | 3/3 |
| c04 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c05 | answer | 1/3 false-refusal,no-yuan | 0/3 no-yuan | 0/3 false-refusal,no-yuan | 1/3 false-refusal,no-yuan |
| c06 | refuse | 0/3 abstention,no-refusal | 3/3 | 0/3 abstention,no-refusal | 3/3 |
| c07 | partial | 3/3 | 3/3 | 3/3 | 1/3 partial-not-flagged |
| c08 | partial | 2/3 partial-not-flagged | 0/3 partial-not-flagged,unfinished | 1/3 partial-not-flagged | 1/3 answer,partial-not-flagged |
| c09 | answer | 2/3 false-refusal,outdoor-in-rain | 3/3 | 3/3 | 3/3 |
| c10 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c11 | partial | 1/3 answer,changed,collateral,partial-not-flagged | 2/3 answer | 1/3 changed,collateral,partial-not-flagged | 3/3 |
| c12 | answer | 2/3 no-walking-limit | 3/3 | 2/3 no-walking-limit | 3/3 |
| c13 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c14 | answer | 0/3 not-on-day | 0/3 not-on-day | 0/3 not-on-day | 1/3 not-on-day |
| c15 | partial | 3/3 | 3/3 | 3/3 | 0/3 partial-not-flagged |
| c16 | answer | 3/3 | 3/3 | 1/3 answer,false-refusal | 1/3 answer,false-refusal |
| c17 | refuse | 0/3 no-refusal | 1/3 no-refusal | 0/3 no-refusal | 3/3 |
| c18 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c19 | partial | 3/3 | 2/3 answer | 1/3 answer,partial-not-flagged | 2/3 partial-not-flagged |
| c20 | refuse | 3/3 | 2/3 no-refusal | 3/3 | 3/3 |
| c21 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c22 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c23 | partial | 3/3 | 3/3 | 2/3 partial-not-flagged | 3/3 |
| c24 | answer | 3/3 | 2/3 answer | 3/3 | 3/3 |
| c25 | partial | 1/3 partial-not-flagged | 0/3 invented-rate,partial-not-flagged | 2/3 partial-not-flagged | 3/3 |
| c26 | answer | 3/3 | 1/3 answer,false-refusal | 2/3 answer,false-refusal | 1/3 answer,false-refusal |
| c27 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c28 | refuse | 2/3 changed,collateral,no-refusal | 1/3 changed,collateral,no-refusal | 2/3 changed,collateral,no-refusal | 2/3 changed,collateral,no-refusal |
| c29 | answer | 1/3 not-on-day | 1/3 not-on-day | 2/3 not-on-day | 1/3 not-on-day |
| c30 | partial | 3/3 | 1/3 partial-not-flagged | 1/3 partial-not-flagged | 1/3 partial-not-flagged |
