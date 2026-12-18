# 评测与实验

源码分发仅包含审核后的汇总、测试输入与工具。原始回复、调用记录、账单与请求级结果仅在私有环境保存。依赖这些文件的复算脚本需使用本地结果。

**v1.1** [第三套助手修订后重跑](blind3/RERUN.md)已完成 288 次，保留[首次中止与检索结果](blind3/RESULTS.md)。[修订记录](blind3/AMENDMENT.md)仅允许这一次重跑。ablation 目录的 blind3 结果对应修订后构建。

[部分回答事后逐条复核](blind3/PARTIAL_REVIEW.md)覆盖 D 组仅因部分回答判定失败的 6 次请求。未调整冻结评分。

**v1.0.0** 请先看[统一结果表](FINAL.md)。下方是早期及分项实验。部分脚本无需 `--live` 也会产生真实费用，例如 `ablation.sh` 和 `regression.sh`。

命令在仓库根目录运行，Python 用 `backend/.venv`。带 `--live` 的命令会通过网关消耗真实模型额度，需要先按 [deploy/README.md](../deploy/README.md) 启动本机预览。各轮结果见 [REPORT.md](REPORT.md)。

## Agent 评测

原有 42 条用例用 `backend/scripts/eval_agent.py`。新增 40 条开发用例（`dev.jsonl`）和 20 条留出用例（`holdout.jsonl`）用 `evaluation/run.py`，默认只校验输入。

```sh
backend/.venv/bin/python evaluation/run.py
backend/.venv/bin/python evaluation/run.py --live v3-fare-48 v3-budget-two v3-rain-second v3-weather-now
python3 evaluation/summary.py                    # 离线复算开发集统计
python3 evaluation/summary.py --split holdout    # 离线复算留出集统计
```

判定检查工具是否成功、必要参数、计划字段变化、预览、来源域名和指定的回答片段。关键词匹配不能证明每句回答正确，结构校验不计入任务成功率。

留出集已经完成[首次独立评测](holdout-report.md)，失败的两题修复后已属于已见样本，后续只作回归；新的泛化评估要另备未见样本。复跑全套：

```sh
run_dir=$(mktemp -d evaluation/work/eval.XXXXXX)
backend/.venv/bin/python evaluation/run.py --live all --audit "$run_dir/audit.jsonl" > "$run_dir/run.log"
python3 evaluation/summary.py --log "$run_dir/run.log" --audit "$run_dir/audit.jsonl"
```

最后一步会覆盖开发集结果和报告，先保留需要比较的版本。

## 第二轮

- 助手：[agent_v2/README.md](agent_v2/README.md)，带父母五日游场景，每题 3 次，含引用数字核对和网关实际费用。
- 检索：[retrieval/README.md](retrieval/README.md)，102 条资料上的新题集与六种配置消融。

## 检索（第一轮）

在本机预览里运行（不读写线上索引）：

```sh
cd deploy
docker compose exec -T knowledge python - < ../knowledge/evaluate.py
docker compose exec -T knowledge python - < ../knowledge/checks.py
```

逐题输出在 `logs/`。

## 路线与网关故障实验

实际模型输出不随源码发布。路线实验默认复用 `routes/` 里保存的模型输出，不调用模型；缓存缺失且显式加 `--generate` 才经本机网关生成。故障实验需要 Java 21、Docker 和已经构建好的网关 JAR（默认 `~/llm-gateway/target`，可用 `GATEWAY_REPO` 指定），会启动临时数据库和独立的回环网关，结束后自动清理。

```sh
LOKY_MAX_CPU_COUNT=2 PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python evaluation/routes.py
LOKY_MAX_CPU_COUNT=2 PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python evaluation/faults.py
```

跨服务追踪先在独立目录构建当前网关源码，不重启日常网关，不需要模型密钥：

```sh
mkdir -p evaluation/work/trace-gateway
rsync -a --delete ~/llm-gateway/src/ evaluation/work/trace-gateway/src/
cp -R ~/llm-gateway/.mvn ~/llm-gateway/mvnw ~/llm-gateway/pom.xml evaluation/work/trace-gateway/
(cd evaluation/work/trace-gateway && ./mvnw -o -DskipTests clean package)
LOKY_MAX_CPU_COUNT=2 PYTHONDONTWRITEBYTECODE=1 backend/.venv/bin/python evaluation/faults.py --trace
```

结果写入 `trace-results.json`，只保留聚合状态、工具耗时、每轮用量和模拟费用。

## 浏览器与在线检查

```sh
python3 evaluation/live/check_live.py              # 加 --agent 会调用真实模型
python3 evaluation/live/smoke.py
(cd evaluation && npm install playwright-core && mkdir -p out && node ui/ui-check.cjs)
```

## 记录的来源

`provenance/` 保存首次留出评测时的原始补丁和文件（开发早期以补丁形式维护），用于核对 `baseline.sha256` 和 `first-run.sha256`：

```sh
cd evaluation/provenance && shasum -a 256 -c ../baseline.sha256 && shasum -a 256 -c ../first-run.sha256
```
