# 旅行助手独立留出集实测

共 20 次独立对话，每题一次。模型为 deepseek-flash。使用本机预览的 HTTP 接口，包含求解、检索和模型耗时，未计入请求之间的限流等待。

按初始规则通过 **18/20 (90.0%)**。收到结构化回复 20 次。

| 指标 | 结果 |
|---|---:|
| 平均耗时 | 3.64 秒 |
| P50 | 3.20 秒 |
| P95 | 6.36 秒 |
| P99 | 6.83 秒 |
| 平均输入 / 输出 Token | 10,121 / 395 |
| 平均 / 合计 Token | 10,516 / 210,317 |
| 平均模型调用次数 | 2.35 |
| 工具调用失败次数 | 1 |
| 所有指定工具均执行成功 | 16/16 (100.0%) |
| 指定参数匹配 | 5/5 (100.0%) |
| 来源域名匹配 | 5/6 (83.3%) |
| 正文编号指向指定域名 | 4/5 (80.0%) |
| 无需修改的请求未被改动 | 14/14 (100.0%) |
| 要求预览时返回预览 | 5/5 (100.0%) |
| 缺资料时按规则拒答 | 1/1 (100.0%) |

分位数用最近秩法，样本数少时 P99 为最大值。Token 仅含助手主循环，不能直接折算实际账单。分项只统计有相应断言且收到结构化回复的样本。域名和引用编号检查不等于逐句事实核验。工具报错后可能恢复，也可能是参数校验按预期拒绝了错误请求。

## 逐题记录

| 用例 | 初始规则 | 秒 | Token | 调用工具 |
|---|---|---:|---:|---|
| v3-pass-family | 通过 | 4.35 | 8512 | search_knowledge |
| v3-limited | 通过 | 3.20 | 8578 | search_knowledge |
| v3-tocho-access | 通过 | 3.01 | 8325 | search_knowledge |
| v3-mori-discount | no-source, answer | 4.39 | 12532 | search_knowledge, search_knowledge |
| v3-unknown-cafe | 通过 | 3.42 | 8999 | search_knowledge, find_places |
| v3-no-crosscity | 通过 | 1.68 | 4147 | — |
| v3-forecast-3 | 通过 | 3.09 | 8501 | get_weather |
| v3-forecast-late | 通过 | 3.05 | 8715 | get_weather |
| v3-night-zero | 通过 | 2.11 | 8410 | calculate_budget |
| v3-three-adults | 通过 | 3.22 | 8954 | calculate_budget |
| v3-saved-food | 通过 | 2.64 | 8993 | calculate_budget |
| v3-new-year | 通过 | 6.83 | 24858 | get_weather, preview_conditions, show_as_preview, plan |
| v3-last-rain | 通过 | 5.26 | 14976 | preview_conditions, show_as_preview, plan |
| v3-clear-date | 通过 | 5.22 | 14655 | preview_conditions, show_as_preview, plan |
| v3-conflict-tue | answer | 6.36 | 9210 | search_knowledge, preview_conditions |
| v3-hours-keep | 通过 | 3.96 | 13226 | show_as_preview, set_day_hours, plan |
| v3-stay-keep | 通过 | 3.05 | 12873 | set_stay, show_as_preview, plan |
| v3-remove-one | 通过 | 2.62 | 12940 | remove_companion, plan |
| v3-read-only-time | 通过 | 1.37 | 4109 | — |
| v3-travel-double | 通过 | 3.88 | 8804 | get_weather, search_knowledge |
