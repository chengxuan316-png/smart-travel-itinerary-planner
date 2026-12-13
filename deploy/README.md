# 本机私有预览（Docker Compose）

在 `deploy/` 目录运行。依赖 Docker Compose、Node，以及已经 `npm install` 过的 `frontend/`。只监听 127.0.0.1，没有公网身份验证，不要直接暴露到公网。

```sh
sh models.sh                         # 首次约下载 1.17 GB：BGE-M3 与 BGE-Reranker（ONNX），按固定版本和 SHA-256 校验
sh prepare.sh                        # 生成本地数据库口令 pgpass、校验东京资料摘要、构建前端到 frontend/dist
docker compose up -d --build --wait
curl http://127.0.0.1:4173/api/health
```

访问 http://127.0.0.1:4173/ 。停止用 `docker compose down`（保留数据卷）。

## 服务

| 服务 | 作用 |
|---|---|
| web | Nginx：前端静态文件、同源 `/api` 反代、按 IP 限流，只接受 localhost 的 Host |
| api | FastAPI 后端，运行时读取 `backend/.env` |
| knowledge | 东京资料检索：BGE-M3 向量（pgvector）+ BM25 + RRF + BGE-Reranker，Redis 缓存 |
| db / cache | pgvector 与 Redis，只在内部网络 `search` 上 |

- 模型请求经宿主机上的 Java 网关：`host.docker.internal:8080/v1`，可用 `TRAVEL_GATEWAY_URL` 覆盖。网关不在这份 Compose 里，需要另外运行。网关停了，自然语言解析会降级，助手不可用。
- 限流：规划、攻略、助手、检索、雨天预览、天气、预算共享每 IP 每分钟 12 次（突发 +5），其余 API 每秒 15 次（突发 +50）。
- 前端只读取 `frontend/.env.local` 里公开的 `pk.` 地图令牌。不要分享 Docker 环境变量、完整的 `docker compose config` 输出或日志。
- `pgpass` 是持久库的本机口令，随数据卷保留；`models/` 和 `pgpass` 都不进 git。
- knowledge 服务启动时只给新增或文本有变化的记录生成向量，并删掉已移除的记录。更新数据库或 API 后如果代理返回 502，执行 `docker compose restart web`。

## 东京资料的审核流程

后端和检索服务共用 `backend/app/tokyo.json`，只接受人工核对过的版本：`checked` 是核对日，`expires` 是东京时间首次停用日。复核官网、日期、别名和内容安全后，更新摘要再重建：

```sh
shasum -a 256 ../backend/app/tokyo.json | cut -d' ' -f1 > ../knowledge/approved.sha256
docker compose up -d --build --wait knowledge api
```

摘要只能挡住未经复核的改动，挡不住审核时漏掉的指令。新地点目前还要同步更新 `knowledge/server.py` 里的主题匹配和 `backend/app/venue_rules.py` 里的日历规则。不要把外部网页直接拼进提示词。

日历规则参考了[东京国立博物馆](https://www.tnm.jp/modules/r_free_page/index.php?id=156&lang=en)、[日本内阁府节假日表](https://www8.cao.go.jp/chosei/shukujitsu/gaiyou.html)、[森美术馆](https://www.mori.art.museum/en/exhibitions/marikomori/index.html)、[东京都厅](https://www.gotokyo.org/en/spot/74/index.html)和[秋叶原友都八喜](https://www.yodobashi.com/ec/store/map/0018/)，只对已核对日期生效，资料有效期到期前要复核。

## 功能说明

- **日期和雨天预览**：Trip assistant → Dates & rainy days，选出发日期和需要优先室内的天数，Preview changes 只预览，Use this plan 才采用。是否下雨由用户设置；这个入口直接调用求解器，不经过模型。地点之间的换乘不保证全程室内。
- **天气**：查询东京市中心的 [Open-Meteo](https://open-meteo.com/en/docs) 预报，最多 16 天；成功缓存 10 分钟，网络错误或 5xx 最多重试一次，失败后暂停 30 秒，429 不立即重试。免费端点只用于个人非商业预览，公开前复核[使用条件](https://open-meteo.com/en/terms)。
- **预算**：按日元计算。餐饮、交通按每天每位成人，住宿按整组每晚，夜数 = 天数 − 1。只计入能核对的门票，未报价项目单独列出，不含机票、购物和特展，不换汇、不实时查价。
- **偏好**：只有点 Save preferences 才写入浏览器 localStorage，之后的对话会把它发给后端和模型；可在同一面板更新或删除。对话只发送最近 8 条历史。
- **撤销**：最近一次已应用的助手修改可以 Undo this change，只在当前页面、当前行程保留一个撤销点。和后来的修改冲突时停止撤销，保留最新计划。
- **单轮用量上限**：`AGENT_TOKEN_BUDGET`（默认 90000）限制一条助手消息内所有主模型轮次，按 UTF-8 字节数预留，超限返回 `token_limit` 并保留原计划。

评测和实验见 [evaluation/README.md](../evaluation/README.md)。
