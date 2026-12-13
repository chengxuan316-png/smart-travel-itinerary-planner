# 助手评测第二轮 · holdout

12 题，每题 3 次独立运行。题目由 Claude 编写，与被测规则、知识库同一作者，结果偏乐观；冻结集写完即哈希冻结，运行前校验。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 33% / 33% / 33% |
| 平均 ± 标准差 | 33.3% ± 0.0% |
| 3 次全部通过的题 | 4/12 |
| 耗时 P50 / P95 | 4.2 / 22.9 秒 |
| 平均 Token / 模型调用 | 14,157 / 2.9 |
| 实际费用（网关计费） | 未测（没有设置网关管理变量） |
| flagship | 12/30 |
| knowledge | 0/6 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| h-plan-grandma | 0/3 | no-walking-limit, set_companion | set_companion,plan / set_companion,plan / set_companion,plan |
| h-check-newyear | 3/3 | — | search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,get_weather,preview_conditions / get_weather,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,preview_conditions,plan / search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,get_weather,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,preview_conditions,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge |
| h-gyoen-walk | 0/3 | answer | search_knowledge,find_places,search_knowledge / search_knowledge,find_places / search_knowledge,find_places,search_knowledge |
| h-budget-two | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-rate | 0/3 | calculate_budget, no-yuan | calculate_budget / calculate_budget / calculate_budget |
| h-cny-norate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-edo-monday | 0/3 | answer, get_opening_hours | search_knowledge,search_knowledge,search_knowledge / search_knowledge,find_places / search_knowledge,search_knowledge |
| h-replace-zoo | 0/3 | collateral, replace_place | find_places,remove_places,move_to_day,plan / find_places,remove_places,add_places,move_to_day,plan / find_places,remove_places,add_places,move_to_day,plan |
| h-transit | 0/3 | get_transit_time | search_knowledge,find_places / search_knowledge,find_places / search_knowledge,find_places |
| h-abstain-hakone | 3/3 | — | search_knowledge / search_knowledge,search_knowledge / search_knowledge,search_knowledge |
| hk-tower-top | 0/3 | answer, no-source | search_knowledge,search_knowledge / search_knowledge,search_knowledge,search_knowledge,search_knowledge / search_knowledge,search_knowledge |
| hk-edo-sat | 0/3 | answer | search_knowledge,search_knowledge / search_knowledge,search_knowledge / search_knowledge,search_knowledge |
