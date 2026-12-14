# 检索消融 · blind-reliability3（30 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.982 | 0.842 | 0.908 | 0.913 | 0/11 | 0/19 | 31 | 49 |
| hybrid | 0.974 | 0.895 | 0.947 | 0.933 | 0/11 | 0/19 | 31 | 36 |
| rerank | 0.882 | 0.737 | 0.803 | 0.825 | 7/11 | 2/19 | 913 | 1075 |
| rerank+rewrite | 1.000 | 0.947 | 0.958 | 0.963 | 4/11 | 0/19 | 1047 | 1190 |
| rerank+filter | 0.781 | 0.737 | 0.789 | 0.768 | 9/11 | 3/19 | 245 | 853 |
| full | 0.886 | 0.895 | 0.912 | 0.884 | 8/11 | 1/19 | 290 | 1101 |
| full+coverage | 0.886 | 0.895 | 0.912 | 0.885 | 10/11 | 1/19 | 289 | 1100 |

拒答/作答判断，full 对比 full+coverage（精确 McNemar）：只有 full 对 0 题，只有 full+coverage 对 2 题，p = 0.500。

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 3 | 0.667 |
| english | 2 | 1.000 |
| fact | 10 | 0.950 |
| hard-negative | 2 | 1.000 |
| japanese | 1 | 1.000 |
| rain | 1 | 0.333 |

## full 配置的失败题

- b04 看银杏是去明治神宫还是神宫外苑啊 两个是一个地方吗：期望 拒答，得到 ['meiji-access']，实体 ['meiji-shrine']
- b06 金枪鱼拍卖现在是在筑地还是丰洲 游客能进去看吗：期望 拒答，得到 ['tsukiji-visit']，实体 ['tsukiji-outer-market', 'area:toyosu', 'teamlab-planets']
- b09 新年那几天12/31到1/3 东京的博物馆美术馆是不是基本都关门：期望 ['winter-tips']，得到 空，实体 无
- b13 羽田机场到浅草有没有不用换乘的电车：期望 拒答，得到 ['monorail', 'water-bus', 'asakusa-access', 'asakusa-guide']，实体 ['monorail', 'area:asakusa', 'senso-ji', 'nakamise-street', 'water-bus']
- b18 有纹身能去东京的钱汤泡澡吗：期望 ['onsen-etiquette', 'mannenyu']，得到 ['onsen-etiquette']，实体 ['onsen-etiquette']
- b21 下雨天东京站附近有啥室内能逛一下午的：期望 ['tokyo-station-shopping', 'tokyo-station-malls', 'rain-tips']，得到 ['sumida-aquarium', 'tnm-hours', 'tokyo-station-malls', 'tocho', 'science-museum-kitanomaru']，实体 ['tokyo-station-malls', 'tokyo-national-museum', 'mori-art-museum', 'tocho-observatory', 'yodobashi-akiba', 'tokyo-skytree', 'kabuki-za', 'roppongi-hills', 'tokyo-tower', 'ginza-department-store', 'national-museum-nature-science', 'sumida-aquarium', 'teamlab-planets', 'miraikan', 'edo-tokyo-museum', 'science-museum-kitanomaru', 'photographic-art-museum']

## full+coverage 配置的失败题

- b06 金枪鱼拍卖现在是在筑地还是丰洲 游客能进去看吗：期望 拒答，得到 ['tsukiji-visit']，实体 ['tsukiji-outer-market', 'area:toyosu', 'teamlab-planets']
- b09 新年那几天12/31到1/3 东京的博物馆美术馆是不是基本都关门：期望 ['winter-tips']，得到 空，实体 无
- b18 有纹身能去东京的钱汤泡澡吗：期望 ['onsen-etiquette', 'mannenyu']，得到 ['onsen-etiquette']，实体 ['onsen-etiquette']
- b21 下雨天东京站附近有啥室内能逛一下午的：期望 ['tokyo-station-shopping', 'tokyo-station-malls', 'rain-tips']，得到 ['sumida-aquarium', 'tnm-hours', 'tokyo-station-malls', 'tocho', 'science-museum-kitanomaru']，实体 ['tokyo-station-malls', 'tokyo-national-museum', 'mori-art-museum', 'tocho-observatory', 'yodobashi-akiba', 'tokyo-skytree', 'kabuki-za', 'roppongi-hills', 'tokyo-tower', 'ginza-department-store', 'national-museum-nature-science', 'sumida-aquarium', 'teamlab-planets', 'miraikan', 'edo-tokyo-museum', 'science-museum-kitanomaru', 'photographic-art-museum']
