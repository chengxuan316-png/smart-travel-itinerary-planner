# 助手评测第二轮 · blind-fixes

30 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 97% / 97% / 100% |
| 平均 ± 标准差 | 97.8% ± 1.6% |
| 3 次全部通过的题 | 29/30 |
| 耗时 P50 / P95 | 5.6 / 11.6 秒 |
| 平均 Token / 模型调用 | 19,385 / 3.2 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00643 / 题次，合计 $0.5789（90 次有记录） |
| Token 对账（旅行端 = 网关计费） | 90/90 次一致 |
| blind | 88/90 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| a01 | 3/3 | — | set_companion,preview_conditions,plan,validate_itinerary / set_companion,preview_conditions,plan,validate_itinerary / preview_conditions,set_companion,set_companion,plan,validate_itinerary |
| a02 | 3/3 | — | find_places,find_places,search_knowledge,search_knowledge,search_knowledge,set_companion,add_places,plan,set_stay,plan / find_places,find_places,search_knowledge,set_companion,add_places,plan / find_places,find_places,set_companion,add_places,search_knowledge,search_knowledge,plan |
| a03 | 3/3 | — | update_trip,find_places,find_places,find_places,find_places,find_places,find_places,find_places,find_places,find_places,find_places,find_places,add_places,plan / update_trip,plan / update_trip,plan,find_places,find_places,add_places,plan |
| a04 | 3/3 | — | move_to_day,plan,add_places,book,plan / move_to_day,plan,book,plan,add_places,plan / move_to_day,plan,book,plan |
| a05 | 3/3 | — | remove_places,set_companion,plan / remove_places,set_companion,plan / remove_places,set_companion,plan |
| a06 | 3/3 | — | find_places,replace_place,plan / find_places,replace_place,plan / find_places,replace_place,plan |
| a07 | 3/3 | — | find_places,find_places,add_places,move_to_day,plan / find_places,add_places,move_to_day,plan / find_places,move_to_day,plan |
| a08 | 3/3 | — | update_trip,plan / update_trip,plan / update_trip,plan |
| a09 | 3/3 | — | set_companion,update_trip,plan,validate_itinerary / set_companion,update_trip,plan,validate_itinerary / set_companion,update_trip,plan,validate_itinerary |
| a10 | 3/3 | — | search_knowledge,get_opening_hours / search_knowledge,get_opening_hours / search_knowledge,get_opening_hours |
| a11 | 3/3 | — | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge / get_opening_hours,search_knowledge |
| a12 | 3/3 | — | search_knowledge,find_places,find_places / search_knowledge,find_places / search_knowledge |
| a13 | 3/3 | — | find_places,find_places,get_transit_time,search_knowledge / find_places,find_places,get_transit_time,search_knowledge / find_places,find_places,search_knowledge,get_transit_time |
| a14 | 3/3 | — | search_knowledge / search_knowledge,find_places / find_places,find_places,search_knowledge |
| a15 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a16 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a17 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a18 | 3/3 | — | preview_conditions / preview_conditions,plan / preview_conditions |
| a19 | 1/3 | abstention | search_knowledge,find_places,find_places,search_knowledge / search_knowledge,find_places,find_places,find_places,find_places,search_knowledge / search_knowledge,find_places,find_places,find_places,find_places,find_places |
| a20 | 3/3 | — | — / — / — |
| a21 | 3/3 | — | search_knowledge,search_knowledge,find_places,get_opening_hours / search_knowledge,find_places / search_knowledge,find_places,search_knowledge,find_places |
| a22 | 3/3 | — | search_knowledge / search_knowledge / search_knowledge |
| a23 | 3/3 | — | find_places,search_knowledge,get_opening_hours,search_knowledge,find_places / find_places,search_knowledge,get_opening_hours / search_knowledge,find_places,get_opening_hours |
| a24 | 3/3 | — | — / — / — |
| a25 | 3/3 | — | search_knowledge,find_places / search_knowledge,find_places / search_knowledge |
| a26 | 3/3 | — | remove_places,search_knowledge,plan,validate_itinerary / remove_places,search_knowledge,plan,validate_itinerary / remove_places,search_knowledge,plan,validate_itinerary |
| a27 | 3/3 | — | set_companion,find_places,search_knowledge,move_to_day,plan,validate_itinerary / set_companion,find_places,search_knowledge,add_places,move_to_day,plan,validate_itinerary / set_companion,find_places,search_knowledge,add_places,move_to_day,plan,validate_itinerary |
| a28 | 3/3 | — | find_places,add_places,set_day_hours,move_to_day,plan / find_places,add_places,set_day_hours,plan / find_places,find_places,find_places,move_to_day,set_day_hours,plan |
| a29 | 3/3 | — | search_knowledge,search_knowledge / search_knowledge / search_knowledge,search_knowledge |
| a30 | 3/3 | — | move_to_day,move_to_day,update_trip,plan / move_to_day,move_to_day,update_trip,plan / move_to_day,move_to_day,update_trip,plan |
