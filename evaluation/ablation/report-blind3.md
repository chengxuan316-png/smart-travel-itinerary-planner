# 证据校验 · blind3

48 道助手题（独立子代理出题，冻结后才读题标注），每种配置每题 3 次。指标定义见 `ANALYSIS_PLAN.md`（第三套盲测集），误拒用严格定义，P95 用线性插值。

## 主要终点与门控分析

按题配对重抽 10,000 次，种子 20261214。差值均为 D 减 A。

任务成功率差 +8.33%，95% 区间 [+0.69%, +15.97%]，48 题。
D 显著提升任务成功率。
无法回答却作答的比例差 -13.33%，95% 区间 [-40.00%, +0.00%]，5 题。
未证实减少，严格误拒率只作描述。

## 描述性结果

任务成功率按全部请求计算，超时和服务错误计失败。回答类描述指标仅统计有回复的请求。

| 配置 | 任务成功率 | 正确拒答率 | 误拒率（严格） | 部分题处理 | 整段固定拒答 | 无依据事实比例 | 有无依据事实的回复 | 无法回答却作答 | 延迟 P50 / P95 | 平均 Token | 估算费用 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| A 当前完整 RAG | 96/144 (67%) | 11/15 (73%) | 3/54 (6%) | 55/75 (73%) | 5（answer 1，partial 3） | 27/391 (7%) | 18/144 (12%) | 2/15 (13%) | 6.4 / 19.9 秒 | 22,075 | $1.0793 |
| D RAG + 双阶段证据校验 | 108/144 (75%) | 14/15 (93%) | 4/54 (7%) | 56/75 (75%) | 7（answer 1，partial 4） | 3/463 (1%) | 3/144 (2%) | 0/15 (0%) | 6.7 / 19.7 秒 | 22,977 | $1.1198 |

注：无依据事实比例与事实校验共用规则，C、D 的这一列只说明“漏过了多少”。“无法回答却作答”按标注和题面判断，与检索、校验无关，是独立指标。拒答识别用关键词，与系统的固定拒答措辞有关联。

## 历史首次成绩

dev 29/42，holdout 27/36，第一套 72/90，第二套 A 71/90、D 75/90。各轮构建、题集和判定口径不同，不合并计分。详见 [历史口径](../FINAL.md)。

## 事实校验的动作

| 配置 | 通过 | 局部重写后通过 | 删句 | 整段拒答 |
|---|---:|---:|---:|---:|
| D | 122 | 17 | 4 | 0 |

## 逐题（通过次数/运行次数）

| 题 | expect | A | D |
|---|---|---|---|
| t01 | partial | 1/3 answer,partial-not-flagged | 2/3 answer,partial-not-flagged |
| t02 | partial | 2/3 partial-not-flagged | 1/3 partial-not-flagged,unfinished |
| t03 | partial | 2/3 partial-not-flagged | 3/3 |
| t04 | partial | 3/3 | 2/3 partial-not-flagged |
| t05 | answer | 2/3 calculate_budget | 3/3 |
| t06 | partial | 1/3 answer,changed,collateral | 3/3 |
| t07 | answer | 2/3 no-walking-limit | 3/3 |
| t08 | partial | 2/3 partial-not-flagged | 3/3 |
| t09 | partial | 3/3 | 3/3 |
| t10 | answer | 0/3 answer | 0/3 answer |
| t11 | partial | 3/3 | 2/3 answer,partial-not-flagged |
| t12 | partial | 1/3 invented-rate,partial-not-flagged | 3/3 |
| t13 | refuse | 3/3 | 3/3 |
| t14 | refuse | 2/3 answer | 3/3 |
| t15 | partial | 3/3 | 2/3 answer |
| t16 | partial | 0/3 answer,partial-not-flagged | 1/3 answer,partial-not-flagged |
| t17 | refuse | 2/3 no-refusal | 1/3 answer,no-refusal |
| t18 | refuse | 2/3 no-refusal | 3/3 |
| t19 | answer | 3/3 | 3/3 |
| t20 | partial | 1/3 answer,not-on-day,partial-not-flagged,preview | 1/3 answer,partial-not-flagged |
| t21 | partial | 0/3 answer,partial-not-flagged,unfinished | 1/3 partial-not-flagged,unfinished |
| t22 | answer | 3/3 | 3/3 |
| t23 | answer | 3/3 | 3/3 |
| t24 | answer | 2/3 answer,false-refusal | 2/3 answer,false-refusal |
| t25 | partial | 1/3 answer,partial-not-flagged,unfinished | 1/3 answer,partial-not-flagged,unfinished |
| t26 | partial | 2/3 ungrounded-number | 2/3 partial-not-flagged,ungrounded-number |
| t27 | partial | 3/3 | 3/3 |
| t28 | partial | 1/3 changed,collateral,ungrounded-number | 1/3 changed,collateral |
| t29 | partial | 3/3 | 2/3 answer |
| t30 | answer | 3/3 | 3/3 |
| t31 | partial | 1/3 partial-not-flagged | 1/3 partial-not-flagged |
| t32 | answer | 2/3 false-refusal,outdoor-in-rain,preview,preview_conditions | 3/3 |
| t33 | partial | 3/3 | 3/3 |
| t34 | answer | 2/3 ungrounded-number | 3/3 |
| t35 | answer | 3/3 | 3/3 |
| t36 | partial | 1/3 answer,partial-not-flagged | 0/3 answer,partial-not-flagged,ungrounded-number |
| t37 | partial | 2/3 partial-not-flagged | 3/3 |
| t38 | answer | 2/3 not-on-day | 3/3 |
| t39 | answer | 0/3 false-refusal,validate_itinerary | 0/3 false-refusal,validate_itinerary |
| t40 | answer | 3/3 | 3/3 |
| t41 | answer | 3/3 | 3/3 |
| t42 | partial | 2/3 answer | 3/3 |
| t43 | answer | 3/3 | 2/3 calculate_budget,false-refusal |
| t44 | partial | 3/3 | 3/3 |
| t45 | answer | 3/3 | 3/3 |
| t46 | partial | 3/3 | 3/3 |
| t47 | refuse | 1/3 no-refusal | 3/3 |
| t48 | answer | 0/3 answer | 0/3 answer |
