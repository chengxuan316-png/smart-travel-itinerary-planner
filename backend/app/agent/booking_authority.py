"""Only bind a local itinerary time to an explicit instruction in this user turn."""
import re
from datetime import date, timedelta
from unicodedata import normalize

from app.venue_rules import VENUES


def _norm(text):
    return " ".join(normalize("NFKC", text).casefold().split())


def _zh(n):
    digits = "零一二三四五六七八九"
    if n < 10:
        return digits[n]
    tens, ones = divmod(n, 10)
    return (digits[tens] if tens > 1 else "") + "十" + (digits[ones] if ones else "")


_ORDINALS = ("first second third fourth fifth sixth seventh eighth ninth tenth "
             "eleventh twelfth thirteenth fourteenth").split()


def _day_pattern(day, start):
    ordinal = _ORDINALS[day - 1]
    forms = [rf"第\s*(?:0?{day}|{_zh(day)})\s*(?:天|日)",
             rf"\b(?:day\s*0?{day}|(?:the\s+)?{ordinal}\s+day)\b"]
    if start and (date.max - start).days >= day - 1:
        visit = start + timedelta(days=day - 1)
        forms.extend([rf"(?<!\d){visit.isoformat()}(?!\d)",
                      rf"(?<!\d)(?:{visit.year}年)?0?{visit.month}月0?{visit.day}[日号]"])
    return re.compile("|".join(forms))


# A day and a clock are removed only if they denote the exact tool arguments.
# The rest must still match a complete instruction, so ranges, stray numbers,
# questions, uncertain times and unrelated names cannot provide authorization.
_CLOCK = re.compile(
    r"(?<!\d)(上午|早上|中午|下午|晚上|凌晨)?\s*(\d{1,2}|[零一二两三四五六七八九十]{1,3})"
    r"(?:\s*:\s*(\d{2})\s*(am|pm)?|点(?:钟)?(?:(\d{1,2})分?|(半))?|\s*(am|pm)\b)(?!\d)"
)
_HOURS = {_zh(i): i for i in range(24)}
_HOURS["两"] = 2


def _minute(match):
    period, hour, mm, suffix, cn_mm, half, meridiem = match.groups()
    h = int(hour) if hour.isdecimal() else _HOURS.get(hour, -1)
    m = int(mm or cn_mm or (30 if half else 0))
    ampm = suffix or meridiem
    if not 0 <= h < 24 or m >= 60 or (period and ampm):
        return None
    if period or ampm:
        if not 1 <= h <= 12:
            return None
        if period == "中午" and h not in (11, 12, 1, 2):
            return None
        if period == "中午":
            h = h if h >= 11 else h + 12
        else:
            h = h % 12 + (12 if ampm == "pm" or period in ("下午", "晚上") else 0)
    return h * 60 + m


# Whitelist the remaining action around the venue. A bare mention of tickets,
# a lookup, and a request to buy a ticket do not request a local schedule edit.
_ZH_ACTION = re.compile(
    r"(?:请|麻烦)?(?:帮我|给我|我想|我要|我们想)?(?:把|将)?"
    r"(?:(?:固定|锁定|定在|安排在|安排到)(?:在|到)?(?:去|参观)?@"
    r"|@(?:的时间|的行程)?(?:固定|锁定|定在|安排在|安排到)(?:在|到)?"
    r"|去@|@(?:我想|我要)?去"
    r"|(?:我|我们)?(?:已(?:经)?)?(?:订了|买了|预约了|预订了|已订|已预约)(?:的)?@(?:的)?(?:门票|票|预约)?"
    r"|@(?:的)?(?:票|门票)?(?:我)?(?:已订好|已订|已预约|订好了|已买好))"
    r"(?:吧|谢谢)?"
)
_EN_ACTION = re.compile(
    r"(?:please )?(?:(?:pin|lock(?: in)?|schedule|fix) (?:a visit to )?@"
    r"|(?:we|i) (?:have|have got|already have) (?:@ tickets?|(?:a reservation|tickets?) (?:at|for|to) @)"
    r"|(?:we |i )?(?:have |already )?booked @|@ is booked)"
)
_STOP = re.compile(r"别|不要|不用|无需|不想|不能|不改|不动|不变|取消|算了|撤销|先不|暂不|\b(?:no|not|never|cancel|don't|don’t)\b")
_QUERY = re.compile(r"[?吗]|还有票|余票|是否|可否|能否|如果|假如|或者|还是|也行|\b(?:if|available|availability)\b")


_REVISION = re.compile(r"^(?:或|改为|改成|改到|换成|算了|还是|不对|等一下|instead\b|or\b|actually\b)")


def _action(text, name):
    if not name or text.count(name) != 1:
        return False
    masked = text.replace(name, "@")
    if _ZH_ACTION.fullmatch(re.sub(r"\s+", "", masked)):
        return True
    return bool(_EN_ACTION.fullmatch(_norm(masked)))


_PIN_ALIASES = {
    "tokyo-skytree": ("Skytree", "晴空塔", "天空树", "スカイツリー"),
    "meiji-shrine": ("明治神宮", "Meiji Jingu"),
    "senso-ji": ("Sensō-ji", "Sensōji"),
    "tokyo-tower": ("東京タワー",),
    "shibuya-sky": ("涩谷天空", "涩谷观景台"),
    "shibuya-crossing": ("澀谷十字路口", "渋谷スクランブル交差点"),
    "ueno-park": ("上野公园", "上野公園"),
}


def _names(poi_id, place):
    # Retrieval aliases include nearby landmarks, districts and even artist
    # names. Only venue-specific identifiers can grant write authority.
    names = [place.name]
    if poi_id in VENUES:
        names.extend([VENUES[poi_id]["title"], poi_id, poi_id.replace("-", " "), poi_id.replace("-", "")])
        names.extend(_PIN_ALIASES.get(poi_id, ()))
    return {_norm(name) for name in names if name.strip()}


def _target(text, places):
    return {key for key, place in places.items()
            if any(_action(text, name) for name in _names(key, place))}


def _clauses(message):
    text = _norm(message.replace("\n", "。"))
    return [c.strip() for c in re.split(r"[,;。!]|\.(?:\s|$)", text) if c.strip()]


def _protected(clause, day_pattern):
    remaining, count = day_pattern.subn("#", clause)
    return count == 1 and bool(re.fullmatch(
        r"(?:请)?(?:#(?:的行程)?(?:不要|别|不用|不)(?:改动?|动|调整|变)|(?:不要|别|不用)(?:改动?|动|调整)#(?:的行程)?)"
        r"|(?:please )?(?:don['’]t|do not) (?:change|touch|edit) #", remaining
    ))


def protected_changes(message, before, after, start):
    """Flag solver side effects on a day the traveller asked to leave alone."""
    if not before or not after:
        return []
    clauses = _clauses(message)

    def stops(trip):
        return {d.day_index: [(s.poi_id, s.arrival_time, s.departure_time, s.booked)
                              for s in d.stops] for d in trip.day_plans}

    old, new = stops(before), stops(after)
    return [day for day in old if old[day] != new.get(day)
            and any(_protected(c, _day_pattern(day, start)) for c in clauses)]


def authorized_booking(message, *, places, poi_id, day, minute, start):
    """Do not combine the place in one clause with a time or verb in another."""
    if not message or not 1 <= day <= len(_ORDINALS):
        return False
    clauses = _clauses(message)
    if any("@" in c or "\x00" in c or _QUERY.search(c) or _REVISION.search(c) for c in clauses):
        return False
    expected_day = _day_pattern(day, start)
    allowed = False
    for clause in clauses:
        if _STOP.search(clause):
            # A separate, explicit restriction on another day does not veto this one.
            if expected_day.search(clause) or not any(
                _protected(clause, _day_pattern(d, start)) for d in range(1, len(_ORDINALS) + 1)
            ):
                return False
            continue
        rest, days = expected_day.subn("\x00", clause)
        clocks = list(_CLOCK.finditer(rest))
        if days != 1 or len(clocks) != 1 or _minute(clocks[0]) != minute:
            # Two competing times for the same stop require clarification.
            if clocks and any(name in clause for name in _names(poi_id, places[poi_id])):
                return False
            continue
        rest = _CLOCK.sub("\x00", rest)
        # Only remove prepositions leading directly into a consumed day/time.
        rest = re.sub(r"(?:\b(?:on|at|for)\s*)?\x00", " ", rest)
        if _target(_norm(rest), places) == {poi_id}:
            allowed = True
    return allowed
