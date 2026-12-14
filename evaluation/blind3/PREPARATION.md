# 第三套独立盲测准备记录

2026-12-15。全量回归和标注冻结已完成。**正式盲测尚未运行**。本页数字均来自已见题。旅行应用版本 ac2f08d，评测代码 [6f59c9d](evaluation.commit)，与 v1.0.0 分开保存。

## 回归

| 已见题 | 助手通过 | P95 | full+coverage Recall@5 | 检索正确拒答 | 检索误拒 |
|---|---:|---:|---:|---:|---:|
| [dev](../agent_v2/report-dev-v11pre3.md) | 42/42 | 9.5 秒 | 0.955 | 11/11 | 0/41 |
| [holdout](../agent_v2/report-holdout-v11pre3.md) | 36/36 | 8.3 秒 | 0.985 | 4/4 | 0/33 |
| [第一套](../blind/report-agent-blind-v11pre3.md) | 81/90 | 16.6 秒 | 0.886 | 10/11 | 1/19 |
| [第二套 D](../ablation/report-blind2-v11pre3.md) | 61/90 | 20.4 秒 | 1.000 | 19/19 | 0/11 |

- 149 道检索题，7 种配置，1043 条记录。与 reliability3 逐题逐配置比对，前五条资料的 ID 和顺序均一致。详见 [dev](../retrieval/report-dev-v11pre3.md)、[holdout](../retrieval/report-holdout-v11pre3.md)、[第一套](../blind/report-retrieval-blind-v11pre3.md)、[第二套](../blind2/report-retrieval-blind2-v11pre3.md)。
- 助手 86 题各 3 次，258 个独立追踪 ID，Token 对账 258/258。第一套从 84/90 降至 81/90。a07 三次澄清未复述目标名称，均未通过关键词检查。第二套从 62/90 到 61/90，正确拒答 5/12 → 9/12，部分处理 23/27 → 21/27，严格误拒 5/51 → 5/51。c28 三次都没有修改操作，但一次只给出固定拒答。以上属于回归观察，不声称因果或统计显著。
- 已授权一次本地增额 $2。回归开始前 $2.760564，结束后 $1.202254，差额 $1.558310 与用量记录一致。按同一平均费用推算 288 次约 $1.74，缺约 $0.54，实际取决于问题和工具轮次。中途余额耗尽会使整轮无效，执行前应核实余量及授权。网关账本金额不代表供应商结算。

## 冻结与执行前检查

- [出题和冻结协议](PROTOCOL.md)、[预注册分析方案](ANALYSIS_PLAN.md)、[标注说明](LABELING.md)。本轮主代理在回归结束后读题标注。原题和含原文的两份 JSONL 保留在本机，不能仅靠 Git 还原。评测前不再根据这些题修改代码、阈值或评分规则。
- 48 道助手题分为 18 道可答、25 道部分可答、5 道应拒答。检索题中 12 道有直接依据、36 道应返回空。画像各占 6 道。应拒答助手题仅 5 个独立配对单位，检索题拒答占比 75%，按分项指标解释，不外推实际流量分布。
- 运行器演练使用合成题，六个离线测试通过。只允许 A、D 每题交替顺序各 3 次，检索只比较 full 和 full+coverage。各配置先清空知识服务专用缓存并检查为空。鉴权或余额不足停止，普通超时及服务端错误保留为失败。主要终点及门控使用未四舍五入的置信区间边界。
- 4173 默认模式已恢复。未来正式运行前复核网关价格、余额、日期和资料有效期，确认 API 构建一致。只在助手对照试验窗口启用 TRAVEL_EVAL_OVERRIDES，结束或异常时关闭并重载反向代理。不要执行面向第二套的 ablation.sh。原始结果不可覆盖。第三套结果出现后只做报告，不再针对题目调参。

以下命令在仓库根目录执行，只核验文件、请求结构与合成数据，不启动模型或检索。

```sh
set -e
backend/.venv/bin/python -B evaluation/blind3/prepare.py
backend/.venv/bin/python -B evaluation/blind3/test_protocol.py
backend/.venv/bin/python -B evaluation/ablation/run.py --set blind3 --check
git diff --exit-code "$(cat evaluation/blind3/evaluation.commit)" -- backend/app knowledge deploy evaluation/ablation/run.py evaluation/retrieval/run.py evaluation/agent_v2/run.py evaluation/agent_v2/currency.py evaluation/run.py
(cd evaluation/blind3 && shasum -a 256 -c protocol.sha256 questions.raw.sha256 agent.sha256 retrieval.sha256)
```
