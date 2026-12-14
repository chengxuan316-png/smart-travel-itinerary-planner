# 检索消融 · holdout-reliability3（37 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.985 | 0.909 | 0.955 | 0.955 | 0/4 | 0/33 | 21 | 26 |
| hybrid | 0.985 | 0.909 | 0.949 | 0.951 | 0/4 | 0/33 | 25 | 30 |
| rerank | 0.924 | 0.848 | 0.894 | 0.894 | 1/4 | 1/33 | 833 | 922 |
| rerank+rewrite | 0.985 | 0.879 | 0.934 | 0.940 | 1/4 | 0/33 | 938 | 1223 |
| rerank+filter | 0.924 | 0.939 | 0.939 | 0.928 | 4/4 | 2/33 | 188 | 701 |
| full | 0.985 | 1.000 | 1.000 | 0.988 | 4/4 | 0/33 | 237 | 784 |
| full+coverage | 0.985 | 1.000 | 1.000 | 0.988 | 4/4 | 0/33 | 238 | 794 |

拒答/作答判断，full 对比 full+coverage（精确 McNemar）：只有 full 对 0 题，只有 full+coverage 对 0 题，p = 1.000。

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 2 | 1.000 |
| english | 3 | 1.000 |
| fact | 12 | 1.000 |
| hard-negative | 8 | 0.938 |
| japanese | 1 | 1.000 |
| paraphrase | 5 | 1.000 |
| rain | 2 | 1.000 |

## full 配置的失败题

- h08 歌舞伎町晚上有什么好玩：期望 ['kabukicho-visit', 'shinjuku-night-tour']，得到 ['kabukicho-visit', 'subnade']，实体 ['kabukicho']

## full+coverage 配置的失败题

- h08 歌舞伎町晚上有什么好玩：期望 ['kabukicho-visit', 'shinjuku-night-tour']，得到 ['kabukicho-visit', 'subnade']，实体 ['kabukicho']
