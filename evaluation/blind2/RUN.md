# 运行（每种配置只跑一次）

从仓库根目录运行（需要网关在 :8080 运行，余额充足）：

```sh
export GATEWAY_ADMIN_TOKEN=...  GATEWAY_KEY_ID=...   # 只在当前终端设置
sh evaluation/ablation.sh              # 检索 + A/B/C/D 消融，结束后恢复默认部署
sh evaluation/ablation.sh regression   # 另外用默认配置（双阶段都开）回归 dev、holdout 和第一套盲测
```

- 检索部分写入 `results-retrieval-blind2.jsonl` 和 `report-retrieval-blind2.md`，里面包括 `full` 和 `full+coverage` 两种配置的对比。
- 消融部分写入 `../ablation/results-blind2.jsonl` 和 `../ablation/report-blind2.md`。

两个运行器都会先校验 `*.sha256`，已经有结果时拒绝覆盖。
