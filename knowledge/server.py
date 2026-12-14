"""Read-only retrieval over reviewed Tokyo records. No network ingestion.

Pipeline (each stage can be switched off for the ablation in evaluation/retrieval.py):
entity linking from the catalog's aliases → query rewrite → BGE-M3 dense + BM25 → RRF →
BGE-Reranker with a score threshold → keep only passages about the linked entities.
"""
from contextlib import asynccontextmanager
from datetime import date, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from zoneinfo import ZoneInfo
from typing import Literal, Optional

import numpy as np
import onnxruntime as ort
import psycopg
import redis
from fastapi import FastAPI
from pydantic import BaseModel, Field
from rank_bm25 import BM25Okapi
from tokenizers import Tokenizer

import coverage as evidence_coverage

cache = redis.Redis(host="cache", socket_timeout=.3, socket_connect_timeout=.3)
catalog = {}          # passage id -> passage
venues = {}           # place id -> reviewed venue rules and names
aliases = []          # (normalised alias, entity id): an entity is a place or a passage id
synonyms = {}
indoor_intent = []
areas = {}            # area id -> {title, aliases, venues, docs}: a district stands for its places
related = {}          # place id -> places in the same complex or grounds (both directions)
revision = Path("approved.sha256").read_text().strip()
THRESHOLD = float(os.environ.get("RERANK_THRESHOLD", "-3.0"))


def connect():
    return psycopg.connect(host="db", user="postgres", dbname="postgres",
                           password=Path("/run/secrets/pgpass").read_text().strip(), connect_timeout=3)


def tokens(text):
    words = re.findall(r'[a-z0-9]+|[一-鿿぀-ヿ]+', text.lower())
    return [t for w in words for t in ([w] if w.isascii() or len(w) < 2 else
                                       [w[i:i+2] for i in range(len(w)-1)])]


def squash(text):
    """Match 'Senso-ji', 'sensoji' and 'Senso ji' alike."""
    return re.sub(r"[\s\-·・'’]", "", text.lower())


class Model:
    def __init__(self, name, tokenizer):
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        self.model = ort.InferenceSession('/models/'+name+'.onnx', opts, providers=['CPUExecutionProvider'])
        self.tokenizer = Tokenizer.from_file('/models/'+tokenizer+'.json')
        self.tokenizer.enable_truncation(max_length=384)
        self.tokenizer.no_padding()

    def run(self, query, doc=None):
        enc = self.tokenizer.encode(query, doc)
        values = dict(input_ids=enc.ids, attention_mask=enc.attention_mask, token_type_ids=enc.type_ids)
        return self.model.run(None, {i.name: np.array([values[i.name]], dtype=np.int64)
                                     for i in self.model.get_inputs()})[0]


def vector(text):
    return json.dumps(embed.run(text).reshape(-1, 1024)[0].tolist())


def passage(doc):
    return ' '.join(doc[k] for k in ('title', 'terms', 'fact'))


def load(data):
    """Index the reviewed catalog: passages, venues and every name they go by."""
    catalog.clear(); venues.clear(); aliases.clear(); synonyms.clear(); indoor_intent.clear()
    areas.clear(); related.clear()
    catalog.update({d['id']: d for d in data['docs']})
    if len(catalog) != len(data['docs']) or not catalog:
        raise ValueError('Duplicate or missing records')
    venues.update(data['venues'])
    for place, v in venues.items():
        aliases.extend((squash(a), place) for a in v['aliases'] + [v['title']])
    for d in catalog.values():
        aliases.extend((squash(a), d['id']) for a in d.get('aliases', []))
    areas.update(data.get('areas', {}))
    for area, a in areas.items():
        aliases.extend((squash(name), 'area:' + area) for name in a['aliases'])
    for place, v in venues.items():
        for other in v.get('related', []):
            related.setdefault(place, []).append(other)
            related.setdefault(other, []).append(place)
    aliases.sort(key=lambda pair: -len(pair[0]))
    synonyms.update(data.get('query_synonyms', {}))
    indoor_intent.extend(squash(w) for w in data.get('indoor_intent', []))


@asynccontextmanager
async def lifespan(app):
    global embed, rank
    raw = Path('/catalog.json').read_bytes()
    if sha256(raw).hexdigest() != revision:
        raise ValueError("Unreviewed catalog")
    load(json.loads(raw))
    embed = Model('embed', 'tokenizer')
    rank = Model('rank', 'rank')
    rank.run('test', 'test')
    with connect() as db:
        db.execute('CREATE EXTENSION IF NOT EXISTS vector')
        db.execute('CREATE TABLE IF NOT EXISTS docs(id text primary key, digest text, embedding vector(1024))')
        known = dict(db.execute('SELECT id,digest FROM docs').fetchall())
        for key, doc in catalog.items():
            content = passage(doc)
            digest = sha256(('bge-m3-v1'+content).encode()).hexdigest()
            if known.get(key) != digest:
                db.execute('INSERT INTO docs VALUES(%s,%s,%s::vector) ON CONFLICT(id) DO UPDATE SET digest=excluded.digest, embedding=excluded.embedding',
                           (key, digest, vector(content)))
        db.execute('DELETE FROM docs WHERE NOT (id=ANY(%s))', (list(catalog),))
    yield

app = FastAPI(lifespan=lifespan)


@app.get('/health')
def health():
    return {'records': len(catalog), 'venues': len(venues), 'catalog': revision}


class Query(BaseModel):
    query: str = Field(min_length=1, max_length=300)
    city: str = 'Tokyo'
    mode: Literal['vector', 'hybrid', 'rerank'] = 'rerank'
    visit: date | None = None
    #: Ablation switches. Unset: on for rerank, off for the two baselines.
    rewrite: Optional[bool] = None
    entity_filter: Optional[bool] = None
    #: Evidence coverage check (coverage.py). Unset: EVIDENCE_COVERAGE (default on) in
    #: rerank mode, off for the baselines.
    coverage: Optional[bool] = None


def linked(q):
    return link(q)[1]


def link(q):
    """(what the question names, every entity it brings in), longest alias first.

    A district ('上野', 'Shinjuku') stands for the reviewed places in it and its own
    passages; on a rainy-day question, only its indoor places. A named place brings the
    places in the same complex ('晴空塔下面的水族馆'). A rainy-day question that names no
    place at all (it may name a topic, such as travelling with children) is about the
    reviewed indoor venues.
    """
    text, found = squash(q), []
    for alias, entity in aliases:
        if alias and alias in text and entity not in found:
            found.append(entity)
            text = text.replace(alias, ' ')
    rain = any(w in squash(q) for w in indoor_intent)
    named = list(found)
    count = len(found)
    for entity in list(found):
        if entity in venues:
            found += [p for p in related.get(entity, []) if p not in found]
    for entity in list(found):
        if entity.startswith('area:'):
            area = areas[entity[5:]]
            places = area['venues']
            if rain and any(venues[p].get('indoor') for p in places):
                places = [p for p in places if venues[p].get('indoor')]
            found += [p for p in places + area.get('docs', []) if p not in found]
    if not any(e in venues for e in found) and rain:
        found += [p for p, v in venues.items() if v.get('indoor')]
    if rain:
        # A rainy-day question is about indoor places: their names belong in the rewrite
        # (dev set: without them, '下雨带孩子去室内玩' lost every indoor venue).
        named += [p for p in found[count:] if p in venues and venues[p].get('indoor') and p not in named]
    return named, found


def rewrite(q, entities):
    """Add canonical names of what the question names, and the vocabulary of its intent,
    so 'Mariko Mori tickets' and '森美术馆票价' retrieve the same passages."""
    extra = []
    for e in entities:
        if e.startswith('area:'):
            extra.append(areas[e[5:]]['title'])
        elif e in venues:
            extra += [venues[e]['title'], venues[e]['aliases'][0]]
        elif e in catalog:
            extra.append(catalog[e]['title'])
    for words in synonyms.values():
        if any(squash(w) in squash(q) for w in words):
            extra += words
    return ' '.join([q] + list(dict.fromkeys(extra)))


def eligible(doc_id, entities):
    doc = catalog[doc_id]
    return (doc.get('place') in entities or doc_id in entities
            or any(p in entities for p in doc.get('related', [])))


def retrieve(q, ids, mode):
    """Ranked passage ids; see scored() for the reranker's logits."""
    return scored(q, ids, mode)[0]


def scored(q, ids, mode):
    """(ranked ids above the threshold, every reranked candidate with its logit).

    The candidates are returned so the abstention threshold can be chosen from data
    (evaluation/retrieval/threshold.py) instead of by hand.
    """
    with connect() as db:
        rows = db.execute('SELECT id,1-(embedding <=> %s::vector) AS score FROM docs WHERE id=ANY(%s) ORDER BY score DESC LIMIT 10',
                          (vector(q), ids)).fetchall()
    dense = [k for k, _ in rows]
    if mode == 'vector':
        return dense, []
    scores = BM25Okapi([tokens(passage(catalog[k])) for k in ids]).get_scores(tokens(q))
    sparse = [ids[i] for i in np.argsort(-scores) if scores[i] > 0][:10]
    fused = {k: sum(1/(61+r.index(k)) for r in (dense, sparse) if k in r) for k in dict.fromkeys(dense+sparse)}
    candidates = sorted(fused, key=fused.get, reverse=True)[:8]
    if mode == 'hybrid':
        return candidates, []
    logits = {k: float(rank.run(q, catalog[k]['title']+' '+catalog[k]['fact']).item()) for k in candidates}
    ranked = sorted(candidates, key=logits.get, reverse=True)
    return [k for k in ranked if logits[k] >= THRESHOLD], [[k, round(logits[k], 3)] for k in ranked]


@app.post('/search')
def search(req: Query):
    today = datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
    q = ' '.join(req.query.split())
    empty = {'results': [], 'reason': 'No reliable matching Tokyo records'}
    if req.city.lower().split(',')[0].strip() not in ('tokyo', '东京', '東京') or not q:
        return empty
    use_rewrite = req.mode == 'rerank' if req.rewrite is None else req.rewrite
    use_filter = req.mode == 'rerank' if req.entity_filter is None else req.entity_filter
    use_coverage = (req.mode == 'rerank' and os.environ.get('EVIDENCE_COVERAGE', '1') == '1'
                    if req.coverage is None else req.coverage)
    named, entities = link(q)
    if use_filter and not entities:
        return empty
    # Rewrite with what the question names, not with everything a district or the rain
    # brings in: sixteen venue titles appended to a query drown the question for the reranker.
    text = rewrite(q, named) if use_rewrite else q
    visit = req.visit.isoformat() if req.visit else None
    ids = [k for k, d in catalog.items() if d['checked'] <= today < d['expires']
           and (not visit or d['checked'] <= visit < d['expires'])
           and (not use_filter or eligible(k, entities))]
    if not ids:
        return empty
    key = sha256(json.dumps([revision, today, visit, req.mode, use_rewrite, use_filter, text]).encode()).hexdigest()
    try:
        hit = cache.get(key)
    except redis.RedisError:
        hit = None
    if hit is None:
        order, reranked = scored(text, ids, req.mode)
        try:
            cache.setex(key, 900, json.dumps([order, reranked]))
        except redis.RedisError:
            pass
    else:
        cached = json.loads(hit)
        # Entries written before the logits were cached are a bare list of ids.
        order, reranked = (cached, []) if not cached or isinstance(cached[0], str) else cached
    order = [k for k in order if k in ids]
    if visit:
        # A reviewed notice about the visit date for a place the question names is always
        # shown, ahead of the usual hours: ranking must not be able to hide a closure.
        dated = [k for k in ids if catalog[k].get('dates') and catalog[k].get('place') in entities
                 and catalog[k]['dates'][0] <= visit <= catalog[k]['dates'][1]]
        order = dated + [k for k in order if k not in dated]
    report = None
    if use_coverage and order:
        # A dated closure notice for a named place is never removed (see above).
        protected = dated if visit else []
        rest = [k for k in order if k not in protected]
        kept, report = evidence_coverage.check(q, [catalog[k] for k in rest], aliases, squash,
                                               places=[n for n in named if n in venues])
        order = protected + [d['id'] for d in kept]
    if not order:
        return {**empty, 'entities': entities, 'reranked': reranked, 'coverage': report}
    from venue_rules import calendar
    results = []
    for k in order[:5]:
        doc = dict(catalog[k])
        doc.pop('terms')
        if req.visit and doc.get('place'):
            state, hours, margin = calendar(doc["place"], req.visit)
            if state != "unknown":
                doc.update(visit_status=state, visit_hours=hours, last_entry_margin=margin)
        results.append(doc)
    return {'results': results, 'cached': hit is not None, 'entities': entities, 'reranked': reranked,
            'coverage': report}
