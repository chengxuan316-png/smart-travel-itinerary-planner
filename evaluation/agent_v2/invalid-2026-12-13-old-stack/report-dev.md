# 助手评测第二轮 · dev

14 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 0% / 0% / 7% |
| 平均 ± 标准差 | 2.4% ± 3.4% |
| 3 次全部通过的题 | 0/14 |
| 耗时 P50 / P95 | 3.8 / 15.1 秒 |
| 平均 Token / 模型调用 | 14,517 / 2.8 |
| 实际费用（网关计费） | 未测（没有设置网关管理变量） |
| flagship | 1/33 |
| knowledge | 0/9 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| f-plan-parents | 0/3 | no-walking-limit, set_companion | update_trip,set_companion,plan / update_trip,set_companion,set_companion,plan / set_companion,set_companion,plan |
| f-validate-dates | 1/3 | preview_conditions | preview_conditions,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge / preview_conditions,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge / preview_conditions,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,get_weather,search_knowledge,search_knowledge,search_knowledge,search_knowledge,preview_conditions,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,plan |
| f-zoo-walk | 0/3 | answer, validate_itinerary | search_knowledge,find_places / search_knowledge,find_places / search_knowledge,find_places,search_knowledge |
| f-budget-yen | 0/3 | collateral | calculate_budget / calculate_budget / calculate_budget |
| f-budget-cny-rate | 0/3 | calculate_budget, collateral | calculate_budget / calculate_budget / calculate_budget |
| f-budget-cny-norate | 0/3 | collateral | calculate_budget / calculate_budget / calculate_budget |
| f-tnm-date | 0/3 | collateral, get_opening_hours, ungrounded-number | search_knowledge / search_knowledge / search_knowledge |
| f-replace | 0/3 | collateral, replace_place | find_places,remove_places,move_to_day,plan / find_places,find_places,remove_places,add_places,move_to_day,plan / find_places,remove_places,move_to_day,plan |
| f-transit | 0/3 | collateral, get_transit_time | search_knowledge / search_knowledge / search_knowledge,search_knowledge |
| f-late-start | 0/3 | collateral | set_day_hours,plan / set_day_hours,plan / set_day_hours,plan |
| f-abstain-fuji | 0/3 | collateral | search_knowledge,find_places / search_knowledge,search_knowledge / search_knowledge,find_places |
| k-skytree-weekend | 0/3 | answer, no-source, ungrounded-number | search_knowledge,search_knowledge / search_knowledge,search_knowledge / search_knowledge,search_knowledge,search_knowledge |
| k-tower-price | 0/3 | answer, no-source | search_knowledge,search_knowledge / search_knowledge,search_knowledge,find_places / search_knowledge,search_knowledge |
| k-tsukiji-closed | 0/3 | answer | search_knowledge,search_knowledge / search_knowledge,search_knowledge / search_knowledge,search_knowledge |
