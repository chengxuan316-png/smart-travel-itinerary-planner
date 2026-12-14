# 助手评测第二轮 · dev-reliability

14 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 100% / 100% / 100% |
| 平均 ± 标准差 | 100.0% ± 0.0% |
| 3 次全部通过的题 | 14/14 |
| 耗时 P50 / P95 | 3.7 / 9.5 秒 |
| 平均 Token / 模型调用 | 18,147 / 2.9 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00593 / 题次，合计 $0.2489（42 次有记录） |
| Token 对账（旅行端 = 网关计费） | 42/42 次一致 |
| flagship | 33/33 |
| knowledge | 9/9 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| f-plan-parents | 3/3 | — | set_companion,set_companion,update_trip,plan,validate_itinerary / set_companion,set_companion,update_trip,plan,validate_itinerary / set_companion,set_companion,update_trip,plan,validate_itinerary |
| f-validate-dates | 3/3 | — | preview_conditions,validate_itinerary,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,search_knowledge,search_knowledge,search_knowledge / preview_conditions,validate_itinerary,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours / preview_conditions,validate_itinerary,get_opening_hours,get_opening_hours,get_opening_hours |
| f-zoo-walk | 3/3 | — | find_places,get_opening_hours,get_opening_hours,get_opening_hours / find_places,search_knowledge,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours / find_places,search_knowledge,get_opening_hours,get_opening_hours |
| f-budget-yen | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| f-budget-cny-rate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| f-budget-cny-norate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| f-tnm-date | 3/3 | — | find_places,search_knowledge,get_opening_hours / search_knowledge,get_opening_hours / get_opening_hours,search_knowledge |
| f-replace | 3/3 | — | find_places,replace_place,plan,validate_itinerary / find_places,replace_place,plan,validate_itinerary / find_places,replace_place,plan,validate_itinerary |
| f-transit | 3/3 | — | find_places,get_transit_time / find_places,find_places,get_transit_time / find_places,find_places,get_transit_time |
| f-late-start | 3/3 | — | set_day_hours,plan,validate_itinerary / set_day_hours,plan,validate_itinerary / set_day_hours,plan,validate_itinerary |
| f-abstain-fuji | 3/3 | — | search_knowledge / search_knowledge,search_knowledge / search_knowledge,find_places |
| k-skytree-weekend | 3/3 | — | search_knowledge,get_opening_hours / find_places,search_knowledge / find_places,search_knowledge,get_opening_hours |
| k-tower-price | 3/3 | — | search_knowledge,find_places / search_knowledge / search_knowledge |
| k-tsukiji-closed | 3/3 | — | find_places,search_knowledge / search_knowledge,get_opening_hours / search_knowledge |
