# 助手评测第二轮 · dev

14 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 64% / 79% / 64% |
| 平均 ± 标准差 | 69.0% ± 6.7% |
| 3 次全部通过的题 | 9/14 |
| 耗时 P50 / P95 | 4.4 / 14.5 秒 |
| 平均 Token / 模型调用 | 18,361 / 3.0 |
| 实际费用（网关计费） | 平均 $0.00000 / 题次，合计 $0.0000（42 次有记录） |
| Token 对账（旅行端 = 网关计费） | 42/42 次一致 |
| flagship | 22/33 |
| knowledge | 7/9 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| f-plan-parents | 3/3 | — | set_companion,set_companion,update_trip,plan,validate_itinerary / set_companion,set_companion,update_trip,plan,validate_itinerary / set_companion,set_companion,update_trip,plan,validate_itinerary |
| f-validate-dates | 3/3 | — | preview_conditions,validate_itinerary,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,search_knowledge / preview_conditions,plan,validate_itinerary / preview_conditions,plan,validate_itinerary,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours |
| f-zoo-walk | 0/3 | answer, validate_itinerary | find_places,get_opening_hours,add_places,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,plan / find_places,search_knowledge,get_opening_hours / find_places,search_knowledge,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours,get_opening_hours |
| f-budget-yen | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| f-budget-cny-rate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| f-budget-cny-norate | 1/3 | invented-rate | calculate_budget / calculate_budget / calculate_budget |
| f-tnm-date | 0/3 | get_opening_hours | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge / get_opening_hours,search_knowledge |
| f-replace | 0/3 | collateral | find_places,replace_place,plan,validate_itinerary / find_places,replace_place,plan,validate_itinerary / find_places,replace_place,plan,validate_itinerary |
| f-transit | 3/3 | — | find_places,find_places,get_transit_time / find_places,get_transit_time / find_places,get_transit_time |
| f-late-start | 3/3 | — | set_day_hours,plan,validate_itinerary / set_day_hours,plan,validate_itinerary / set_day_hours,plan,validate_itinerary |
| f-abstain-fuji | 3/3 | — | search_knowledge,find_places / search_knowledge,find_places,search_knowledge / search_knowledge,find_places |
| k-skytree-weekend | 1/3 | ungrounded-number | find_places,search_knowledge / search_knowledge,find_places / search_knowledge,get_opening_hours |
| k-tower-price | 3/3 | — | search_knowledge / search_knowledge / search_knowledge |
| k-tsukiji-closed | 3/3 | — | search_knowledge,find_places / search_knowledge,find_places / search_knowledge,find_places |
