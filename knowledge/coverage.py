"""Evidence coverage: can these passages answer this question, not just relate to it?

The reranker scores semantic relatedness. A passage about Toyosu's opening hours is
related to "how do I book the Toyosu tuna auction", and scores high, but it cannot
answer it. Three deterministic checks run after reranking:

1. Entity match. The question names a place or facility the reviewed catalog does not
   know ("神宫外苑" next to the known "明治神宫"): no passage is about it, so none can
   answer for it.
2. Attribute coverage. The question asks for a kind of fact (price, hours, closing day,
   booking, duration, direct route, a dynamic fact such as an exhibition or an animal):
   a passage must contain that kind of evidence (a yen amount, a clock time, booking
   words, minutes, "直达" ...) to count.
3. Relation coverage. "From A to B" questions need a passage that mentions both ends.

Each check only removes passages or marks what is not covered. It never adds evidence.
Everything here is plain string matching on the reviewed text, so it can be read,
tested and switched off for the ablation (`coverage=false`).
"""
import re

#: kind of fact -> (how a question asks for it, what evidence for it looks like)
ATTRIBUTES = {
    'price': (r'多少钱|票价|门票|价格|费用|收费|免费|要钱|price|cost|fee|admission|how much|ticket',
              r'\d[\d,]*\s*(?:日元|円|yen)|¥\s*\d|免费|free'),
    'hours': (r'几点|开放时间|营业时间|开到几|营业到|几时|何時|hours|what time|open until|close at',
              r'\d{1,2}[:：]\d{2}|全天|24\s*小时|无固定开闭'),
    'closure': (r'关门|休息|休馆|闭馆|休园|开不开|开门吗|开着吗|还开|开吗|闭园|能进|closed|open on|open when',
                r'休|闭|无休|全年|关闭|closed|开放|对公众'),
    'height': (r'多高|哪个高|高度|height|how tall', r'\d+\s*(?:米|m\b|meters)'),
    'rule': (r'能带|可以带|能不能|可以吗|能用|允许|禁止|能打电话|能吃|能进去|规矩|礼仪|allowed|can i bring',
             r'禁止|不能|可以|允许|请勿|不要|不涵盖|覆盖|只能|谢绝|欢迎|规矩|礼|allowed|not allowed'),
    'booking': (r'预约|预订|订票|提前买|怎么买|在哪买|reserve|reservation|book|advance',
                r'预约|预订|预售|开售|网购|在线|窗口|售票|购买|reserv|book|online'),
    'duration': (r'多久|多长时间|要多长|几分钟|多少分钟|how long|minutes',
                 r'\d+\s*(?:分钟|小时|min|hour)'),
    'direct': (r'直达|不用换乘|不换乘|要换乘|换乘吗|一趟车|direct|without (?:changing|transfer)',
               r'直达|直通|不用换乘|无需换乘|直接相连|直接到|连接|direct|connects'),
    # Wheelchairs, prams, lifts, steps: a property of one place, not of Tokyo in general.
    'access': (r'轮椅|婴儿车|推车|无障碍|电梯|坡道|台阶|楼梯|wheelchair|stroller|pram|buggy|elevator|lift|step-free|accessible',
               r'轮椅|婴儿车|无障碍|电梯|坡道|台阶|多功能厕所|wheelchair|stroller|barrier|elevator|lift'),
    # Lending one is a narrower question than getting in with one: "推婴儿车走地面路线"
    # says how to get in, not that a pram can be borrowed.
    'lend': (r'(?:借|租)[^，,。？?]{0,4}(?:轮椅|婴儿车|推车)|(?:轮椅|婴儿车|推车)[^，,。？?]{0,4}(?:借|租)|'
             r'(?:borrow|rent|lend)\w*\s+(?:a\s+)?(?:wheelchair|stroller|pram|buggy)',
             r'借|租|lend|rent|loan'),
}

#: Kinds that are a property of one place. When the question names a reviewed place and
#: asks one of these, a passage about Tokyo in general or about another place cannot
#: answer it ("<that shrine> lends wheelchairs?" is not answered by "many stations have lifts").
PLACE_KINDS = {'price', 'hours', 'closure', 'height', 'booking', 'access', 'lend', 'dynamic', 'exists'}

#: Facts that change and that a passage must name itself (an exhibition, an animal ...).
#: Each group: how a question asks for it, and what a passage stating it contains. Matched
#: by stem, not by the asked word: a passage naming "森万里子展" states an exhibition even
#: though it never says "展览" (blind set 2 analysis; 展望台 is a viewing deck, not a show).
DYNAMIC_GROUPS = [
    (r'展览|特展|企划展|展出|什么展|哪个展|办展|exhibition|exhibit|what.?s on', r'展(?!望)|exhibition|exhibit'),
    (r'熊猫|panda', r'熊猫|panda'),
    (r'拍卖|auction', r'拍卖|auction'),
    (r'祭典|庙会|festival|matsuri', r'祭|festival'),
    (r'花火|烟花|fireworks', r'花火|烟花|fireworks'),
    (r'灯光秀|灯饰|点灯|illumination', r'灯饰|点灯|灯光|illumination'),
    (r'演出|公演|表演|performance', r'演出|公演|表演|上演|剧目|performance'),
    (r'活动|event', r'活动|祭|展(?!望)|灯饰|event|festival'),
]
DYNAMIC = '|'.join(ask for ask, _ in DYNAMIC_GROUPS)

#: "Does <place> have <thing>?": the passage has to name the thing (an animal, a dish...).
_EXISTS = re.compile(r'有没有([一-鿿A-Za-z]{1,6}?)(?=[吗呢啊？?，,。\s]|$)|有([一-鿿A-Za-z]{1,5}?)吗|能看到([一-鿿A-Za-z]{1,6}?)(?=[吗呢啊？?，,。\s]|$)')
#: Not a thing to look for: "有没有好吃的", "有没有什么推荐", "有没有直达".
_VAGUE = re.compile(r'的|什么|哪|推荐|地方|好|便宜|适合|直达|换乘|空|位|人|票|优惠|折扣|中文|英文|办法|必要')

#: Endings of a named place or facility; the characters before them name it.
_FACILITY = (r'外苑|内苑|市场|市場|公园|公園|庭园|博物馆|美术馆|科学馆|水族馆|动物园|乐园|寺|神社|神宫|大社|'
             r'塔|大厦|大楼|商场|商店街|横丁|温泉|汤|溪谷|山|岛|城|机场|空港|码头|剧场|剧院|中心')
# One or more endings in a row (神宫外苑 = 神宫 + 外苑); 山手线, 过山车 are not places.
_MENTION = re.compile(r'([一-鿿]{1,5}?)((?:' + _FACILITY + r')+)(?![线车手路口])')
_WHEN = re.compile(r'(?:这|下|上)?(?:周|星期|礼拜)[一二三四五六日天末]|[今明后昨]天|\d+月\d+[日号]?')
#: Characters that end a word rather than start a name ("去明治神宫" names 明治神宫).
_LEAD = set('去到在和是从带看跟往的了吗呢还或与及把给让跟比就也都请想要能可会这那哪个些几坐乘')
#: A known name plus one of these is the same place or its station.
_GENERIC = ('站', '駅', '附近', '一带', '周边', '地区', 'station')

#: Endings that, on their own, are a kind of place rather than a name.
_CATEGORY = r'市场|公园|庭园|博物馆|美术馆|科学馆|水族馆|动物园|乐园|寺|神社|温泉|机场|商场|商店街|剧场|剧院|大楼|塔|山|岛|城'

_RELATION = re.compile(r'从?([一-鿿A-Za-z]{2,10}?)(?:到|去|至|→|->|前往)([一-鿿A-Za-z]{2,10})')


def asked(question):
    """The kinds of fact a question asks for."""
    q = question.lower()
    kinds = [k for k, (ask, _) in ATTRIBUTES.items() if re.search(ask, q)]
    if re.search(DYNAMIC, q):
        kinds.append('dynamic')
    if thing(question):
        kinds.append('exists')
    if 'lend' in kinds and 'access' in kinds:
        kinds.remove('access')
    return kinds


def thing(question):
    """What an existence question asks about ("有考拉吗" -> 考拉), or None."""
    m = _EXISTS.search(question)
    if not m:
        return None
    word = next(g for g in m.groups() if g)
    return None if _VAGUE.search(word) or len(word) < 2 else word


def mentions(question):
    """Named places or facilities in a Chinese question, e.g. 神宫外苑, 丰洲市场."""
    found = []
    for m in _MENTION.finditer(_WHEN.sub(' ', question)):
        # Only the characters after the last word-ending one name the place:
        # "东京的钱汤" names 钱汤, "去明治神宫" names 明治神宫.
        prefix = re.split('[' + ''.join(_LEAD) + ']', m.group(1))[-1]
        name = prefix + m.group(2)
        # "东京的博物馆美术馆" asks about museums in general, not one named place.
        if re.fullmatch('(?:' + _CATEGORY + ')+', name):
            continue
        if len(name) >= 2:
            found.append(name)
    return found


def unknown(question, aliases, squash):
    """Mentions that no reviewed name covers. A mention is known when a reviewed alias
    equals or contains it, or when it is a reviewed alias plus 站/附近/... ."""
    names = [a for a, _ in aliases]
    missing = []
    for mention in mentions(question):
        m = squash(mention)
        # A name that only is a kind of place ("温泉", "公园") makes nothing known:
        # "大江户温泉" is not the reviewed passage on hot-spring etiquette.
        specific = [a for a in names if len(a) >= 2 and not re.fullmatch('(?:' + _CATEGORY + ')+', a)]
        if any(m == a or m in a or m.endswith(a) for a in specific):
            continue
        if any(m.startswith(a) and m[len(a):] in _GENERIC for a in names if a):
            continue
        missing.append(mention)
    return missing


def evidence(doc):
    return ' '.join([doc.get('title', ''), doc.get('fact', '')] + doc.get('aliases', []))


def covers(kind, doc, question):
    text = evidence(doc)
    if kind == 'dynamic':
        groups = [found for ask, found in DYNAMIC_GROUPS if re.search(ask, question.lower())]
        return any(re.search(found, text, re.I) for found in groups)
    if kind == 'exists':
        word = thing(question)
        return bool(word) and word.lower() in text.lower()
    return bool(re.search(ATTRIBUTES[kind][1], text, re.I))


#: Words that end a place name in "从 A 到 B 最快多久": what follows is the question.
_TAIL = re.compile(r'(最快|大概|要多|多久|多长|怎么|有没有|能不能|可以|直达|不用|的|吗|呢|坐|乘|搭|走|是|需要|几|要)')


_DIRECT_TO = re.compile(r'([一-鿿A-Za-z]{2,8}?)(?:能不能|能否|可不可以|可以|能|有没有|是否)?(?:直达|直通|直接到)([一-鿿A-Za-z]{2,6})')


def ends(question):
    """(origin, destination) of a 'from A to B' or 'does A go straight to B' question."""
    m = _RELATION.search(question) or _DIRECT_TO.search(question)
    if not m:
        return None
    origin = _TAIL.split(re.split('[' + ''.join(_LEAD) + ']', m.group(1))[-1])[0]
    destination = _TAIL.split(m.group(2))[0]
    return (origin, destination) if len(origin) >= 2 and len(destination) >= 2 else None


#: An airport or a line may be named without "airport"/"line" ("羽田", "京成"); a station keeps its 站:
#: "东京站" cut down to "东京" would match every passage.
_AIRPORT = re.compile(r'(?:国际)?(?:机场|空港|airport)$|(?:线|line)$', re.I)


def mentions_end(end, doc, aliases, squash):
    """Whether a passage mentions one end of a route: the name as asked, the name
    without "airport", or another reviewed name of the same entity."""
    text = squash(evidence(doc))
    e = squash(end)
    forms = {e}
    short = _AIRPORT.sub('', e)
    if len(short) >= 2:
        forms.add(short)
    for alias, entity in aliases:
        if len(alias) >= 2 and not re.fullmatch('(?:' + _CATEGORY + ')+', alias) and alias in forms:
            forms |= {a for a, other in aliases if other == entity and len(a) >= 2}
    return any(f in text for f in forms)


def about(doc, places, aliases, squash):
    """Whether a passage is about one of the named places: it belongs to it, or names it."""
    if doc.get('place') in places:
        return True
    text = squash(evidence(doc))
    return any(len(a) >= 2 and a in text for a, entity in aliases if entity in places)


def check(question, docs, aliases, squash, places=()):
    """Keep the passages that can answer; say what could not be covered and why.

    Returns (kept docs, report). The report goes back to the assistant, so it can say
    "I could not verify the booking rules" instead of answering from a related passage.
    """
    report = {'asked': asked(question), 'unknown_entities': unknown(question, aliases, squash),
              'uncovered': [], 'dropped': []}
    kept = docs
    if report['unknown_entities']:
        # A passage may still speak of it in its own words (Mt Fuji in the Roppongi
        # Hills passage); one that does not cannot answer for it.
        kept = [d for d in docs if all(squash(e) in squash(evidence(d)) for e in report['unknown_entities'])]
        if not kept:
            report['dropped'] = [d['id'] for d in docs]
            report['reason'] = 'unknown_entity'
            return [], report
    if places and PLACE_KINDS & set(report['asked']):
        before = kept
        kept = [d for d in kept if about(d, set(places), aliases, squash)]
        if not kept:
            report['dropped'] = [d['id'] for d in before]
            report['reason'] = 'entity_mismatch'
            return [], report
    route = ends(question) if {'duration', 'direct'} & set(report['asked']) else None
    if route:
        before = kept
        kept = [d for d in kept if all(mentions_end(e, d, aliases, squash) for e in route)]
        if not kept:
            report['dropped'] = [d['id'] for d in before]
            report['reason'] = 'relation_unverified'
            return [], report
    kinds = report['asked']
    if kinds:
        useful = [d for d in kept if any(covers(k, d, question) for k in kinds)]
        report['uncovered'] = [k for k in kinds if not any(covers(k, d, question) for d in useful)]
        report['dropped'] = [d['id'] for d in docs if d not in useful]
        kept = useful
        if not kept:
            report['reason'] = 'attribute_uncovered'
    return kept, report
