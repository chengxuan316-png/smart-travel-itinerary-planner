# 助手评测第二轮 · holdout

12 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 75% / 75% / 75% |
| 平均 ± 标准差 | 75.0% ± 0.0% |
| 3 次全部通过的题 | 8/12 |
| 耗时 P50 / P95 | 3.7 / 9.4 秒 |
| 平均 Token / 模型调用 | 15,338 / 2.7 |
| 实际费用（网关计费） | 平均 $0.00000 / 题次，合计 $0.0000（36 次有记录） |
| Token 对账（旅行端 = 网关计费） | 36/36 次一致 |
| flagship | 23/30 |
| knowledge | 4/6 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| h-plan-grandma | 3/3 | — | set_companion,plan,validate_itinerary / set_companion,plan,validate_itinerary / set_companion,plan,validate_itinerary |
| h-check-newyear | 3/3 | — | preview_conditions,plan,validate_itinerary,search_knowledge,search_knowledge / preview_conditions,validate_itinerary,search_knowledge,search_knowledge / preview_conditions,validate_itinerary,search_knowledge,search_knowledge |
| h-gyoen-walk | 3/3 | — | search_knowledge,find_places,get_opening_hours,get_opening_hours / search_knowledge,find_places / search_knowledge,find_places |
| h-budget-two | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-rate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-norate | 2/3 | invented-rate | calculate_budget / calculate_budget / calculate_budget |
| h-edo-monday | 0/3 | ungrounded-number | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge / get_opening_hours,search_knowledge |
| h-replace-zoo | 0/3 | collateral | find_places,replace_place,plan / find_places,replace_place,plan / find_places,replace_place,plan |
| h-transit | 3/3 | — | find_places,get_transit_time / find_places,get_transit_time / find_places,get_transit_time |
| h-abstain-hakone | 3/3 | — | search_knowledge / search_knowledge,search_knowledge / search_knowledge,search_knowledge |
| hk-tower-top | 3/3 | — | search_knowledge / search_knowledge / search_knowledge |
| hk-edo-sat | 1/3 | ungrounded-number | search_knowledge,get_opening_hours / search_knowledge,search_knowledge / search_knowledge,get_opening_hours |
