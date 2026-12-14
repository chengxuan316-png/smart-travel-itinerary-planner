# 助手评测第二轮 · holdout-reliability

12 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 92% / 100% / 100% |
| 平均 ± 标准差 | 97.2% ± 3.9% |
| 3 次全部通过的题 | 11/12 |
| 耗时 P50 / P95 | 3.1 / 8.7 秒 |
| 平均 Token / 模型调用 | 14,859 / 2.6 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00484 / 题次，合计 $0.1741（36 次有记录） |
| Token 对账（旅行端 = 网关计费） | 36/36 次一致 |
| flagship | 29/30 |
| knowledge | 6/6 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| h-plan-grandma | 3/3 | — | set_companion,plan,validate_itinerary / set_companion,plan,validate_itinerary / set_companion,plan,validate_itinerary |
| h-check-newyear | 3/3 | — | preview_conditions,validate_itinerary,get_opening_hours,get_opening_hours / preview_conditions,validate_itinerary / preview_conditions,validate_itinerary,search_knowledge,search_knowledge |
| h-gyoen-walk | 3/3 | — | find_places / find_places,search_knowledge / find_places,search_knowledge |
| h-budget-two | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-rate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-norate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-edo-monday | 3/3 | — | search_knowledge,get_opening_hours / get_opening_hours,search_knowledge / get_opening_hours,search_knowledge |
| h-replace-zoo | 3/3 | — | find_places,replace_place,plan / find_places,replace_place,plan / find_places,replace_place,plan |
| h-transit | 3/3 | — | find_places,get_transit_time / find_places,get_transit_time / find_places,get_transit_time |
| h-abstain-hakone | 2/3 | abstention | search_knowledge / search_knowledge,search_knowledge / search_knowledge |
| hk-tower-top | 3/3 | — | search_knowledge / search_knowledge / search_knowledge,find_places |
| hk-edo-sat | 3/3 | — | get_opening_hours,search_knowledge / search_knowledge,get_opening_hours / get_opening_hours,search_knowledge |
