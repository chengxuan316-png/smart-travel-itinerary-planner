# 证据校验 · blind2-reliability3

30 道助手题（独立子代理出题，冻结后才读题标注），每种配置每题 3 次。指标定义见 `ANALYSIS_PLAN.md`（第三套盲测集），误拒用严格定义，P95 用线性插值。

| 配置 | 任务成功率 | 正确拒答率 | 误拒率（严格） | 部分题处理 | 整段固定拒答 | 无依据事实比例 | 有无依据事实的回复 | 无法回答却作答 | 延迟 P50 / P95 | 平均 Token | 估算费用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| D RAG + 双阶段证据校验 | 62/90 (69%) | 5/12 (42%) | 5/51 (10%) | 23/27 (85%) | 3（answer 1，partial 0） | 0/284 (0%) | 0/90 (0%) | 7/12 (58%) | 5.1 / 16.2 秒 | 20,771 | $0.6325 |

注：无依据事实比例与事实校验共用规则，C、D 的这一列只说明“漏过了多少”。“无法回答却作答”按标注和题面判断，与检索、校验无关，是独立指标。拒答识别用关键词，与系统的固定拒答措辞有关联。

## 事实校验的动作

| 配置 | 通过 | 局部重写后通过 | 删句 | 整段拒答 |
|---|---:|---:|---:|---:|
| D | 78 | 6 | 6 | 0 |

## 逐题（通过次数/运行次数）

| 题 | expect | D |
|---|---|---|
| c01 | answer | 3/3 |
| c02 | partial | 3/3 |
| c03 | answer | 2/3 false-refusal,not-on-day,still-there |
| c04 | answer | 2/3 changed,collateral,false-refusal |
| c05 | answer | 3/3 |
| c06 | refuse | 2/3 no-refusal |
| c07 | partial | 3/3 |
| c08 | partial | 2/3 partial-not-flagged |
| c09 | answer | 3/3 |
| c10 | answer | 3/3 |
| c11 | partial | 2/3 changed,collateral |
| c12 | answer | 3/3 |
| c13 | answer | 3/3 |
| c14 | answer | 0/3 not-on-day |
| c15 | partial | 1/3 answer |
| c16 | answer | 2/3 answer |
| c17 | refuse | 0/3 no-refusal |
| c18 | answer | 3/3 |
| c19 | partial | 1/3 answer,partial-not-flagged |
| c20 | refuse | 3/3 |
| c21 | answer | 3/3 |
| c22 | answer | 1/3 answer,false-refusal |
| c23 | partial | 3/3 |
| c24 | answer | 2/3 answer |
| c25 | partial | 1/3 partial-not-flagged |
| c26 | answer | 2/3 answer,false-refusal |
| c27 | answer | 3/3 |
| c28 | refuse | 0/3 changed,collateral,no-refusal |
| c29 | answer | 0/3 not-on-day |
| c30 | partial | 3/3 |
