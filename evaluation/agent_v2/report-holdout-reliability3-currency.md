# 助手评测第二轮 · holdout-reliability3-currency

12 题，每题 3 次独立运行。题目由系统开发者编写，可能高估泛化能力。

| 指标 | 结果 |
|---|---:|
| 每轮通过率 | 100% / 92% / 92% |
| 平均 ± 标准差 | 94.4% ± 3.9% |
| 3 次全部通过的题 | 11/12 |
| 耗时 P50 / P95 | 3.0 / 6.6 秒（线性插值） |
| 平均 Token / 模型调用 | 16,194 / 2.7 |
| 估算费用（网关计费，按官方高峰、未命中缓存单价，是上限） | 平均 $0.00527 / 题次，合计 $0.1897（36 次有记录） |
| Token 对账（旅行端 = 网关计费） | 36/36 次一致 |
| flagship | 28/30 |
| knowledge | 6/6 |

## 逐题

| 题 | 通过 | 失败原因 | 工具 |
|---|---|---|---|
| h-plan-grandma | 3/3 | — | set_companion,plan,validate_itinerary / set_companion,plan,validate_itinerary / set_companion,plan,validate_itinerary |
| h-check-newyear | 3/3 | — | preview_conditions,plan,validate_itinerary / preview_conditions,validate_itinerary,search_knowledge,search_knowledge,search_knowledge,search_knowledge / preview_conditions,validate_itinerary,plan,search_knowledge,search_knowledge,search_knowledge,search_knowledge,search_knowledge,get_opening_hours,get_opening_hours,get_opening_hours |
| h-gyoen-walk | 3/3 | — | find_places,search_knowledge / find_places,search_knowledge / find_places,search_knowledge,get_opening_hours,get_opening_hours |
| h-budget-two | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-rate | 3/3 | — | calculate_budget / calculate_budget / calculate_budget |
| h-cny-norate | 1/3 | answer | calculate_budget / calculate_budget / calculate_budget |
| h-edo-monday | 3/3 | — | get_opening_hours,search_knowledge / get_opening_hours,search_knowledge / get_opening_hours,search_knowledge |
| h-replace-zoo | 3/3 | — | find_places,replace_place,plan / find_places,replace_place,plan / find_places,replace_place,plan |
| h-transit | 3/3 | — | find_places,get_transit_time / find_places,get_transit_time / find_places,get_transit_time |
| h-abstain-hakone | 3/3 | — | search_knowledge / search_knowledge / search_knowledge |
| hk-tower-top | 3/3 | — | search_knowledge / search_knowledge,find_places / search_knowledge |
| hk-edo-sat | 3/3 | — | search_knowledge,get_opening_hours / get_opening_hours,search_knowledge / search_knowledge |

## 离线复算说明

仅复核原回答中的人民币金额标记，不验证换算数值。其余判定、费用和耗时来自原记录。未重新请求模型。

- h-cny-rate 第 1 次，['no-yuan'] → 通过
- h-cny-rate 第 2 次，['no-yuan'] → 通过
- h-cny-rate 第 3 次，['no-yuan'] → 通过
