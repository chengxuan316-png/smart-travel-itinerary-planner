"""Fact check of the assistant's reply, after it is written and before it is returned.

Retrieval decides what evidence the model sees; nothing so far checked that the reply
says only what that evidence says. This module does, without a second model:

1. Claims are pulled out of the reply by type, each tied to its sentence:
   clock times, yen prices (and yuan, when the traveller gave a rate), durations,
   weekday closures, booking rules, direct-route statements, and dynamic facts
   (an exhibition, an animal, an auction, a festival).
2. Each claim is looked for in the evidence of this turn: the tool results the model
   was given, the reviewed facts of every cited source, the solved plan and the
   traveller's own words. Numbers may also be derived from that evidence the way the
   tools themselves derive them: a time is a known time plus or minus a known number of
   minutes (closing time minus the last-entry margin); a price is a known price times a
   party of up to 10, or two known prices added; a duration is a known one, two added,
   or a stay or leg read off the solved plan; a yuan amount is a known yen amount at the
   rate the traveller gave.
3. Sentences that refuse ("无法核实…", "couldn't verify…") and questions are not claims.

What it does not do: judge wording, or check facts that carry no typed value ("the
garden is beautiful"). Those are the reranker's and the coverage check's job.
"""
from dataclasses import dataclass, field
from datetime import date
import json
import re
from typing import Iterable, List, Optional, Set

# ------------------------------------------------------------------ sentences

_SPLIT = re.compile(r'(?<=[。！？!?；;\n])|(?<=\.)\s+')
_REFUSAL = re.compile(
    r'无法核实|无法确认|不能确认|没法确认|无法确定|没有查到|查不到|未能核实|未能查到|没有可靠|不确定|暂时无法|'
    r"couldn'?t verify|cannot verify|can'?t verify|could not (?:verify|confirm)|unable to (?:verify|confirm)|"
    r"not able to (?:verify|confirm)|no reliable|don'?t have (?:verified|reliable)", re.I)


def sentences(text: str) -> List[str]:
    return [s for s in (p.strip() for p in _SPLIT.split(text or "")) if s]


def says_unverified(text: str) -> bool:
    """The reply itself says that something could not be verified."""
    return bool(_REFUSAL.search(text or ""))


def asserts(sentence: str) -> bool:
    return bool(assertive(sentence))


_CLAUSE = re.compile(r'(?<=[，,；;：:])')


def assertive(sentence: str) -> str:
    """The parts of a sentence that assert something. A question asserts nothing; a
    clause that says it could not verify is not a claim, but the clause beside it is:
    "开放时间无法核实，不过一般9:00开门" still claims 9:00."""
    if sentence.rstrip().endswith(("？", "?")):
        return ""
    return "".join(c for c in _CLAUSE.split(sentence) if not _REFUSAL.search(c)).strip()


# ------------------------------------------------------------------ values

_CLOCK = re.compile(r'(?<![\d:：])([01]?\d|2[0-3])[:：]([0-5]\d)(?![\d])(?!\s*[ap]m\b)', re.I)
_CN_CLOCK = re.compile(r'(凌晨|早上|上午|中午|下午|傍晚|晚上)?\s*(\d{1,2})\s*点\s*(半|(\d{1,2})\s*分)?')
_EN_CLOCK = re.compile(r'\b(\d{1,2})(?::([0-5]\d))?\s*(am|pm)\b', re.I)


def times(text: str) -> Set[int]:
    """Clock times as minutes after midnight."""
    found = {int(h) * 60 + int(m) for h, m in _CLOCK.findall(text)}
    for part, hour, half, minute in _CN_CLOCK.findall(text):
        h = int(hour)
        if h > 24:
            continue
        if part in ("下午", "傍晚", "晚上") and h < 12:
            h += 12
        found.add(h * 60 + (30 if half == "半" else int(minute or 0)))
    for hour, minute, half in _EN_CLOCK.findall(text):
        h = int(hour) % 12 + (12 if half.lower() == "pm" else 0)
        found.add(h * 60 + int(minute or 0))
    return found


_YEN = re.compile(r'(\d[\d,]*)\s*(?:日元|日圆|円|yen|JPY)|[¥￥]\s*(\d[\d,]*)', re.I)
_YUAN = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s*(?:元|块|人民币|CNY|RMB)(?!.{0,1}日)', re.I)
_YUAN_NOT_YEN = re.compile(r'日\s*$')


def yen(text: str) -> Set[int]:
    return {int((a or b).replace(",", "")) for a, b in _YEN.findall(text) if (a or b).replace(",", "").isdigit()}


def yuan(text: str) -> Set[float]:
    out = set()
    for m in _YUAN.finditer(text):
        if _YUAN_NOT_YEN.search(text[:m.start(1)]) or text[m.end(1):].lstrip().startswith("日"):
            continue
        out.add(float(m.group(1).replace(",", "")))
    return out


_DURATION = re.compile(
    r'(\d+(?:\.\d+)?)\s*(?:(?:-|~|～|到|至)\s*(\d+(?:\.\d+)?)\s*)?'
    r'(分钟|分(?!之)|mins?\b|minutes?\b|个半小时|个小时|小时|hours?\b|hrs?\b)'
    # "72小时票", "24-hour pass", "24小时营业": the name of a ticket or an opening rule,
    # not how long something takes.
    r'(?!\s*(?:的)?(?:券|票|通票|周游券|车票|卡|营业|开放|有效|pass|ticket|subway|metro|open))', re.I)
#: Advice the assistant gives ("留出2小时", "allow an hour") is not a fact to source.
_ADVICE = re.compile(r'建议|留出|预留|留够|留足|缓冲|至少留|最好留|余量|allow|leave yourself|buffer|give yourself', re.I)
_JSON_MINUTES = re.compile(r'"[a-z_]*min[a-z_]*"\s*:\s*(\d+(?:\.\d+)?)')


def claimed_durations(sentence: str) -> Set[int]:
    """Durations a sentence states as fact: clauses giving advice are left out."""
    return set().union(*[durations(c) for c in _CLAUSE.split(sentence) if not _ADVICE.search(c)] or [set()])


def durations(text: str) -> Set[int]:
    """Durations in minutes. '20-30分钟' gives both ends; '1个半小时' is 90."""
    found = set()
    for low, high, unit in _DURATION.findall(text):
        scale = 60 if unit.lower().startswith(("h", "小", "个")) else 1
        extra = 30 if unit == "个半小时" else 0
        for value in (low, high):
            if value:
                found.add(round(float(value) * scale + extra))
    return found


def json_minutes(text: str) -> Set[int]:
    return {round(float(v)) for v in _JSON_MINUTES.findall(text)}


_WEEKDAY = {"一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6, "天": 6}
_EN_WEEKDAY = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_CN_WEEKDAY = re.compile(r'(?:周|星期|礼拜)([一二三四五六日天])')
_DATE = re.compile(r'(20\d\d)-(\d\d)-(\d\d)')


def weekdays(text: str) -> Set[int]:
    found = {_WEEKDAY[d] for d in _CN_WEEKDAY.findall(text)}
    low = text.lower()
    found |= {i for i, name in enumerate(_EN_WEEKDAY) if name in low or name[:3] + "s" in low}
    return found


def dated_weekdays(text: str) -> Set[int]:
    out = set()
    for y, m, d in _DATE.findall(text):
        try:
            out.add(date(int(y), int(m), int(d)).weekday())
        except ValueError:
            pass
    return out


# ------------------------------------------------------------------ claim kinds

_HOURS = re.compile(r'开门|关门|开放|营业|闭馆|闭园|入场|入馆|入园|最晚|末班|首班|open|close|last (?:entry|admission|train)|first train', re.I)
_CLOSURE = re.compile(r'休馆|闭馆|休园|闭园|休息|关门|不开|不营业|定休|closed|shut', re.I)
_OPEN_DAILY = re.compile(r'全年无休|无休|每天(?:都)?开|全年开放|open (?:daily|every day|all year)', re.I)
_FREE = re.compile(r'免费|不要钱|不收费|free (?:entry|admission|of charge)|is free|admission free', re.I)
_BOOKING = re.compile(
    r'(?:需要|必须|得|要|无需|不需要|不用|不必|免|可以|建议|最好)[^。，,；;！!？?]{0,8}?(?:预约|预订|预定|订票|买票|购票|抽签)|'
    r'(?:预约|预订|门票)\s*(?:制|必须|才能|开放|开售|发售)|'
    r'(?:reservations?|bookings?|tickets?)\s+(?:are\s+|is\s+)?(?:required|needed|necessary|recommended|not (?:required|needed))|'
    r'(?:need|have) to (?:book|reserve)|book (?:ahead|in advance)|advance (?:booking|reservation|tickets?)', re.I)
_OWN_ACTION = re.compile(r'已(?:经)?(?:为你|帮你|给你)?(?:预订|预约|订)|订好了|I(?:\'ve| have)? booked|booked it|固定在', re.I)
_DIRECT = re.compile(
    r'直达|直通|不用换乘|无需换乘|不需要换乘|不换乘|一趟车|(?:需要|要|得)换乘|换乘一次|'
    r'direct (?:train|line|route|bus|service|connection)|no (?:transfers?|changes?)\b|without (?:changing|transferring|a transfer)|'
    r'(?:transfer|change) at\b', re.I)
_DYNAMIC = re.compile(r'大熊猫|熊猫|特展|企划展|展览|拍卖|祭典|花火|烟花|灯光秀|演出|panda|exhibition|auction|festival|fireworks|illumination', re.I)
#: What evidence of each dynamic fact looks like: by stem, as in knowledge/coverage.py
#: ("森万里子展" is evidence of an exhibition; 展望台 is a viewing deck).
_DYNAMIC_EVIDENCE = [
    (r'展览|特展|企划展|exhibition', r'展(?!望)|exhibition|exhibit'),
    (r'熊猫|panda', r'熊猫|panda'),
    (r'拍卖|auction', r'拍卖|auction'),
    (r'祭典|festival', r'祭|festival'),
    (r'花火|烟花|fireworks', r'花火|烟花|fireworks'),
    (r'灯光秀|illumination', r'灯饰|点灯|灯光|illumination'),
    (r'演出|performance', r'演出|公演|表演|上演|剧目|performance'),
]


def dynamic_supported(word: str, facts: str) -> bool:
    for ask, found in _DYNAMIC_EVIDENCE:
        if re.fullmatch(ask, word, re.I):
            return bool(re.search(found, facts, re.I))
    return word in facts.lower()

_BOOKING_EVIDENCE = re.compile(r'预约|预订|预售|开售|发售|网购|抽签|售票|窗口|reserv|book|ticket|advance', re.I)
_DIRECT_EVIDENCE = re.compile(r'直达|直通|换乘|直接相连|direct|transfer', re.I)
_CLOSURE_EVIDENCE = re.compile(r'休|闭|closed|"status"\s*:\s*"closed"', re.I)
_OPEN_EVIDENCE = re.compile(r'无休|每天|全年|daily|every day', re.I)
_JSON_AMOUNT = r'"(?:(?:price|subtotal|total|cost|fee|amount|admission|ticket)[a-z_]*|[a-z_]*_jpy)'
_FREE_EVIDENCE = re.compile(r'免费|free|"price[a-z_]*"\s*:\s*0\b', re.I)


@dataclass
class Evidence:
    """Everything a reply may rest on this turn, with what can be derived from it."""
    text: str           # tool results, plan, traveller's words
    facts: str          # reviewed facts of cited sources and knowledge evidence
    user: str
    times: Set[int] = field(default_factory=set)
    #: Times outside the solved plan: what a venue's hours may rest on. A plan that starts
    #: the day at 09:00 says nothing about when a museum opens.
    venue_times: Set[int] = field(default_factory=set)
    minutes: Set[int] = field(default_factory=set)
    prices: Set[int] = field(default_factory=set)
    weekdays: Set[int] = field(default_factory=set)
    yuan: Set[float] = field(default_factory=set)
    multipliers: Set[int] = field(default_factory=set)

    @classmethod
    def build(cls, tool_results: Iterable[str], facts: Iterable[str], plans: Iterable[str], user: str,
              today: Optional[date] = None):
        facts_text = "\n".join(f for f in facts if f)
        plan_text = "\n".join(p for p in plans if p)
        text = "\n".join(list(tool_results) + [facts_text, plan_text, user, str(today or "")])
        ev = cls(text=text, facts=facts_text + "\n" + "\n".join(tool_results), user=user)
        ev.times = times(text)
        ev.venue_times = times("\n".join(list(tool_results) + [facts_text, user]))
        ev.minutes = durations(text) | json_minutes(text)
        # Stays and legs from the solved plan: "09:00-10:30 Senso-ji", then the next stop.
        spans = [(int(a[:2]) * 60 + int(a[3:]), int(b[:2]) * 60 + int(b[3:]))
                 for a, b in re.findall(r'(\d\d:\d\d)-(\d\d:\d\d)', plan_text)]
        for i, (start, end) in enumerate(spans):
            if end > start:
                ev.minutes.add(end - start)
            if i + 1 < len(spans) and 0 < spans[i + 1][0] - end <= 240:
                ev.minutes.add(spans[i + 1][0] - end)
        # Amounts the tools computed: "subtotal": 12000, "price_jpy": 1000, "subtotal_cny": 600.
        ev.prices = yen(text) | {int(v) for v in re.findall(_JSON_AMOUNT + r'(?<!_cny)"\s*:\s*(\d+)', text)}
        ev.yuan = {float(v) for v in re.findall(r'"[a-z_]*_cny"\s*:\s*(\d+(?:\.\d+)?)', text)}
        ev.weekdays = weekdays(ev.facts) | dated_weekdays(text) | weekdays(user)
        # Counts a price may be multiplied by: a party of up to 10, and the counts the
        # traveller gave (3 people, 5 days, 4 nights) and their products (15 person-days).
        counts = set(range(1, 11)) | {int(n) for n in re.findall(r'(?<![\d.])\d{1,3}(?![\d.])', user) if 0 < int(n) <= 365}
        ev.multipliers = counts | {a * b for a in counts for b in counts if a * b <= 400}
        return ev

    # Each `supports_*` is a pure function of the evidence: same reply, same verdict.
    def supports_time(self, t: int, venue_hours: bool = False) -> bool:
        known = self.venue_times if venue_hours else self.times
        if t in known:
            return True
        return any(t == e + d or t == e - d for e in known for d in self.minutes if d)

    def supports_duration(self, d: int, approximate: bool) -> bool:
        known = self.minutes
        if d in known:
            return True
        if approximate and any(abs(d - k) <= max(5, 0.2 * k) for k in known):
            return True
        return any(a + b == d for a in known for b in known)

    def supports_yen(self, v: int) -> bool:
        known = self.prices
        if v in known or v == 0 and _FREE_EVIDENCE.search(self.facts):
            return True
        if any(p and v % p == 0 and v // p in self.multipliers for p in known):
            return True
        return any(a + b == v for a in known for b in known)

    def totals(self, reply: str) -> Set[int]:
        """Amounts the reply itself works out from supported ones: its intermediate
        figures (5,000 x 15 = 75,000, with or without a unit) and sums of up to four of
        them ("合计 218,400 日元"). Only numbers that appear in the reply are candidates,
        so the closure stays small and cannot invent a total the reply does not show."""
        numbers = {int(n.replace(",", "")) for n in re.findall(r'\d{1,3}(?:,\d{3})+|\d{3,7}', reply)}
        parts = sorted(n for n in numbers if n and self.supports_yen(n))[:24]
        out = set(parts)
        from itertools import combinations
        for size in (2, 3, 4):
            out |= {sum(c) for c in combinations(parts, size)}
        return out

    def supports_yuan_from(self, v: float, yen_values: Set[int]) -> bool:
        if self.supports_yuan(v):
            return True
        rates = [float(n) for n in re.findall(r'\d+(?:\.\d+)?', self.user) if 0 < float(n) <= 100]
        return any(abs(v - p / r) <= max(1.0, 0.06 * p / r) for r in rates for p in yen_values if p)

    def supports_yuan(self, v: float) -> bool:
        if v in self.yuan or v in yuan(self.user) or str(int(v)) in self.user:
            return True
        rates = [float(n) for n in re.findall(r'\d+(?:\.\d+)?', self.user) if 0 < float(n) <= 100]
        bases = set(self.prices)
        bases |= {a + b for a in self.prices for b in self.prices}
        for r in rates:
            for p in bases:
                for converted in (p / r, p * r):
                    if converted and abs(v - converted) <= max(1.0, 0.06 * converted):
                        return True
        return False


@dataclass
class Claim:
    sentence: str
    kind: str
    value: str

    def as_dict(self):
        return {"sentence": self.sentence, "kind": self.kind, "value": self.value}


def _fmt(m: int) -> str:
    return f"{m // 60:02d}:{m % 60:02d}"


def claim_kinds(reply: str) -> List[str]:
    """The kind of every typed claim a reply makes, supported or not (one entry per
    claim). Same extraction as `unsupported`; the ablation's denominator."""
    out: List[str] = []
    for s in sentences(reply):
        s = assertive(s)
        if not s:
            continue
        out += ["hours"] * len(times(s)) + ["price"] * (len(yen(s)) + len(yuan(s)) + bool(_FREE.search(s)))
        out += ["duration"] * len(claimed_durations(s))
        out += ["closure"] * ((len(weekdays(s)) if _CLOSURE.search(s) else 0) + bool(_OPEN_DAILY.search(s)))
        out += ["direct"] * bool(_DIRECT.search(s))
        out += ["booking"] * bool(_BOOKING.search(s) and not _OWN_ACTION.search(s))
        out += ["dynamic"] * len(set(w.lower() for w in _DYNAMIC.findall(s)))
    return out


def claim_count(reply: str) -> int:
    return len(claim_kinds(reply))


def unsupported(reply: str, ev: Evidence) -> List[Claim]:
    """Claims in the reply that the evidence neither states nor derives."""
    bad: List[Claim] = []
    derived = ev.totals(reply)
    for whole in sentences(reply):
        s = assertive(whole)
        if not s:
            continue
        approx = bool(re.search(r'约|大约|大概|左右|差不多|about|around|roughly|~|～', s, re.I))
        hours = bool(_HOURS.search(s))
        for t in sorted(times(s)):
            if not ev.supports_time(t, hours):
                bad.append(Claim(whole, "time", _fmt(t)))
        for v in sorted(yen(s)):
            if not ev.supports_yen(v) and v not in derived:
                bad.append(Claim(whole, "price", f"{v} yen"))
        for v in sorted(yuan(s)):
            if not ev.supports_yuan_from(v, derived | ev.prices):
                bad.append(Claim(whole, "price", f"{v:g} yuan"))
        # A clock time like "9:30" is not a duration; durations need a unit.
        for d in sorted(claimed_durations(s)):
            if not ev.supports_duration(d, approx):
                bad.append(Claim(whole, "duration", f"{d} min"))
        if _FREE.search(s) and not _FREE_EVIDENCE.search(ev.facts):
            bad.append(Claim(whole, "price", "free"))
        if _CLOSURE.search(s):
            for w in sorted(weekdays(s)):
                if w not in ev.weekdays or not _CLOSURE_EVIDENCE.search(ev.facts):
                    bad.append(Claim(whole, "closure", _EN_WEEKDAY[w]))
        if _OPEN_DAILY.search(s) and not _OPEN_EVIDENCE.search(ev.facts):
            bad.append(Claim(whole, "closure", "open every day"))
        if _BOOKING.search(s) and not _OWN_ACTION.search(s) and not _BOOKING_EVIDENCE.search(ev.facts):
            bad.append(Claim(whole, "booking", _BOOKING.search(s).group(0)))
        if _DIRECT.search(s) and not _DIRECT_EVIDENCE.search(ev.facts):
            bad.append(Claim(whole, "direct", _DIRECT.search(s).group(0)))
        for word in sorted(set(w.lower() for w in _DYNAMIC.findall(s))):
            if not dynamic_supported(word, ev.facts):
                bad.append(Claim(whole, "dynamic", word))
    return bad


# ------------------------------------------------------------------ repair

_KIND_CN = {"time": "时间", "price": "价格", "duration": "耗时", "closure": "开放/休馆日",
            "booking": "预约规则", "direct": "直达/换乘关系", "dynamic": "展览、活动或动物信息"}
_KIND_EN = {"time": "times", "price": "prices", "duration": "travel or visit times",
            "closure": "opening days", "booking": "booking rules", "direct": "direct-route details",
            "dynamic": "event, exhibition or animal details"}


def failing_sentences(claims: List[Claim]) -> List[str]:
    out: List[str] = []
    for c in claims:
        if c.sentence not in out:
            out.append(c.sentence)
    return out


def regenerate_instruction(claims: List[Claim]) -> str:
    """Ask for new versions of the failing sentences only. Blind set 2: asked to rewrite
    the whole reply, the model also dropped correct parts (an immigration reminder), so
    the rest of the reply is now kept as written and only these sentences are replaced."""
    targets = failing_sentences(claims)
    numbered = "\n".join(
        f"{i}. {sentence}\n   unsupported: " + ", ".join(f"{c.kind} {c.value}" for c in claims if c.sentence == sentence)
        for i, sentence in enumerate(targets, 1))
    return ("(System: fact check. These sentences of your reply state values that no tool result, "
            "cited source or the plan in this turn supports:\n" + numbered + "\n"
            f"Reply with exactly {len(targets)} numbered line(s), one corrected version per sentence, "
            "in the same order and language: keep everything else the sentence says, and remove the "
            "unsupported values or say plainly that you could not verify them. Leave a line empty after "
            "its number to drop that sentence. Add no new times, prices, durations or rules. "
            "Nothing else, no tool calls.)")


_NUMBERED = re.compile(r'^\s*(\d+)\s*[.、)）:：]\s?(.*)$')


def splice(reply: str, claims: List[Claim], answer: str) -> Optional[str]:
    """Put the corrected sentences back in place; None when the answer does not give one
    line per failing sentence (then the caller removes the sentences instead)."""
    targets = failing_sentences(claims)
    found = {}
    for line in (answer or "").splitlines():
        m = _NUMBERED.match(line)
        if m and 1 <= int(m.group(1)) <= len(targets):
            found[int(m.group(1))] = m.group(2).strip()
    if len(found) != len(targets):
        if len(targets) == 1 and answer and answer.strip() and not _NUMBERED.match(answer.strip().splitlines()[0]):
            found = {1: answer.strip()}
        else:
            return None
    out = reply
    for i, sentence in enumerate(targets, 1):
        out = out.replace(sentence, found[i], 1)
    return re.sub(r'\n{3,}', '\n\n', out).strip()


def strip(reply: str, claims: List[Claim], chinese: bool) -> str:
    """Remove every sentence that holds an unsupported claim; say what was removed."""
    drop = {c.sentence for c in claims}
    kept = [s for s in sentences(reply) if s not in drop]
    kinds = []
    for c in claims:
        if c.kind not in kinds:
            kinds.append(c.kind)
    if chinese:
        notice = "以下信息无法核实，已从回答中删除：" + "、".join(_KIND_CN[k] for k in kinds) + "。"
    else:
        notice = "I couldn't verify some details, so I left them out: " + ", ".join(_KIND_EN[k] for k in kinds) + "."
    body = ("" if chinese else " ").join(kept).strip()
    return (body + "\n" + notice) if body else notice


def tool_texts(messages) -> List[str]:
    return [m.get("content") or "" for m in messages if m.get("role") == "tool"]


def facts_of(sources) -> List[str]:
    return [json.dumps(s, ensure_ascii=False) for s in sources]
