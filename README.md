# 智能旅行计划

[![持续集成](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/actions/workflows/ci.yml)

在地图上选好想去的地方，生成多日行程，再通过拖动站点或与助手对话调整安排。助手把自然语言需求转成规划约束，求解器根据营业时间、交通耗时和固定到达时间，排出每天的路线。

**React · TypeScript · Mapbox · FastAPI · KMeans · OR-Tools · PostgreSQL / pgvector · Redis · OpenTelemetry**

[产品截图](#产品截图)｜[Agent 评测](evaluation/blind3/RERUN.md)｜[工具权限](V1.1.md#整轮操作权限)｜[跨服务追踪](deploy/README.md#全链路监控)｜[系统架构](#系统架构)

[快速开始](#快速开始) · [配置说明](#配置说明) · [评测结果](#评测结果) · [测试与验证](#测试与验证) · [相关文档](#相关文档)

当前的 [v1.1 开发版](V1.1.md)支持本机私有预览。[v1.0.0 标签](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/tree/v1.0.0)保留了上一版代码和对应的部署配置。

## 产品截图

以下截图来自本机运行的同一份东京三日行程。点击图片可查看原图。

### 地图与多日行程

三天共 15 站。地图用三种颜色区分每天的路线，左侧时间线列出每站的到达时间、停留时长和下一段交通方式。

![东京三日游地图，左侧为明治神宫、代代木公园和竹下通等站点的时间线](docs/screenshots/tokyo-itinerary.png)

### 多轮对话与修改预览

先问第一天几点出发，得到 09:00 后再要求推迟一小时。助手展示新旧时间和调整后的站点顺序，用户可以采用预览或保留原计划。

![助手把第一天的起止时间从 09:00–13:58 调整为 10:00–14:57，等待用户确认](docs/screenshots/agent-preview.png)

### 景点问答与证据

询问东京国立博物馆的开放时间，助手在回答中标出引用编号。下方的资料链接和核验日期方便用户复查原文。

![东京国立博物馆开放时间问答及对应的来源链接和核验日期](docs/screenshots/knowledge-sources.png)

地图来自 [© Mapbox](https://www.mapbox.com/about/maps/) · [© OpenStreetMap](https://www.openstreetmap.org/copyright) · [地图反馈](https://www.mapbox.com/map-feedback/)

## 系统架构

```mermaid
flowchart TD
    UI["React 地图与每日时间线"] <--> API["FastAPI 后端"]
    API --> Planner["筛选候选地点并排序"]
    Planner --> Cluster["KMeans 按天分组"]
    Cluster --> Solver["OR-Tools 按时间窗排程"]
    Solver --> Plan["每日行程与未排入的地点"]
    Plan --> UI
    API --> Agent["行程助手与工具权限检查"]
    Agent -->|提出规划约束| Planner
    Agent <--> Search["东京知识检索服务"]
    Search --> Index[("pgvector、BM25 与 Redis")]
    Agent <--> Gateway["Java 大模型网关"]
    Gateway <--> Models["模型服务商"]
    API <--> Trips[("SQLite 行程版本记录")]
```

### 从选点到排程

- **选择地点**。从内置的东京地点中收藏必去景点，选用推荐的一日路线，或从攻略里导入地点。同行者可以分别填写兴趣和旅行节奏。
- **生成行程**。KMeans 把距离较近的地点分到同一天，OR-Tools 根据交通耗时和时间窗安排游览顺序。时间线会标明等待时间、各段交通耗时，以及某个地点没能排入行程的原因。
- **调整计划**。可以移动站点、修改停留时长、设置酒店和用餐偏好，或固定到达时间。还可以预览雨天备选行程，按日元估算旅行预算。
- **多人协作**。查看链接和编辑链接分别控制访问权限。多人同时编辑时，系统通过三方合并保留互不冲突的修改，并提示同一字段上的冲突。

### 助手能修改哪些内容

> 浅草寺第一天上午 10 点的门票还有吗？

[整轮权限检查](backend/app/agent/turn_authority.py)会把识别出的余票查询设为只读。模型只能看到查询工具。即使模型仍然请求修改行程，后端也会丢弃本轮草稿并返回原行程。已经完成的模型调用仍计入用量。

| 用户请求 | 系统处理方式 |
| --- | --- |
| 移动原行程中没有的景点 | 丢弃本轮草稿，先询问是否添加。 |
| 固定某个景点的到达时间 | 同时核对排程意图、景点、日期和精确时刻，再展示预览。固定时间只影响本地行程。 |
| 新增、删除、替换或移动站点 | 展示候选方案，等待用户确认。 |
| 将某一天的出发时间推迟整数小时 | 只有改动与指令一致、其他约束和站点保持不变，且客户端行程版本仍一致时，才允许自动应用。 |

权限检查使用中英文规则，仍可能漏判有歧义的表达和复合指令。请在确认前核对变更清单。应用不提供代购门票或代订场馆的服务。

### 知识检索与模型调用

[东京知识库](backend/app/tokyo.json)收录 102 条经审核的资料，每条都标有来源和有效期。[检索服务](knowledge/server.py)结合 BGE-M3 向量检索和 BM25 关键词检索，通过倒数排名融合（RRF）合并候选结果，再用 BGE-Reranker 重排，并将结果缓存在 Redis 中。

[证据覆盖检查](knowledge/coverage.py)会核对资料是否涉及用户所问的地点、具体属性或交通路线。生成回答后，系统再做一次事实校验。

接入[大模型网关](https://github.com/chengxuan316-png/llm-gateway#readme)后，需求解析、攻略导入和助手对话都通过网关调用模型。工具执行、路线求解和上游重试可以在同一条调用链中查看，每个网关请求 ID 都能关联到相应的用量记录。每条助手消息默认最多执行 8 轮工具调用，Token 预算为 90,000。

## 快速开始

### 本地运行前后端

准备 Python 3.11、Node.js 20.19+ 或 22.12+ 和 npm。**不配置 API 密钥也能生成东京行程并查看列表。** 地图需要 Mapbox 公开令牌，助手需要接入网关。要使用东京知识检索服务，请按下方 Docker 预览步骤启动。

在第一个终端从仓库根目录启动后端。

```bash
cd backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m uvicorn app.main:app --reload
```

在第二个终端从仓库根目录启动前端。

```bash
cd frontend
npm ci
npm run dev
```

打开[本地旅行计划页面](http://localhost:5173)，或直接调用接口生成东京五日游。下面的请求使用本地规则解析器可以识别的英文示例，偏好轻松的节奏、咖啡馆和寺庙。

```bash
curl -fsS http://localhost:8000/api/itinerary \
  -H 'Content-Type: application/json' \
  -d '{"text":"Tokyo, relaxed pace, cafes and temples","days":5}'
```

`days` 决定行程天数。这个请求应返回 5 条 `day_plans` 记录。`meta` 字段会列出每天使用的求解器，并说明交通耗时来自路线服务还是距离估算。

### 使用 Docker 在本机预览

准备 Docker Compose v2、Node.js、npm、`curl`、`openssl` 和 `shasum`。在仓库根目录执行以下命令，安装前端依赖并补齐缺失的本地配置文件。

```bash
(cd frontend && npm ci)
test -f backend/.env || cp backend/.env.example backend/.env
test -f frontend/.env.local || cp frontend/.env.example frontend/.env.local
```

在 `frontend/.env.local` 中，将 `VITE_MAPBOX_TOKEN` 设置为以 `pk.` 开头的公开令牌。预览构建会检查令牌前缀。首次运行需下载约 1.17 GB 的检索模型，脚本会校验文件摘要。

```bash
cd deploy
sh models.sh
sh prepare.sh
docker compose up -d --build --wait
curl -fsS http://127.0.0.1:4173/api/health
```

打开[本机私有预览](http://127.0.0.1:4173)。Nginx 提供前端静态文件并限制 API 请求频率。服务只监听本机回环地址，未配置公网登录认证，请勿直接对外开放。在 `deploy/` 目录执行 `docker compose down` 可停止服务并保留数据卷。

## 配置说明

参考[后端配置示例](backend/.env.example)、[前端配置示例](frontend/.env.example)和[部署配置示例](deploy/.env.example)。预览准备脚本会在首次运行时生成本地密码。请将私有配置和 `deploy/pgpass` 与对应的数据卷一同保管。已有数据库和 Grafana 账户需要单独修改密码。

| 配置项 | 设置位置 | 用途 |
| --- | --- | --- |
| `VITE_MAPBOX_TOKEN` | [`frontend/.env.local`](frontend/.env.example) | 渲染地图。浏览器端只能使用公开令牌。 |
| `MAPBOX_TOKEN` | [`backend/.env`](backend/.env.example) | 调用 Matrix API 获取交通耗时。未配置时根据距离估算。 |
| `GOOGLE_PLACES_API_KEY` | `backend/.env` | 启用在线地点搜索。使用 Mapbox 界面时请留空，详见[数据和地图使用限制](THIRD_PARTY.md)。 |
| `LLM_GATEWAY_KEY` | `backend/.env` | 网关签发的虚拟密钥。厂商密钥保留在网关侧。 |
| `LLM_GATEWAY_URL` | 本地开发时的 `backend/.env` | 网关与后端在同一台主机上时，设为 `http://localhost:8080/v1`。 |
| `LLM_MODEL`、`AGENT_MODEL` | `backend/.env` | 选择模型别名。助手需要支持工具调用的模型，未单独指定时沿用 `LLM_MODEL`。 |
| `TRAVEL_GATEWAY_URL` | Compose 环境变量 | 默认值为 `http://host.docker.internal:8080/v1`。使用 `gateway` 配置组时改为 `http://gateway:8080/v1`。 |

[部署指南](deploy/README.md)介绍了如何一并启动网关、配置监控、审核资料和设置到期提醒。Compose 默认从同级目录 `llm-gateway` 构建网关。使用真实模型、地图和地点服务可能产生费用。

## 评测结果

[第三套助手评测](evaluation/blind3/RERUN.md)在[同一构建版本 `2ec8a4e`](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/commit/2ec8a4e03196a5f76f335cabd3d2766448cd4bb0)上对比了两组配置。两组都使用知识检索，D 组额外开启证据覆盖检查和生成后事实校验。共 48 道题，每题每组运行 3 次，合计 288 次助手请求。

| 指标 | A 组 · 仅开启检索 | D 组 · 同时开启两项校验 |
| --- | ---: | ---: |
| 任务成功率 | 96/144（66.67%） | 108/144（75.00%） |
| 正确拒答次数 | 11/15 | 14/15 |
| 符合部分回答规则的次数 | 55/75 | 56/75 |
| 单次助手请求延迟 P95 | 19.9 秒 | 19.7 秒 |
| 单次助手请求平均 Token 用量 | 22,075 | 22,977 |

在这套题上，**任务成功率提高了 8.33 个百分点**。以 48 道题为配对单位，使用 Bootstrap 重采样 10,000 次，得到的 95% 置信区间为 **+0.69 至 +15.97 个百分点**。应拒答的独立题目只有 5 道，现有证据不足以证明无依据作答显著减少。

- **出题与标注**。独立子代理在隔离上下文中出题，项目方负责[标注和评分规则](evaluation/blind3/LABELING.md)，未经过独立人工复标。
- **执行记录**。[首次执行](evaluation/blind3/RESULTS.md)在第 241 次请求时中止，原因是预算保护提前返回时遗漏了实验组名。表中仅统计[按修订方案完整重跑](evaluation/blind3/AMENDMENT.md)的数据。系统此前已经处理过这批题目，[后续权限修复](V1.1.md)也不在本次评测范围内。
- **检索取舍**。在另一套 48 道检索题上，开启覆盖检查后，对 36 道缺乏依据的问题，正确返回空结果的次数从 15/36 增至 24/36，Recall@5 从 75.0% 降至 66.7%。更严格的过滤也会误删有用资料。

## 测试与验证

[GitHub Actions](https://github.com/chengxuan316-png/smart-travel-itinerary-planner/actions/workflows/ci.yml) 在推送到 `main` 或提交拉取请求时，分别运行后端离线测试、前端静态检查和生产构建。后端测试允许本机回环连接，拦截对外的域名解析和 TCP 连接。测试不需要模型密钥，实际通过数见每次运行的摘要。

安装本地依赖后，从仓库根目录运行离线检查。

```bash
(cd backend && .venv/bin/python -m pytest -m "not live")
(cd frontend && npm run lint && npm run build)
```

[整轮权限测试](backend/tests/test_turn_authority.py)主动模拟模型误调用工具。[浏览器测试](e2e/turn-authority.cjs)覆盖桌面和手机宽度下的预览、确认、放弃和撤销。[跨项目故障切换测试](e2e/gateway_failover.py)模拟主上游返回 503，验证只有首轮切到备用上游、移动操作只执行一次、每轮模型调用只生成一条用量记录。

运行实验前请阅读[评测指南](evaluation/README.md)。部分脚本即使不带 `--live` 参数，也会发起付费模型请求。

## 相关文档

| 主题 | 资料 |
| --- | --- |
| 行程规划 | [前端](frontend/src/) · [优化算法](backend/app/optimization/) · [助手工具](backend/app/agent/) · [本地地点数据](data/tokyo_pois.json) |
| 部署与运维 | [本机私有部署](deploy/README.md) · [知识库变更记录](knowledge/history.jsonl) · [调用链验证](e2e/trace_check.py) |
| 评测与复核 | [分析方案](evaluation/blind3/ANALYSIS_PLAN.md) · [重跑结果](evaluation/blind3/RERUN.md) · [部分回答复核](evaluation/blind3/PARTIAL_REVIEW.md) |
| 版本记录 | [v1.1 变更](V1.1.md) · [v1.0.0 实验结论](evaluation/FINAL.md) · [冻结版部署](deploy/release-v1/README.md) |
| 设计与实现 | [架构与面试题库](INTERVIEW.md) · [求解器示例](backend/scripts/) · [早期模型对比](backend/evals/results/SUMMARY.md) |
| 发布准备 | [第三方材料与许可](THIRD_PARTY.md) · [依赖清单](DEPENDENCIES.md) |
