# 检索消融 · holdout（37 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.985 | 0.909 | 0.955 | 0.955 | 0/4 | 0/33 | 24 | 45 |
| hybrid | 0.985 | 0.909 | 0.949 | 0.951 | 0/4 | 0/33 | 26 | 31 |
| rerank | 1.000 | 0.879 | 0.939 | 0.951 | 1/4 | 0/33 | 908 | 1331 |
| rerank+rewrite | 0.970 | 0.879 | 0.924 | 0.932 | 1/4 | 0/33 | 962 | 1900 |
| rerank+filter | 0.894 | 0.909 | 0.909 | 0.895 | 4/4 | 2/33 | 194 | 796 |
| full | 0.894 | 0.909 | 0.909 | 0.895 | 4/4 | 2/33 | 202 | 1874 |

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 2 | 1.000 |
| english | 3 | 1.000 |
| fact | 12 | 0.833 |
| hard-negative | 8 | 0.938 |
| japanese | 1 | 1.000 |
| paraphrase | 5 | 1.000 |
| rain | 2 | 0.500 |

## full 配置的失败题

- h04 晴空塔下面的水族馆：期望 ['sumida-aquarium', 'skytree-town']，得到 ['skytree-town', 'skytree-hours', 'skytree-price', 'skytree-access', 'skytree']，实体 ['tokyo-skytree']
- h11 银座步行者天国是哪几天：期望 ['ginza-dori']，得到 空，实体 无
- h19 JR东京广域周游券多少钱：期望 ['jr-passes']，得到 空，实体 无
- h31 新宿下雨在哪逛：期望 ['subnade']，得到 ['sumida-aquarium', 'tocho', 'roppongi-hills-visit']，实体 ['tokyo-national-museum', 'mori-art-museum', 'tocho-observatory', 'yodobashi-akiba', 'tokyo-skytree', 'kabuki-za', 'roppongi-hills', 'tokyo-tower', 'ginza-department-store', 'national-museum-nature-science', 'sumida-aquarium', 'teamlab-planets', 'miraikan', 'edo-tokyo-museum', 'science-museum-kitanomaru', 'photographic-art-museum']
