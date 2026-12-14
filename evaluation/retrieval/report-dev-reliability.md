# 检索消融 · dev-reliability（36 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.964 | 0.938 | 0.953 | 0.952 | 0/4 | 0/32 | 22 | 46 |
| hybrid | 0.969 | 0.938 | 0.945 | 0.949 | 0/4 | 0/32 | 24 | 29 |
| rerank | 0.932 | 0.906 | 0.932 | 0.921 | 2/4 | 1/32 | 854 | 993 |
| rerank+rewrite | 0.990 | 0.969 | 0.984 | 0.980 | 1/4 | 0/32 | 972 | 1296 |
| rerank+filter | 0.885 | 0.969 | 0.969 | 0.904 | 4/4 | 1/32 | 235 | 841 |
| full | 0.943 | 1.000 | 1.000 | 0.952 | 4/4 | 0/32 | 252 | 919 |

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 2 | 1.000 |
| english | 3 | 1.000 |
| fact | 14 | 0.929 |
| hard-negative | 6 | 1.000 |
| japanese | 1 | 1.000 |
| paraphrase | 4 | 0.875 |
| rain | 2 | 0.833 |

## full 配置的失败题

- d13 从成田机场到东京站最快多久：期望 ['nex', 'skyliner']，得到 ['nex']，实体 ['nex', 'tokyo-station-malls']
- d18 有纹身能去钱汤吗：期望 ['onsen-etiquette', 'mannenyu']，得到 ['onsen-etiquette']，实体 ['onsen-etiquette']
- d28 坐轮椅逛东京方便吗：期望 ['accessibility', 'accessible-tour']，得到 ['accessibility']，实体 ['accessibility']
- d30 东京下雨了想带孩子去室内玩：期望 ['sumida-aquarium', 'teamlab-planets', 'science-museum']，得到 ['sumida-aquarium', 'family-ueno-route', 'science-museum', 'roppongi-hills-visit', 'tocho']，实体 ['family-tips', 'tokyo-national-museum', 'mori-art-museum', 'tocho-observatory', 'yodobashi-akiba', 'tokyo-skytree', 'kabuki-za', 'roppongi-hills', 'tokyo-tower', 'ginza-department-store', 'national-museum-nature-science', 'sumida-aquarium', 'teamlab-planets', 'miraikan', 'edo-tokyo-museum', 'science-museum-kitanomaru', 'photographic-art-museum']
