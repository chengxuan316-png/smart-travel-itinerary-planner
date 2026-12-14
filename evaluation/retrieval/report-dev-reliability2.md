# 检索消融 · dev-reliability2（52 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.972 | 0.951 | 0.963 | 0.961 | 0/11 | 0/41 | 21 | 40 |
| hybrid | 0.976 | 0.951 | 0.957 | 0.958 | 0/11 | 0/41 | 25 | 29 |
| rerank | 0.947 | 0.927 | 0.947 | 0.939 | 4/11 | 1/41 | 853 | 987 |
| rerank+rewrite | 0.992 | 0.976 | 0.988 | 0.984 | 3/11 | 0/41 | 942 | 1163 |
| rerank+filter | 0.911 | 0.976 | 0.976 | 0.925 | 7/11 | 1/41 | 273 | 803 |
| full | 0.955 | 1.000 | 1.000 | 0.963 | 5/11 | 0/41 | 349 | 886 |
| full+coverage | 0.955 | 1.000 | 1.000 | 0.963 | 11/11 | 0/41 | 349 | 893 |

拒答/作答判断，full 对比 full+coverage（精确 McNemar）：只有 full 对 0 题，只有 full+coverage 对 6 题，p = 0.031。

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 2 | 1.000 |
| english | 3 | 1.000 |
| fact | 23 | 0.957 |
| hard-negative | 6 | 1.000 |
| japanese | 1 | 1.000 |
| paraphrase | 4 | 0.875 |
| rain | 2 | 0.833 |

## full 配置的失败题

- d13 从成田机场到东京站最快多久：期望 ['nex', 'skyliner']，得到 ['nex']，实体 ['nex', 'tokyo-station-malls']
- d18 有纹身能去钱汤吗：期望 ['onsen-etiquette', 'mannenyu']，得到 ['onsen-etiquette']，实体 ['onsen-etiquette']
- d28 坐轮椅逛东京方便吗：期望 ['accessibility', 'accessible-tour']，得到 ['accessibility']，实体 ['accessibility']
- d30 东京下雨了想带孩子去室内玩：期望 ['sumida-aquarium', 'teamlab-planets', 'science-museum']，得到 ['sumida-aquarium', 'family-ueno-route', 'science-museum', 'roppongi-hills-visit']，实体 ['family-tips', 'tokyo-national-museum', 'mori-art-museum', 'tocho-observatory', 'yodobashi-akiba', 'tokyo-skytree', 'kabuki-za', 'roppongi-hills', 'tokyo-tower', 'ginza-department-store', 'national-museum-nature-science', 'sumida-aquarium', 'teamlab-planets', 'miraikan', 'edo-tokyo-museum', 'science-museum-kitanomaru', 'photographic-art-museum']
- d46 滨离宫能借婴儿车吗：期望 拒答，得到 ['hama-access', 'family-tips']，实体 ['hamarikyu-gardens', 'family-tips']
- d47 明治神宫有没有电梯：期望 拒答，得到 ['meiji-access']，实体 ['meiji-shrine']
- d48 上野动物园有没有北极熊：期望 拒答，得到 ['zoo-visit', 'ueno-park-visit', 'zoo']，实体 ['ueno-zoo', 'ueno-park']
- d49 品川能直达浅草吗：期望 拒答，得到 ['water-bus', 'asakusa-access']，实体 ['area:asakusa', 'senso-ji', 'nakamise-street', 'water-bus']
- d51 大江户温泉还营业吗：期望 拒答，得到 ['onsen-etiquette']，实体 ['onsen-etiquette']
- d52 皇居东御苑能借轮椅吗：期望 拒答，得到 ['accessibility']，实体 ['imperial-palace-east-gardens', 'accessibility']

## full+coverage 配置的失败题

- d13 从成田机场到东京站最快多久：期望 ['nex', 'skyliner']，得到 ['nex']，实体 ['nex', 'tokyo-station-malls']
- d18 有纹身能去钱汤吗：期望 ['onsen-etiquette', 'mannenyu']，得到 ['onsen-etiquette']，实体 ['onsen-etiquette']
- d28 坐轮椅逛东京方便吗：期望 ['accessibility', 'accessible-tour']，得到 ['accessibility']，实体 ['accessibility']
- d30 东京下雨了想带孩子去室内玩：期望 ['sumida-aquarium', 'teamlab-planets', 'science-museum']，得到 ['sumida-aquarium', 'family-ueno-route', 'science-museum', 'roppongi-hills-visit']，实体 ['family-tips', 'tokyo-national-museum', 'mori-art-museum', 'tocho-observatory', 'yodobashi-akiba', 'tokyo-skytree', 'kabuki-za', 'roppongi-hills', 'tokyo-tower', 'ginza-department-store', 'national-museum-nature-science', 'sumida-aquarium', 'teamlab-planets', 'miraikan', 'edo-tokyo-museum', 'science-museum-kitanomaru', 'photographic-art-museum']
