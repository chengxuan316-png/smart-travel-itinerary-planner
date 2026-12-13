# 检索消融 · holdout（37 题）

前 5 条结果计分。拒答题期望返回空；可答题返回空记为误拒。延迟为清空缓存后的单次请求。

| 配置 | Recall@5 | Hit@1 | MRR@5 | nDCG@5 | 正确拒答 | 误拒 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|
| vector | 0.015 | 0.030 | 0.030 | 0.019 | 0/4 | 0/33 | 25 | 31 |
| hybrid | 0.015 | 0.030 | 0.030 | 0.019 | 0/4 | 0/33 | 22 | 27 |
| rerank | 0.015 | 0.030 | 0.030 | 0.019 | 4/4 | 29/33 | 732 | 816 |
| rerank+rewrite | 0.015 | 0.030 | 0.030 | 0.019 | 4/4 | 29/33 | 0 | 1 |
| rerank+filter | 0.015 | 0.030 | 0.030 | 0.019 | 4/4 | 29/33 | 0 | 0 |
| full | 0.015 | 0.030 | 0.030 | 0.019 | 4/4 | 29/33 | 0 | 0 |

## 按题型（full 配置，Recall@5）

| 题型 | 题数 | Recall@5 |
|---|---|---|
| dated | 2 | 0.000 |
| english | 3 | 0.000 |
| fact | 12 | 0.042 |
| hard-negative | 8 | 0.000 |
| japanese | 1 | 0.000 |
| paraphrase | 5 | 0.000 |
| rain | 2 | 0.000 |

## full 配置的失败题

- h01 晴空塔售票处买票要加钱吗：期望 ['skytree-price']，得到 ['skytree']，实体 无
- h02 东京塔顶层观景台之旅最后入场几点：期望 ['tower-hours']，得到 空，实体 无
- h03 东京塔网购和现场票价一样吗：期望 ['tower-price']，得到 空，实体 无
- h04 晴空塔下面的水族馆：期望 ['sumida-aquarium', 'skytree-town']，得到 空，实体 无
- h05 国立科学博物馆常设展门票：期望 ['science-museum']，得到 空，实体 无
- h06 北之丸的科学技术馆票价：期望 ['science-museum-kitanomaru']，得到 空，实体 无
- h07 歌舞伎座一幕见是什么：期望 ['kabukiza-visit', 'kabukiza-bento']，得到 空，实体 无
- h08 歌舞伎町晚上有什么好玩：期望 ['kabukicho-visit', 'shinjuku-night-tour']，得到 空，实体 无
- h09 新宿黄金街适合几个人去：期望 ['golden-gai']，得到 空，实体 无
- h10 回忆横丁吃什么：期望 ['omoide-visit']，得到 空，实体 无
- h11 银座步行者天国是哪几天：期望 ['ginza-dori']，得到 空，实体 无
- h12 秋叶原周日步行者天国几点：期望 ['akihabara-visit']，得到 ['akiba']，实体 无
- h13 浅草寺本堂冬天几点开门：期望 ['senso', 'senso-services']，得到 ['senso']，实体 无
- h14 神田明神怎么去：期望 ['kanda-visit']，得到 空，实体 无
- h15 皇居东御苑哪天休园：期望 ['east-gardens']，得到 空，实体 无
- h16 1月2日皇居新年参贺几点：期望 ['new-year-palace']，得到 空，实体 无
- h17 旧岩崎邸门票：期望 ['kyu-iwasaki']，得到 空，实体 无
- h18 车站储物柜大号多少钱：期望 ['lockers']，得到 空，实体 无
- h19 JR东京广域周游券多少钱：期望 ['jr-passes']，得到 空，实体 无
- h20 百合海鸥线一日券价格：期望 ['yurikamome-keikyu']，得到 空，实体 无
- h21 Can I bring food to the Shibuya Sky rooftop：期望 ['shibuya-sky-rules']，得到 空，实体 无
- h22 Tsukiji Outer Market best time to visit：期望 ['tsukiji-visit']，得到 空，实体 无
- h23 Edo-Tokyo Museum closed on Mondays?：期望 ['edo-tokyo-museum']，得到 空，实体 无
- h24 東京タワーの営業時間：期望 ['tower-hours']，得到 空，实体 无
- h25 带爸妈去巢鸭：期望 ['togenuki']，得到 空，实体 无
- h26 在东京吃拉面一碗多少钱：期望 ['ramen']，得到 空，实体 无
- h27 东京冬天穿什么：期望 ['winter-tips']，得到 空，实体 无
- h28 神社门口的鸟居要怎么过：期望 ['shrine-etiquette']，得到 空，实体 无
- h29 丸之内圣诞灯饰几号开始：期望 ['winter-lights']，得到 空，实体 无
- h30 雨天在台场玩什么：期望 ['odaiba-rain']，得到 空，实体 无
- h31 新宿下雨在哪逛：期望 ['subnade']，得到 ['akiba', 'mori']，实体 无
- h32 国立科学博物馆2027年2月1日开吗：期望 ['science-museum']，得到 空，实体 无
- h33 日本科学未来馆2027年1月7日能去吗：期望 ['miraikan-closed']，得到 空，实体 无
