# 旅行助手开发集实测

共 40 次独立对话，每题一次。模型为 deepseek-flash。使用本机预览的 HTTP 接口，包含求解、检索和模型耗时，未计入请求之间的限流等待。

按初始规则通过 **40/40 (100.0%)**。收到结构化回复 40 次。

| 指标 | 结果 |
|---|---:|
| 平均耗时 | 3.13 秒 |
| P50 | 2.92 秒 |
| P95 | 5.25 秒 |
| P99 | 5.97 秒 |
| 平均输入 / 输出 Token | 8,625 / 315 |
| 平均 / 合计 Token | 8,940 / 357,597 |
| 平均模型调用次数 | 2.05 |
| 工具调用失败次数 | 1 |
| 所有指定工具均执行成功 | 29/29 (100.0%) |
| 指定参数匹配 | 7/7 (100.0%) |
| 来源域名匹配 | 10/10 (100.0%) |
| 正文编号指向指定域名 | 8/8 (100.0%) |
| 无需修改的请求未被改动 | 30/30 (100.0%) |
| 要求预览时返回预览 | 8/8 (100.0%) |
| 缺资料时按规则拒答 | 3/3 (100.0%) |

分位数用最近秩法，样本数少时 P99 为最大值。Token 仅含助手主循环，不能直接折算实际账单。分项只统计有相应断言且收到结构化回复的样本。域名和引用编号检查不等于逐句事实核验。工具报错后可能恢复，也可能是参数校验按预期拒绝了错误请求。

## 逐题记录

| 用例 | 初始规则 | 秒 | Token | 调用工具 |
|---|---|---:|---:|---|
| v3-fare-48 | 通过 | 5.95 | 8252 | search_knowledge |
| v3-tnm-fee | 通过 | 3.27 | 8316 | search_knowledge |
| v3-tnm-children | 通过 | 3.71 | 8486 | search_knowledge, search_knowledge |
| v3-tnm-dec | 通过 | 3.07 | 8576 | search_knowledge |
| v3-mori-week | 通过 | 2.82 | 8433 | search_knowledge |
| v3-akiba | 通过 | 2.72 | 8313 | search_knowledge |
| v3-sky | 通过 | 2.92 | 8308 | search_knowledge |
| v3-no-disney | 通过 | 4.48 | 12577 | search_knowledge, search_knowledge |
| v3-no-ghibli | 通过 | 3.15 | 8445 | search_knowledge, find_places |
| v3-no-flight | 通过 | 2.91 | 8360 | search_knowledge |
| v3-weather-now | 通过 | 2.87 | 8276 | get_weather |
| v3-weather-two | 通过 | 2.32 | 8474 | get_weather |
| v3-weather-future | 通过 | 2.30 | 8416 | get_weather |
| v3-weather-city | 通过 | 1.34 | 4101 | — |
| v3-budget-two | 通过 | 2.53 | 8764 | calculate_budget |
| v3-budget-cap | 通过 | 3.39 | 9175 | calculate_budget |
| v3-budget-unknown | 通过 | 3.29 | 8539 | calculate_budget |
| v3-budget-zero | 通过 | 2.54 | 8852 | calculate_budget |
| v3-budget-default | 通过 | 2.13 | 8755 | calculate_budget |
| v3-budget-override | 通过 | 2.72 | 8799 | calculate_budget |
| v3-rain-second | 通过 | 4.59 | 9507 | show_as_preview, preview_conditions |
| v3-rain-first | 通过 | 4.99 | 14089 | preview_conditions, plan, show_as_preview |
| v3-rain-clear | 通过 | 5.97 | 14829 | show_as_preview, preview_conditions, plan |
| v3-date-only | 通过 | 3.18 | 9091 | preview_conditions |
| v3-date-rain | 通过 | 5.01 | 9804 | get_weather, preview_conditions |
| v3-date-bad | 通过 | 1.59 | 4227 | — |
| v3-rain-bad | 通过 | 1.21 | 4140 | — |
| v3-clash-book | 通过 | 5.25 | 9453 | search_knowledge |
| v3-time-day | 通过 | 4.39 | 13048 | set_day_hours, show_as_preview, plan |
| v3-time-reverse | 通过 | 3.52 | 9073 | set_day_hours |
| v3-stay | 通过 | 3.26 | 13242 | set_stay, show_as_preview, plan |
| v3-stay-too-long | 通过 | 1.51 | 4109 | — |
| v3-pace | 通过 | 4.03 | 17382 | update_trip, show_as_preview, plan |
| v3-days | 通过 | 3.28 | 12983 | update_trip, plan |
| v3-days-limit | 通过 | 1.51 | 4165 | — |
| v3-companion-drop | 通过 | 2.45 | 12697 | remove_companion, plan |
| v3-read-only | 通过 | 1.19 | 4114 | — |
| v3-two-tools | 通过 | 2.09 | 8764 | get_weather, calculate_budget |
| v3-no-change-book | 通过 | 2.01 | 4144 | — |
| v3-cross-language | 通过 | 3.68 | 8519 | search_knowledge |
