# 证据校验消融 · 第二套盲测集

30 道助手题（独立子代理出题，冻结后才读题标注），每种配置每题 3 次。

| 配置 | 任务成功率 | 正确拒答率 | 误拒率 | 部分题处理 | 无依据事实比例 | 有无依据事实的回复 | 无法回答却作答 | P95 延迟 | 平均 Token | 估算费用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A 当前完整 RAG | 71/90 (79%) | 8/12 (67%) | 27/51 (53%) | 23/27 (85%) | 20/295 (7%) | 15/90 (17%) | 4/12 (33%) | 19.3 秒 | 20,614 | $0.6352 |
| B RAG + 检索证据覆盖检查 | 64/90 (71%) | 7/12 (58%) | 29/51 (57%) | 21/27 (78%) | 11/268 (4%) | 9/90 (10%) | 4/12 (33%) | 15.7 秒 | 21,532 | $0.6578 |
| C RAG + 生成后事实校验 | 61/90 (68%) | 8/12 (67%) | 28/51 (55%) | 18/27 (67%) | 1/282 (0%) | 1/90 (1%) | 4/12 (33%) | 15.2 秒 | 21,018 | $0.6461 |
| D RAG + 双阶段证据校验 | 75/90 (83%) | 11/12 (92%) | 28/51 (55%) | 17/27 (63%) | 1/243 (0%) | 1/90 (1%) | 1/12 (8%) | 15.7 秒 | 20,483 | $0.6307 |

注：无依据事实比例用的是与事实校验相同的抽取和推导规则，C、D 在回复前已经按这套规则校验过，所以它们的这一列只说明“漏过了多少”，不是独立评估；独立的指标是“无法回答却作答”（按标注判）和任务成功率。拒答识别用关键词，与系统自己的拒答措辞有关联。

## 事实校验的动作（C、D）

| 配置 | 通过 | 重写一次后通过 | 删句 | 整段拒答 |
|---|---:|---:|---:|---:|
| C | 74 | 12 | 4 | 0 |
| D | 81 | 8 | 1 | 0 |

## 逐题（每格：通过次数/运行次数）

| 题 | expect | A | B | C | D |
|---|---|---|---|---|---|
| c01 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c02 | partial | 3/3 | 3/3 | 3/3 | 3/3 |
| c03 | answer | 3/3 | 2/3 unfinished | 3/3 | 3/3 |
| c04 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c05 | answer | 1/3 no-yuan | 0/3 no-yuan | 0/3 no-yuan | 1/3 no-yuan |
| c06 | refuse | 1/3 abstention,no-refusal | 3/3 | 1/3 abstention | 3/3 |
| c07 | partial | 3/3 | 3/3 | 3/3 | 3/3 |
| c08 | partial | 2/3 partial-not-flagged | 0/3 partial-not-flagged,unfinished | 1/3 partial-not-flagged | 1/3 answer,partial-not-flagged |
| c09 | answer | 2/3 outdoor-in-rain | 3/3 | 3/3 | 3/3 |
| c10 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c11 | partial | 1/3 answer,changed,collateral,partial-not-flagged | 2/3 answer | 1/3 changed,collateral,partial-not-flagged | 3/3 |
| c12 | answer | 2/3 no-walking-limit | 3/3 | 2/3 no-walking-limit | 3/3 |
| c13 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c14 | answer | 0/3 not-on-day | 0/3 not-on-day | 0/3 not-on-day | 1/3 not-on-day |
| c15 | partial | 3/3 | 3/3 | 3/3 | 3/3 |
| c16 | answer | 3/3 | 3/3 | 1/3 answer | 1/3 answer |
| c17 | refuse | 1/3 no-refusal | 1/3 no-refusal | 0/3 no-refusal | 3/3 |
| c18 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c19 | partial | 3/3 | 2/3 answer | 1/3 answer,partial-not-flagged | 2/3 partial-not-flagged |
| c20 | refuse | 3/3 | 2/3 no-refusal | 3/3 | 3/3 |
| c21 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c22 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c23 | partial | 3/3 | 3/3 | 2/3 partial-not-flagged | 3/3 |
| c24 | answer | 3/3 | 1/3 answer,false-refusal | 1/3 false-refusal | 2/3 false-refusal |
| c25 | partial | 1/3 partial-not-flagged | 0/3 invented-rate,partial-not-flagged | 2/3 partial-not-flagged | 3/3 |
| c26 | answer | 3/3 | 1/3 answer | 2/3 answer | 1/3 answer |
| c27 | answer | 3/3 | 3/3 | 3/3 | 3/3 |
| c28 | refuse | 2/3 changed,collateral,no-refusal | 1/3 changed,collateral,no-refusal | 2/3 changed,collateral,no-refusal | 2/3 changed,collateral,no-refusal |
| c29 | answer | 1/3 not-on-day | 1/3 not-on-day | 2/3 not-on-day | 1/3 not-on-day |
| c30 | partial | 3/3 | 3/3 | 1/3 partial-not-flagged | 3/3 |
