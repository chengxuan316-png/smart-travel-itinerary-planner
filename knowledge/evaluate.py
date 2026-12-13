import json,urllib.request as http,math,time
cases=[
 ('东京下雨了，想去室内逛逛',['mori','tnm-hours','akiba','tocho']),
 ('东京国立博物馆常设展大学生多少钱',['tnm-price']),
 ('Mori Art Museum Tuesday closing time',['mori']),
 ('东京地铁通票能坐JR吗',['subway']),
 ('晴空塔预约提前多久',['skytree']),
 ('上野博物馆咖啡厅三明治价格',['garden']),
 ('东京国立博物馆12月15日闭馆吗',['tnm-dec']),
 ('Tokyo National Museum opening hours',['tnm-hours']),
 ('Tokyo subway 72 hour pass price',['subway']),
 ('六本木夜间展览',['mori']),
 ('秋叶原友都八喜几点开门',['akiba']),('东京都厅南厅休息日',['tocho']),('森美术馆工作日成人票价格',['mori-price']),
 ('新宿御苑冬天几点停止入园',['gyoen']),('Ueno Zoo adult admission',['zoo']),
 ('滨离宫65岁以上门票',['hama']),('明治神宫十二月关门时间',['meiji']),
 ('浅草寺本堂冬季什么时候开门',['senso']),('Yoyogi Park free entry',['yoyogi']),
 ('东京迪士尼门票多少钱',[]),('悉尼歌剧院营业时间',[]),('今天东京天气如何',[])]
def ask(query,mode,**extra):
    body=json.dumps(dict(query=query,mode=mode,**extra)).encode()
    req=http.Request('http://localhost:8010/search',body,{'Content-Type':'application/json'})
    return json.load(http.urlopen(req,timeout=30))
for mode in ['vector','hybrid','rerank']:
    metrics=[]
    for q,expected in cases:
        t=time.monotonic()
        data=ask(q,mode)
        ids=[x['id'] for x in data['results']]
        print(mode,q,ids,round(time.monotonic()-t,3),flush=True)
        if expected:
            ranks=[i+1 for i,x in enumerate(ids) if x in expected]
            metrics.append((len(ranks)/len(expected),1/ranks[0] if ranks else 0,sum(1/math.log2(r+1) for r in ranks)/sum(1/math.log2(i+2) for i in range(len(expected)))))
    print(mode,'Recall@5 MRR@5 nDCG@5',*[round(sum(m)/len(m),3) for m in zip(*metrics)])
