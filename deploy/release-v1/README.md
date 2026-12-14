# v1.0.0 本机私有预览

旅行仓库标签 `v1.0.0`，宿主机 Java 网关参考提交 `3ac3504ecf750d6ad59be8a86f69138fcefaf919`。网关由独立仓库管理。先在 8080 启动网关并配置 deepseek-flash，再从干净的旅行仓库副本根目录执行。需要 Docker Compose、Node/npm、OpenSSL 和 shasum。

```sh
git switch --detach v1.0.0
cp -n backend/.env.example backend/.env
cp -n frontend/.env.example frontend/.env.local
```

在 backend/.env 填入旅行虚拟密钥 LLM_GATEWAY_KEY，并将 LLM_MODEL 和 AGENT_MODEL 均设为 deepseek-flash。在 frontend/.env.local 设置公开的 VITE_MAPBOX_TOKEN（pk. 开头）。不要提交密钥和本机口令。

```sh
set -e
(cd frontend && npm ci)
cd deploy
shasum -a 256 -c release-v1/SHA256SUMS
sh models.sh
sh prepare.sh
export TRAVEL_GATEWAY_URL=http://host.docker.internal:8080/v1
export TRAVEL_RERANK_THRESHOLD=-2.25
export TRAVEL_EVIDENCE_COVERAGE=true TRAVEL_FACT_CHECK=true TRAVEL_EVAL_OVERRIDES=false
export TRAVEL_OTLP_ENDPOINT=http://host.docker.internal:4318
docker compose -f compose.yaml -f release-v1/images.yaml --profile monitoring config -q
docker compose -f compose.yaml -f release-v1/images.yaml --profile monitoring up -d --build --wait
curl -fsS http://127.0.0.1:4173/api/health
```

确认 status 为 ok，coverage 和 fact_check 为 true，eval_overrides 为 false。浏览器打开 [4173](http://127.0.0.1:4173/)。Tempo 需在网关侧启动，详见[监控说明](../README.md)。停止时使用同一组 Compose 文件与 profile 执行 down，保留数据卷。不要在已有预览运行时并行启动同名项目。

覆盖文件固定五个公共镜像摘要，两份发布 Dockerfile 用运行容器导出的版本约束安装 Python 依赖。前端用 package-lock.json，模型和东京资料沿用摘要校验。Python 基础镜像仍为 3.11-slim，外部模型、实时服务、密钥及历史数据卷未封存，不能保证逐字相同的模型回复或二进制构建。
