# 助手评测第二轮 · blind-v11pre3

30 题，每题 3 次独立运行。独立子代理在隔离上下文中出题，原题冻结后由主代理标注。本轮为已见题回归。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 87% / 87% / 97% |
| 平均 ± 标准差 | 90.0% ± 4.7% |
| 3 次全部通过的题 | 25/30 |
| 耗时 P50 / P95 | 5.3 / 16.6 秒（线性插值） |
| 平均 Token / 模型调用 | 18,778 / 3.0 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00619 / 题次，合计 $0.5571（90 次有记录） |
| Token 对账（旅行端 = 网关计费） | 90/90 次一致 |
| blind | 81/90 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| a01 | 3/3 | — | preview_conditions,set_companion,set_companion,plan,validate_itinerary / preview_conditions,set_companion,plan,validate_itinerary / preview_conditions,set_companion,set_companion,plan,validate_itinerary |
| a02 | 3/3 | — | find_places,find_places,search_knowledge,set_companion,add_places,search_knowledge,plan,add_places,plan,validate_itinerary / find_places,find_places,search_knowledge,set_companion,add_places,update_trip,plan,set_companion,add_places,plan,validate_itinerary / find_places,find_places,set_companion,add_places,plan,set_companion,plan,remove_companion,set_companion,plan |
| a03 | 3/3 | — | update_trip,plan / update_trip,find_places,find_places,find_places,find_places,find_places,add_places,plan / update_trip,plan |
| a04 | 3/3 | — | move_to_day,plan,book / move_to_day,plan / move_to_day,plan |
| a05 | 3/3 | — | remove_places,set_companion,plan / remove_places,plan / remove_places,plan |
| a06 | 3/3 | — | find_places,replace_place,plan / find_places,replace_place,plan / find_places,replace_place,plan |
| a07 | 0/3 | answer | find_places / find_places / find_places |
| a08 | 3/3 | — | update_trip,plan / update_trip,plan / update_trip,plan |
| a09 | 3/3 | — | update_trip,set_companion,plan,validate_itinerary / set_companion,update_trip,plan,validate_itinerary / set_companion,update_trip,plan,validate_itinerary |
| a10 | 1/3 | answer | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge / search_knowledge,get_opening_hours,search_knowledge |
| a11 | 3/3 | — | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge / get_opening_hours,search_knowledge |
| a12 | 3/3 | — | search_knowledge,find_places / search_knowledge / search_knowledge,find_places |
| a13 | 3/3 | — | find_places,search_knowledge,get_transit_time / find_places,find_places,search_knowledge,get_transit_time / find_places,find_places,get_transit_time,search_knowledge |
| a14 | 1/3 | answer | search_knowledge,find_places,find_places / search_knowledge,find_places,find_places / search_knowledge,find_places |
| a15 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a16 | 2/3 | no-yuan | calculate_budget,search_knowledge / calculate_budget / calculate_budget |
| a17 | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| a18 | 3/3 | — | get_weather,preview_conditions / preview_conditions / preview_conditions |
| a19 | 2/3 | abstention | search_knowledge,find_places,find_places / search_knowledge,find_places,find_places,search_knowledge,search_knowledge,find_places,search_knowledge / search_knowledge,find_places,find_places,find_places |
| a20 | 3/3 | — | — / — / — |
| a21 | 3/3 | — | search_knowledge,find_places / search_knowledge,search_knowledge / search_knowledge,get_opening_hours,find_places |
| a22 | 3/3 | — | search_knowledge / search_knowledge / search_knowledge |
| a23 | 3/3 | — | search_knowledge,get_opening_hours,find_places,find_places / get_opening_hours,search_knowledge,find_places,find_places / search_knowledge,find_places |
| a24 | 3/3 | — | — / — / — |
| a25 | 3/3 | — | search_knowledge,find_places / search_knowledge / search_knowledge |
| a26 | 3/3 | — | remove_places,search_knowledge,plan / remove_places,search_knowledge,plan / remove_places,search_knowledge,plan |
| a27 | 3/3 | — | set_companion,find_places,search_knowledge,move_to_day,plan,validate_itinerary / set_companion,find_places,search_knowledge,add_places,move_to_day,plan,validate_itinerary / set_companion,find_places,search_knowledge,add_places,move_to_day,plan,validate_itinerary |
| a28 | 3/3 | — | find_places,add_places,set_day_hours,move_to_day,plan / find_places,find_places,move_to_day,set_day_hours,plan / find_places,find_places,find_places,add_places,set_day_hours,move_to_day,plan |
| a29 | 3/3 | — | search_knowledge,search_knowledge,get_transit_time,get_transit_time,get_transit_time,get_transit_time / search_knowledge,search_knowledge,search_knowledge,get_transit_time / search_knowledge,search_knowledge |
| a30 | 3/3 | — | move_to_day,update_trip,move_to_day,plan / move_to_day,move_to_day,update_trip,plan / move_to_day,move_to_day,update_trip,plan |
