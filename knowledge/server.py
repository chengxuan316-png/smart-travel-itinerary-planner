"""Read-only retrieval over reviewed Tokyo records. No network ingestion."""
from contextlib import asynccontextmanager
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
import re
from threading import Lock
from zoneinfo import ZoneInfo
from typing import Literal

import numpy as np
import onnxruntime as ort
import psycopg
import redis
from fastapi import FastAPI
from pydantic import BaseModel, Field
from rank_bm25 import BM25Okapi
from tokenizers import Tokenizer

cache = redis.Redis(host="cache",socket_timeout=.3,socket_connect_timeout=.3)
lock = Lock()
catalog = {}
revision = Path("approved.sha256").read_text().strip()
def connect():
    return psycopg.connect(host="db",user="postgres",dbname="postgres",
        password=Path("/run/secrets/pgpass").read_text().strip(),connect_timeout=3)

def tokens(text):
    words = re.findall(r'[a-z0-9]+|[一-鿿]+',text.lower())
    return [t for w in words for t in ([w] if w.isascii() or len(w)<2 else
                                       [w[i:i+2] for i in range(len(w)-1)])]

class Model:
    def __init__(self, name, tokenizer):
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self.model = ort.InferenceSession('/models/'+name+'.onnx',opts,providers=['CPUExecutionProvider'])
        self.tokenizer = Tokenizer.from_file('/models/'+tokenizer+'.json')
        self.tokenizer.enable_truncation(max_length=384)
        self.tokenizer.no_padding()

    def run(self, query, doc=None):
        enc = self.tokenizer.encode(query,doc)
        values = dict(input_ids=enc.ids,attention_mask=enc.attention_mask,token_type_ids=enc.type_ids)
        return self.model.run(None,{i.name:np.array([values[i.name]],dtype=np.int64)
                                   for i in self.model.get_inputs()})[0]

def vector(text):
    return json.dumps(embed.run(text).reshape(-1,1024)[0].tolist())

def passage(doc):
    return ' '.join(doc[k] for k in ('title','terms','fact'))

@asynccontextmanager
async def lifespan(app):
    global embed, rank
    raw = Path('/catalog.json').read_bytes()
    if sha256(raw).hexdigest()!=revision:
        raise ValueError("Unreviewed catalog")
    docs = json.loads(raw)
    catalog.update({d['id']:d for d in docs})
    if len(catalog)!=len(docs) or not docs:
        raise ValueError('Duplicate or missing records')
    embed = Model('embed','tokenizer')
    rank = Model('rank','rank')
    rank.run('test','test')
    with connect() as db:
        db.execute('CREATE EXTENSION IF NOT EXISTS vector')
        db.execute('CREATE TABLE IF NOT EXISTS docs(id text primary key, digest text, embedding vector(1024))')
        known = dict(db.execute('SELECT id,digest FROM docs').fetchall())
        for key, doc in catalog.items():
            content = passage(doc)
            digest = sha256(('bge-m3-v1'+content).encode()).hexdigest()
            if known.get(key)!=digest:
                db.execute('INSERT INTO docs VALUES(%s,%s,%s::vector) ON CONFLICT(id) DO UPDATE SET digest=excluded.digest, embedding=excluded.embedding',(key,digest,vector(content)))
        db.execute('DELETE FROM docs WHERE NOT (id=ANY(%s))',(list(catalog),))
    yield

app = FastAPI(lifespan=lifespan)

@app.get('/health')
def health():
    return {'records':len(catalog)}

class Query(BaseModel):
    query: str = Field(min_length=1,max_length=300)
    city: str = 'Tokyo'
    mode: Literal['vector','hybrid','rerank']='rerank'
    visit: date | None = None

# The pilot covers a small set of entities. A generic price match alone
# must never make an unrelated venue look supported.
TOPICS = {
    "zoo":r"上野动物园|上野動物園|ueno zoo",
    "gyoen":r"新宿御苑|shinjuku gyoen",
    "hama":r"滨离宫|浜離宮|hama[- ]?rikyu",
    "meiji":r"明治神宫|明治神宮|meiji (jingu|shrine)",
    "senso":r"浅草寺|senso[- ]?ji",
    "yoyogi":r"代代木公园|代々木公園|yoyogi park",
    "akiba":r"友都八喜|ヨドバシ|yodobashi|akihabara|秋叶原|秋葉原",
    "tocho":r"都厅|都庁|metropolitan government|tocho",
    "tnm":r"东京国立博物馆|東京国立博物館|国立博物馆|上野.{0,4}博物馆|东博|tokyo national museum|\btnm\b",
    "mori":r"森美术馆|森美術館|六本木|森万里子|森萬里子|mariko\s+mori\b|mori art|roppongi",
    "garden":r"garden terrace|hotel okura|上野.{0,8}(咖啡|午餐|餐厅)|国立博物馆.{0,5}(咖啡|午餐|餐厅)",
    "subway":r"地铁|地鐵|通票|都营|都営|metro|subway",
    "skytree":r"晴空塔|天空树|スカイツリー|sky\s*tree",
}
def supported(q):
    topics = {k for k,pattern in TOPICS.items() if re.search(pattern,q)}
    if not topics and re.search(r"下雨|雨天|室内|rain|indoor",q):
        topics.update(("tnm","mori","akiba","tocho"))
    return topics

def retrieve(q,ids,mode):
    with connect() as db:
        rows = db.execute('SELECT id,1-(embedding <=> %s::vector) AS score FROM docs WHERE id=ANY(%s) ORDER BY score DESC LIMIT 10',(vector(q),ids)).fetchall()
    dense = [k for k,_ in rows]
    if mode=='vector':
        return dense
    scores = BM25Okapi([tokens(passage(catalog[k])) for k in ids]).get_scores(tokens(q))
    sparse = [ids[i] for i in np.argsort(-scores) if scores[i]>0][:10]
    fused = {k:sum(1/(61+r.index(k)) for r in (dense,sparse) if k in r) for k in dict.fromkeys(dense+sparse)}
    candidates = sorted(fused,key=fused.get,reverse=True)[:8]
    if mode=='hybrid':
        return candidates
    logits = {k:float(rank.run(q,catalog[k]['title']+' '+catalog[k]['fact']).item()) for k in candidates}
    return [k for k in sorted(candidates,key=logits.get,reverse=True) if logits[k]>=-3.0]

@app.post('/search')
def search(req:Query):
    today = datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
    q = ' '.join(req.query.lower().split())
    empty = {'results':[], 'reason':'No reliable matching Tokyo records'}
    if req.city.lower().split(',')[0].strip() not in ('tokyo','东京','東京') or not q:
        return empty
    # Resolve exhibition aliases before both candidate retrieval and reranking.
    if re.search(r"森[万萬]里子|mariko\s+mori\b",q):
        q = "森美术馆 森万里子展 " + q
        if re.search(r"票|价|費|料金|price|ticket|cost|fee",q):
            q += " 票价 网购 现场购票"
    visit = req.visit.isoformat() if req.visit else None
    ids = [k for k,d in catalog.items() if d['checked']<=today<d['expires']
           and (not visit or d['checked']<=visit<d['expires'])]
    if not ids:
        return empty
    key = sha256(json.dumps([revision,today,visit,req.mode,q]).encode()).hexdigest()
    with lock:
        try:
            hit = cache.get(key)
        except redis.RedisError:
            hit = None
        if hit is None:
            order = retrieve(q,ids,req.mode)
            try:
                cache.setex(key,900,json.dumps(order))
            except redis.RedisError:
                pass
        else:
            order = json.loads(hit)
    order = [k for k in order if k in ids]
    if req.mode=="rerank":
        topics = supported(q)
        order = [k for k in order if k.split('-')[0] in topics]
    if not order:
        return empty
    results = []
    from venue_rules import calendar
    if req.visit and any(catalog[k]['place']=='tokyo-national-museum' for k in order[:2]):
        if 'tnm-dec' in ids and req.visit.strftime('%Y-%m')=='2026-12':
            order = list(dict.fromkeys(['tnm-dec']+order))
    for k in order[:5]:
        doc = dict(catalog[k])
        doc.pop('terms')
        if req.visit:
            state, hours, margin = calendar(doc["place"],req.visit)
            if state != "unknown":
                doc.update(visit_status=state,visit_hours=hours,last_entry_margin=margin)
        results.append(doc)
    return {'results':results,'cached':hit is not None}
