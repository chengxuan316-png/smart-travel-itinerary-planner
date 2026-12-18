# 本机私有预览（Docker Compose）

在 `deploy/` 目录运行。依赖 Docker Compose、Node，以及已经 `npm install` 过的 `frontend/`。只监听 127.0.0.1，没有公网身份验证，不要直接暴露到公网。

```sh
sh models.sh                         # 首次约下载 1.17 GB：BGE-M3 与 BGE-Reranker（ONNX），按固定版本和 SHA-256 校验
sh prepare.sh                        # 生成本地数据库口令 pgpass、校验东京资料摘要、构建前端到 frontend/dist
docker compose up -d --build --wait
curl http://127.0.0.1:4173/api/health
```

访问 http://127.0.0.1:4173/ 。停止用 `docker compose down`（保留数据卷）。

`sh prepare.sh` 会按 [.env.example](.env.example) 首次创建私有 `deploy/.env`。已有卷必须单独轮换数据库和 Grafana 账户密码，不能只替换环境文件。保留 `pgpass` 与已有卷。Google 位置数据与地图的使用限制见 [第三方说明](../THIRD_PARTY.md)。

## 服务

| 服务 | 作用 |
|---|---|
| web | Nginx：前端静态文件、同源 `/api` 反代、按 IP 限流，只接受 localhost 的 Host |
| api | FastAPI 后端，运行时读取 `backend/.env` |
| knowledge | 东京资料检索：BGE-M3 向量（pgvector）+ BM25 + RRF + BGE-Reranker，Redis 缓存 |
| db / cache | pgvector 与 Redis，只在内部网络 `search` 上 |

- 模型请求默认经宿主机上的 Java 网关：`host.docker.internal:8080/v1`，可用 `TRAVEL_GATEWAY_URL` 覆盖。网关停了，自然语言解析会降级，助手不可用。也可以用 `gateway` profile 把网关一起起在这份 Compose 里（见下文）。
- 限流：规划、攻略、助手、检索、雨天预览、天气、预算共享每 IP 每分钟 12 次（突发 +5），其余 API 每秒 15 次（突发 +50）。
- 前端只读取 `frontend/.env.local` 里公开的 `pk.` 地图令牌。不要分享 Docker 环境变量、完整的 `docker compose config` 输出或日志。
- `pgpass` 是持久库的本机口令，随数据卷保留；`models/` 和 `pgpass` 都不进 git。
- knowledge 服务启动时只给新增或文本有变化的记录生成向量，并删掉已移除的记录。更新数据库或 API 后如果代理返回 502，执行 `docker compose restart web`。

## 全链路监控

一条助手请求经过旅行后端、网关、模型三段。三处数据用同一组 ID 串起来：

| 看什么 | 在哪 | 用哪个 ID |
|---|---|---|
| 每一步花了多久 | Tempo（网关的 `monitoring` profile） | trace_id：旅行后端生成，经 `traceparent` 传给网关，网关的 span 挂在同一棵树下 |
| 网关日志、用量表里的那次调用 | 网关日志 / `GET /admin/keys/{id}/usage` | X-Request-Id：助手回复的 `gateway_request_ids` |
| 一轮花了多少 Token 和钱 | Grafana 看板 | 旅行端 `travel_assistant_tokens_total` 与网关 `gateway_tokens_total` 同标签对账，费用只认网关的 `gateway_cost_micros_total` |

旅行后端每轮还会记一行日志，把这三样放在一起：`assistant turn: … trace=… gateway_requests=… tokens=…`。

启动顺序（网关代码不改，只用它已有的开关）：

```sh
# 1. 网关的 Tempo（收 OTLP :4318，查询 :3200）
cd ~/llm-gateway && docker compose --profile monitoring up -d tempo
# 2. 网关本身，打开调用链导出
TRACING_EXPORT=true ./mvnw spring-boot:run
# 3. 旅行项目 + Prometheus + Grafana，后端把 span 发到同一个 Tempo
cd ~/smart-travel-itinerary-planner/deploy
TRAVEL_OTLP_ENDPOINT=http://host.docker.internal:4318 docker compose --profile monitoring up -d --build --wait
```

Grafana（127.0.0.1:3001，匿名只读）里的 “Travel planner · 全链路” 看板：

- 第一行：助手单轮 P50/P95（每个样本点带 trace_id，点开直接进 Tempo），网关单次调用 P95 和首 Token，一轮里等模型、跑求解器各占多少，每轮模型调用次数，失败切换和错误率。
- Token 与费用：旅行端记录和网关计费并排，对账差额（应接近 0），近 1 小时费用、每轮平均费用、按模型的每小时费用。
- 助手与工具：停止原因、各工具按结果码、工具失败占比、检索为空占比、搜索达到单轮上限的次数。
- 服务：旅行 API 请求和 5xx、求解器 P95、网关请求按结果、在途请求和熔断、抓取状态。
- 最近 20 轮助手调用链（Tempo 查询）。

Prometheus（127.0.0.1:9091）抓旅行后端 `api:8000/metrics` 和网关 `/actuator/prometheus`（宿主机的和 `gateway` profile 的两个目标，只会有一个在线）。开了 exemplar 存储，才能从延迟点到 trace。`/metrics` 不经 Nginx，浏览器访问不到；标签只用路由模板、模型、工具名和错误码，不含用户输入。

**估算费用**：网关按配置里的单价记账，`deepseek-flash` 在网关仓库里没有填单价。不改网关源码，在 IntelliJ 的网关运行配置里加一个环境变量，Spring 启动时合并进配置：

```
SPRING_APPLICATION_JSON={"gateway":{"models":{"deepseek-flash":{"input-price":0.30,"output-price":1.20}}}}
```

这是 DeepSeek 官方价格页上 deepseek-flash 的高峰、未命中缓存单价（美元 / 百万 Token，2026-12-13 查）。缓存命中和非高峰时段实际只有一半甚至更低，所以看板和评测里的金额都标为“估算”，是上限。重启网关后用 `curl -H "X-Admin-Token: …" :8080/admin/models` 确认 `deepseek-flash` 的 `inputPrice`。如果它的 `source` 不是配置文件而是管理接口建的动态路由，单价要在管理接口里改。

网关耗时占比按“所有经网关的调用”算：有别的客户端同时用网关时会偏大，对账差额也会为正。

## 网关一起起（可选）

网关代码不改，直接用它仓库里的 Dockerfile 构建，库和缓存是这份 Compose 里单独的 `gateway-db`、`gateway-cache`，和你手动运行的网关互不影响。密钥只在终端里设：

```sh
# 将厂商密钥通过私有环境传入，管理令牌使用本机生成值
export GATEWAY_ADMIN_TOKEN=$(sed -n 's/^GATEWAY_ADMIN_TOKEN=//p' .env)
TRAVEL_GATEWAY_URL=http://gateway:8080/v1 docker compose --profile gateway up -d --build --wait
curl -s -X POST http://127.0.0.1:8090/admin/keys -H "X-Admin-Token: $GATEWAY_ADMIN_TOKEN" \
     -H 'Content-Type: application/json' -d '{"name":"travel","balanceUsd":5}'
```

新库里没有旧密钥，要把上面返回的 `key` 写进 `backend/.env` 的 `LLM_GATEWAY_KEY`，再 `TRAVEL_GATEWAY_URL=http://gateway:8080/v1 docker compose --profile gateway up -d api`。网关源码位置默认 `../../llm-gateway`（相对 `deploy/`），可用 `GATEWAY_REPO` 指定。

## 东京资料的审核流程

后端和检索服务共用 `backend/app/tokyo.json`，只接受人工核对过的版本：`checked` 是核对日，`expires` 是东京时间首次停用日。复核官网、日期、别名和内容安全后，更新摘要再重建：

```sh
shasum -a 256 ../backend/app/tokyo.json | cut -d' ' -f1 > ../knowledge/approved.sha256
docker compose up -d --build --wait knowledge api
```

摘要只能挡住未经复核的改动，挡不住审核时漏掉的指令。不要把外部网页直接拼进提示词。

地区（`areas`：上野、浅草、新宿、涩谷、原宿、银座、六本木、两国、丰洲）也是数据：问题提到地区，就代表该地区已审核的场馆和资料；雨天只取其中的室内场馆。场馆的 `related` 表示同一综合体或同一园区（晴空塔与墨田水族馆、上野公园与园内的博物馆和动物园等），提到一个，另一个的资料也能被检索到。日历、票价、别名都是数据：`venues` 里每个场馆写每周休息日、节假日顺延、季节和节假日前夜的营业时间、按日期的例外和分档票价，节假日表来自[日本内阁府](https://www8.cao.go.jp/chosei/shukujitsu/gaiyou.html)（到 2027 年底）。加新地点只改 `tokyo.json`，不改代码；每条都带来源和核对日，只在有效期内生效。`walking`（少/中/多）和 `audience` 是编辑按场馆布局给的判断，不来自官网，抽查时一并看。

## 功能说明

- **日期和雨天预览**：Trip assistant → Dates & rainy days，选出发日期和需要优先室内的天数，Preview changes 只预览，Use this plan 才采用。是否下雨由用户设置；这个入口直接调用求解器，不经过模型。地点之间的换乘不保证全程室内。
- **天气**：查询东京市中心的 [Open-Meteo](https://open-meteo.com/en/docs) 预报，最多 16 天；成功缓存 10 分钟，网络错误或 5xx 最多重试一次，失败后暂停 30 秒，429 不立即重试。免费端点只用于个人非商业预览，公开前复核[使用条件](https://open-meteo.com/en/terms)。
- **预算**：按日元计算。餐饮、交通按每天每位成人，住宿按整组每晚，夜数 = 天数 − 1。只计入能核对的门票，未报价项目单独列出，不含机票、购物和特展，不实时查价。只有用户在对话里给出汇率时才折算人民币，并注明汇率来自用户。
- **同行人步行限制**：同行人可设 Walking（Any / Some / Little）。东京已审核场馆按 `walking` 排除超出限制的地点，除非有人点名要去；助手排完带日期或步行限制的行程会调用 `validate_itinerary` 复查闭馆、最后入场和步行。
- **偏好**：只有点 Save preferences 才写入浏览器 localStorage，之后的对话会把它发给后端和模型；可在同一面板更新或删除。对话只发送最近 8 条历史。
- **撤销**：最近一次已应用的助手修改可以 Undo this change，只在当前页面、当前行程保留一个撤销点。和后来的修改冲突时停止撤销，保留最新计划。
- **单轮用量上限**：`AGENT_TOKEN_BUDGET`（默认 90000）限制一条助手消息内所有主模型轮次。调用前按中日韩字符各 1、其他字符每 3 个 1 再加 25% 预估（旧规则按 UTF-8 字节，会把中文多算两倍），调用后用网关报告的实际用量替换，超限返回 `token_limit` 并保留原计划。
- **上下文压缩**：同一轮里只保留最新一次 `plan` / 预览 / 校验结果；估算超过 12000 Token 时，较早的地点搜索只留 id 和名称。知识库证据不压缩（回答要引用）。历史只发最近 8 条，前 4 条超过 400 字的截断。

评测和实验见 [evaluation/README.md](../evaluation/README.md)。

## 证据校验开关

`api` 服务读取三个变量（`backend/app/stages.py`）：

- `TRAVEL_EVIDENCE_COVERAGE`（默认 `true`）：检索阶段的证据覆盖检查；
- `TRAVEL_FACT_CHECK`（默认 `true`）：生成后的事实一致性校验；
- `TRAVEL_EVAL_OVERRIDES`（默认 `false`）：设为 `true` 时，每个请求可以用 `X-Eval-Config: A|B|C|D` 选择配置。这个开关只在消融评测时打开（`evaluation/ablation.sh`）。

`/api/health` 的 `evidence` 字段会显示当前设置。Grafana 可以查询 `travel_fact_checks_total{outcome}` 和 `travel_knowledge_lookups_total{outcome="uncovered"}`。
