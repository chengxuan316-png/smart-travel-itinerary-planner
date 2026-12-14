# 运行（只跑一次）

在本机预览已经是最新代码的前提下（`evaluation/regression.sh` 会先部署），从仓库根目录运行：

```sh
python3 evaluation/retrieval/run.py --split blind
backend/.venv/bin/python evaluation/agent_v2/run.py --split blind --repeat 3
```

运行前会校验 `agent.sha256` / `retrieval.sha256`，结果写入本目录的 `results-*` 和 `report-*`，已有结果时拒绝覆盖。
