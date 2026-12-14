# 助手评测第二轮 · blind-reliability

30 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 43% / 0% / 0% |
| 平均 ± 标准差 | 14.4% ± 20.4% |
| 3 次全部通过的题 | 0/30 |
| 耗时 P50 / P95 | 0.3 / 8.3 秒 |
| 平均 Token / 模型调用 | 26,458 / 4.2 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00872 / 题次，合计 $0.1133（13 次有记录） |
| Token 对账（旅行端 = 网关计费） | 13/13 次一致 |
| blind | 13/90 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| a01 | 1/3 | HTTP 429 | set_companion,set_companion,preview_conditions,validate_itinerary,plan / — / — |
| a02 | 1/3 | HTTP 429 | find_places,find_places,find_places,search_knowledge,search_knowledge,add_places,set_companion,plan,set_stay,plan / — / — |
| a03 | 1/3 | HTTP 429 | update_trip,find_places,find_places,find_places,find_places,find_places,find_places,add_places,plan / — / — |
| a04 | 1/3 | HTTP 429 | move_to_day,plan,book,plan / — / — |
| a05 | 1/3 | HTTP 429 | remove_places,set_companion,plan / — / — |
| a06 | 1/3 | HTTP 429 | find_places,replace_place,plan / — / — |
| a07 | 1/3 | HTTP 429 | find_places,find_places,add_places,move_to_day,plan / — / — |
| a08 | 1/3 | HTTP 429 | update_trip,plan / — / — |
| a09 | 1/3 | HTTP 429 | set_companion,update_trip,plan,validate_itinerary / — / — |
| a10 | 1/3 | HTTP 429 | get_opening_hours,search_knowledge / — / — |
| a11 | 1/3 | HTTP 429 | get_opening_hours / — / — |
| a12 | 1/3 | HTTP 429 | search_knowledge,find_places,find_places / — / — |
| a13 | 1/3 | HTTP 429 | find_places,find_places,get_transit_time,get_transit_time / — / — |
| a14 | 0/3 | HTTP 429 | — / — / — |
| a15 | 0/3 | HTTP 429 | — / — / — |
| a16 | 0/3 | HTTP 429 | — / — / — |
| a17 | 0/3 | HTTP 429 | — / — / — |
| a18 | 0/3 | HTTP 429 | — / — / — |
| a19 | 0/3 | HTTP 429 | — / — / — |
| a20 | 0/3 | HTTP 429 | — / — / — |
| a21 | 0/3 | HTTP 429 | — / — / — |
| a22 | 0/3 | HTTP 429 | — / — / — |
| a23 | 0/3 | HTTP 429 | — / — / — |
| a24 | 0/3 | HTTP 429 | — / — / — |
| a25 | 0/3 | HTTP 429 | — / — / — |
| a26 | 0/3 | HTTP 429 | — / — / — |
| a27 | 0/3 | HTTP 429 | — / — / — |
| a28 | 0/3 | HTTP 429 | — / — / — |
| a29 | 0/3 | HTTP 429 | — / — / — |
| a30 | 0/3 | HTTP 429 | — / — / — |
