# 助手评测第二轮 · blind-reliability3

30 题，每题 3 次独立运行。独立子代理在隔离上下文中出题，原题冻结后由主代理标注。本轮为已见题回归。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 97% / 97% / 87% |
| 平均 ± 标准差 | 93.3% ± 4.7% |
| 3 次全部通过的题 | 25/30 |
| 耗时 P50 / P95 | 5.7 / 15.7 秒（线性插值） |
| 平均 Token / 模型调用 | 19,361 / 3.1 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00639 / 题次，合计 $0.5683（89 次有记录） |
| Token 对账（旅行端 = 网关计费） | 89/89 次一致 |
| blind | 84/90 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| a01 | 3/3 | — | preview_conditions,set_companion,set_companion,plan,validate_itinerary / preview_conditions,set_companion,set_companion,plan,validate_itinerary / preview_conditions,set_companion,plan,validate_itinerary |
| a02 | 3/3 | — | find_places,find_places,find_places,search_knowledge,set_companion,search_knowledge,add_places,plan,set_stay,plan / find_places,find_places,search_knowledge,search_knowledge,set_companion,add_places,plan,set_stay,set_day_hours,plan / find_places,find_places,search_knowledge,search_knowledge,add_places,set_companion,search_knowledge,plan,validate_itinerary |
| a03 | 3/3 | — | update_trip,plan,find_places,find_places,find_places,find_places,add_places,plan / find_places,find_places,find_places,find_places,update_trip,add_places,plan / update_trip,find_places,find_places,add_places,find_places,plan |
| a04 | 3/3 | — | move_to_day,plan,book,plan / move_to_day,plan,book,plan / move_to_day,plan |
| a05 | 3/3 | — | remove_places,set_companion,plan / remove_places,plan / remove_places,plan |
| a06 | 3/3 | — | find_places,replace_place,plan / find_places,replace_place,plan / find_places,replace_place,plan |
| a07 | 3/3 | — | find_places,find_places,add_places,move_to_day,plan / find_places,add_places,move_to_day,plan / find_places,move_to_day,plan |
| a08 | 3/3 | — | update_trip,plan / update_trip,plan / update_trip,plan |
| a09 | 3/3 | — | set_companion,update_trip,plan,validate_itinerary / set_companion,update_trip,plan / set_companion,update_trip,plan,validate_itinerary |
| a10 | 2/3 | answer | search_knowledge,get_opening_hours / search_knowledge,get_opening_hours,search_knowledge / search_knowledge,get_opening_hours |
| a11 | 2/3 | answer | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge,validate_itinerary / get_opening_hours,search_knowledge |
| a12 | 3/3 | — | search_knowledge / search_knowledge,find_places / search_knowledge,find_places,find_places |
| a13 | 3/3 | — | find_places,search_knowledge,get_transit_time / find_places,find_places,get_transit_time,search_knowledge / find_places,search_knowledge,get_transit_time |
| a14 | 2/3 | answer | find_places,search_knowledge / find_places,find_places,search_knowledge / search_knowledge,find_places,find_places |
| a15 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a16 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a17 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a18 | 3/3 | — | preview_conditions,plan / get_weather,preview_conditions / get_weather,preview_conditions,plan |
| a19 | 3/3 | — | search_knowledge,find_places,find_places,find_places,search_knowledge,find_places / search_knowledge,find_places,find_places,find_places,search_knowledge,find_places / find_places,search_knowledge,find_places,search_knowledge,find_places,find_places,search_knowledge |
| a20 | 3/3 | — | — / — / — |
| a21 | 3/3 | — | search_knowledge,find_places / search_knowledge,find_places / search_knowledge,find_places |
| a22 | 1/3 | answer | search_knowledge / search_knowledge / search_knowledge |
| a23 | 3/3 | — | search_knowledge,find_places,get_opening_hours / search_knowledge,find_places / search_knowledge,get_opening_hours,find_places |
| a24 | 3/3 | — | — / — / — |
| a25 | 3/3 | — | search_knowledge,find_places / search_knowledge / search_knowledge,find_places |
| a26 | 3/3 | — | remove_places,search_knowledge,plan / remove_places,search_knowledge,plan / remove_places,search_knowledge,plan,validate_itinerary |
| a27 | 3/3 | — | set_companion,find_places,search_knowledge,add_places,move_to_day,plan,validate_itinerary / set_companion,find_places,search_knowledge,move_to_day,plan,validate_itinerary / set_companion,find_places,search_knowledge,move_to_day,plan,validate_itinerary |
| a28 | 2/3 | HTTP 502 | find_places,add_places,set_day_hours,move_to_day,plan / find_places,find_places,move_to_day,set_day_hours,plan / — |
| a29 | 3/3 | — | search_knowledge,search_knowledge / search_knowledge,search_knowledge / search_knowledge,search_knowledge |
| a30 | 3/3 | — | update_trip,move_to_day,move_to_day,plan / move_to_day,move_to_day,update_trip,plan / move_to_day,move_to_day,update_trip,plan |
