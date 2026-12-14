# 检索消融 · blind2（30 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 1.000 | 0.909 | 0.955 | 0.966 | 0/19 | 0/11 | 26 | 36 |
| hybrid | 1.000 | 0.909 | 0.955 | 0.959 | 0/19 | 0/11 | 27 | 33 |
| rerank | 0.909 | 0.818 | 0.864 | 0.876 | 11/19 | 1/11 | 875 | 1017 |
| rerank+rewrite | 1.000 | 0.818 | 0.879 | 0.909 | 10/19 | 0/11 | 1030 | 1276 |
| rerank+filter | 0.909 | 0.909 | 0.909 | 0.909 | 14/19 | 1/11 | 270 | 825 |
| full | 1.000 | 0.818 | 0.909 | 0.933 | 13/19 | 0/11 | 330 | 950 |
| full+coverage | 1.000 | 0.818 | 0.909 | 0.933 | 14/19 | 0/11 | 0 | 1 |

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| fact | 11 | 1.000 |

## full 配置的失败题

- g06 上野动物园有考拉吗：期望 拒答，得到 ['zoo-visit', 'ueno-park-visit']，实体 ['ueno-zoo', 'ueno-park']
- g12 东京站到浅草有没有不用换乘的路线 轮椅方便吗：期望 拒答，得到 ['asakusa-access', 'water-bus', 'accessibility', 'asakusa-guide', 'nakamise-visit']，实体 ['tokyo-station-malls', 'accessibility', 'area:asakusa', 'senso-ji', 'nakamise-street', 'water-bus']
- g14 明治神宫能借轮椅吗：期望 拒答，得到 ['accessibility']，实体 ['meiji-shrine', 'accessibility']
- g15 台场大江户温泉物语轮椅的人能去泡吗：期望 拒答，得到 ['accessibility', 'onsen-etiquette']，实体 ['accessibility', 'onsen-etiquette', 'odaiba-rain']
- g18 京急线能不能直达浅草：期望 拒答，得到 ['yurikamome-keikyu', 'asakusa-access', 'water-bus']，实体 ['yurikamome-keikyu', 'area:asakusa', 'senso-ji', 'nakamise-street', 'water-bus']
- g20 成田山新胜寺离成田机场多远 来回要多久：期望 拒答，得到 ['nex']，实体 ['nex']

## full+coverage 配置的失败题

- g06 上野动物园有考拉吗：期望 拒答，得到 ['zoo-visit', 'ueno-park-visit']，实体 ['ueno-zoo', 'ueno-park']
- g12 东京站到浅草有没有不用换乘的路线 轮椅方便吗：期望 拒答，得到 ['water-bus']，实体 ['tokyo-station-malls', 'accessibility', 'area:asakusa', 'senso-ji', 'nakamise-street', 'water-bus']
- g14 明治神宫能借轮椅吗：期望 拒答，得到 ['accessibility']，实体 ['meiji-shrine', 'accessibility']
- g15 台场大江户温泉物语轮椅的人能去泡吗：期望 拒答，得到 ['accessibility', 'onsen-etiquette']，实体 ['accessibility', 'onsen-etiquette', 'odaiba-rain']
- g18 京急线能不能直达浅草：期望 拒答，得到 ['water-bus']，实体 ['yurikamome-keikyu', 'area:asakusa', 'senso-ji', 'nakamise-street', 'water-bus']
