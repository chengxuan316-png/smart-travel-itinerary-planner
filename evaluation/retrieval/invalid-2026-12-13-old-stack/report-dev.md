# 检索消融 · dev（36 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.109 | 0.156 | 0.156 | 0.120 | 0/4 | 0/32 | 26 | 47 |
| hybrid | 0.109 | 0.156 | 0.156 | 0.120 | 0/4 | 0/32 | 22 | 25 |
| rerank | 0.109 | 0.156 | 0.156 | 0.120 | 4/4 | 25/32 | 738 | 828 |
| rerank+rewrite | 0.109 | 0.156 | 0.156 | 0.120 | 4/4 | 25/32 | 0 | 1 |
| rerank+filter | 0.109 | 0.156 | 0.156 | 0.120 | 4/4 | 25/32 | 0 | 1 |
| full | 0.109 | 0.156 | 0.156 | 0.120 | 4/4 | 25/32 | 0 | 0 |

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 2 | 0.500 |
| english | 3 | 0.333 |
| fact | 14 | 0.036 |
| hard-negative | 6 | 0.083 |
| japanese | 1 | 0.000 |
| paraphrase | 4 | 0.000 |
| rain | 2 | 0.250 |

## full 配置的失败题

- d01 晴空塔周末几点开门：期望 ['skytree-hours']，得到 ['skytree']，实体 无
- d02 东京塔主观景台成人票多少钱：期望 ['tower-price']，得到 空，实体 无
- d03 晴空塔天望甲板门票价格：期望 ['skytree-price']，得到 空，实体 无
- d04 东京塔营业到几点：期望 ['tower-hours']，得到 空，实体 无
- d05 六本木之丘观景台能看到富士山吗：期望 ['roppongi-hills-visit']，得到 空，实体 无
- d06 森美术馆周二几点关门：期望 ['mori', 'mori-visit']，得到 ['mori']，实体 无
- d07 上野公园带孩子怎么玩：期望 ['ueno-park-visit', 'family-ueno-route']，得到 空，实体 无
- d08 上野动物园分几个园区：期望 ['zoo-visit']，得到 空，实体 无
- d09 筑地场外市场哪天休市：期望 ['tsukiji-visit']，得到 空，实体 无
- d10 SHIBUYA SKY 能带行李箱上去吗：期望 ['shibuya-sky-rules']，得到 空，实体 无
- d11 Suica 怎么充值：期望 ['suica']，得到 空，实体 无
- d12 东京地铁24小时券多少钱：期望 ['metro-1day', 'subway']，得到 ['subway']，实体 无
- d13 从成田机场到东京站最快多久：期望 ['nex', 'skyliner']，得到 空，实体 无
- d14 羽田机场坐单轨到滨松町要多久：期望 ['monorail']，得到 空，实体 无
- d15 日本餐厅要给小费吗：期望 ['tipping']，得到 空，实体 无
- d16 居酒屋的お通し能拒绝吗：期望 ['izakaya']，得到 空，实体 无
- d17 免税购物要满多少日元：期望 ['tax-free']，得到 空，实体 无
- d18 有纹身能去钱汤吗：期望 ['onsen-etiquette', 'mannenyu']，得到 空，实体 无
- d19 明治神宫怎么去：期望 ['meiji-access']，得到 空，实体 无
- d20 江户东京博物馆周六开到几点：期望 ['edo-tokyo-museum']，得到 空，实体 无
- d21 Tokyo Tower ticket price for adults：期望 ['tower-price']，得到 空，实体 无
- d22 Is Miraikan open in January 2027：期望 ['miraikan-closed']，得到 空，实体 无
- d24 築地場外市場の定休日：期望 ['tsukiji-visit']，得到 空，实体 无
- d25 在东京坐出租车起步价多少：期望 ['taxi']，得到 空，实体 无
- d26 在东京吃素好找吗：期望 ['vegetarian']，得到 空，实体 无
- d27 东京报警打什么电话：期望 ['emergency']，得到 空，实体 无
- d28 坐轮椅逛东京方便吗：期望 ['accessibility', 'accessible-tour']，得到 空，实体 无
- d29 下雨天在上野能去哪：期望 ['tnm-hours', 'science-museum']，得到 ['tnm-hours', 'akiba', 'mori']，实体 无
- d30 东京下雨了想带孩子去室内玩：期望 ['sumida-aquarium', 'teamlab-planets', 'science-museum']，得到 ['mori', 'tnm-hours']，实体 无
- d32 SHIBUYA SKY 元旦开吗：期望 ['shibuya-sky-visit']，得到 空，实体 无
