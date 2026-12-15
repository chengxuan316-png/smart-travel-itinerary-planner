"""Permissions for a single assistant turn, independent of the model and history."""
import re
from unicodedata import normalize

from app.agent.booking_authority import _day_pattern
from app.models.hours import format_minutes


# Recognising a possible edit only permits drafting it. It cannot grant auto-apply.
_ONLY = re.compile(
    r"只(?:想|要|是|用)?(?:查|问|了解|知道|确认|看一下|咨询|读)|只问不改|"
    r"(?:不要|别|不许|禁止|不用|无需|不必)(?:帮我)?(?:修改|改动|调整|更改|变更|改|动)(?:我的|原)?(?:行程|计划|安排)"
    r"|\b(?:read[- ]only|just (?:check|tell|show|look)|no (?:edits|changes)|"
    r"(?:do not|don['’]t|never) (?:make changes|modify|edit|change|update))\b"
)
_QUERY = re.compile(
    r"[?吗呢么]|是否|可否|有无|能不能|会不会|有没有|行不行|多少|多长|多远|几点|多久|哪[里儿些个天]|如何|为什么|是什么|是啥|几号|几时|开放日|休馆|人均|票还|实时|下雨|"
    r"余票|还有票|票价|营业时间|开放时间|天气|费用|路线查询|请问|查[一查下看询]|"
    r"查询|帮我查|告诉我|介绍|估算|算一下|看一下|看看|推荐|解释|列出|想知道|了解|咨询|"
    r"开门时间|关门时间|营业吗|开不开|有票|有空|还有没有|能否|交通时间|票务|"
    r"(?:时刻表|价格|车费|预算明细|行程表|路线图|路线|的行程|的安排)[。! ]*$|"
    r"^(?:is|are|does|do|can|could|will|would|has|have|should)\b|\b(?:what|where|when|why|who|how|which|"
    r"available|availability|opening hours|weather|forecast|cost|price|fare|tell me|"
    r"ticket prices?|departure time|hours of operation|summari[sz]e|describe|look for|"
    r"show me|list|check|look up|find|search|estimate|recommend|explain|compare)\b"
)
# A distinct edit clause in a mixed turn may form a proposal. Merely mentioning
# a time, POI or ticket in a question does not authorise an edit.
_EDIT = re.compile(
    r"^(?:再|然后|顺便|请|帮我|麻烦|能不能帮我|可以帮我|我想|想要|给我){0,4}"
    r"(?:添加|加上|加个|加入|增加|移除|删除|删掉|取消|去掉|换成|改成|调整|安排|固定|锁定|调换|预览|"
    r"(?:把|将).{1,60}(?:改|调|移|换|放|挪|加|删|推迟|提前|固定|锁定)|"
    r"(?:第.{1,3}天|每天).{0,20}(?:改为|改成|移到|加上|换成|推迟|提前|固定去))"
    r"|^(?:(?:and |then |please |also |can (?:you|u|we) |could (?:you|we) )+)?"
    r"(?:add|remove|move|shift|drop|replace|reschedule|schedule|fit in|preview|pin|set|make)\b"
)
_SCENARIO = re.compile(
    r"(?:如果|假如|要是|假设|万一).{0,60}(?:出门|出发|行程|改成|改为|放到|挪到|移到|去掉|删掉|加上|推迟|提前|换成|安排|错过)"
    r"|(?:出发|出门|换成|改成|去掉|提前|推迟).{0,25}会(?:怎样|怎么样|错过)|预览"
    r"|\b(?:what if|suppose|if (?:we|i)|what would|would (?:we|i)).{0,70}"
    r"(?:start|leave|left|skip|dropp?|move|add|swap|replac|remov|delay|earlier|later|miss|itinerary)"
    r"|\bbetter without\b|\bpreview\b"
)


def query_only(message):
    text = normalize("NFKC", message).casefold().strip()
    if _ONLY.search(text):
        return True
    if _SCENARIO.search(text) and not re.search(
        r"余票|有票|票还|票价|门票|天气|会下雨|是否开放|几点开门|\b(?:tickets?|availability|weather|forecast)\b", text
    ):
        return False
    if not _QUERY.search(text):
        # A terse ticket lookup and a statement about a ticket already held
        # need different treatment. The booking guard still verifies every slot.
        return bool(re.search(r"(?:门票|\btickets?)[。!. ]*$", text) and not re.search(
            r"已订|已买|已预约|订了|买了|预约了|\b(?:have|booked|bought)\b", text
        ))
    for part in re.split(r"[,;。!?\n]|\.\s+", text):
        part = part.strip()
        if _EDIT.search(part) and not re.search(
            r"吗|是否|还有票|余票|票还|几点|多少|多久|如何|为什么|是不是|能否|告诉我|查一下|"
            r"\b(?:available|availability|cost|how much)\b", part
        ):
            return False
    return True


# Direct application is intentionally narrow. Match the complete user command
# AND the final plan delta, never just an action word or a tool name.
_SHIFT = re.compile(
    r"(?:请)?(?:帮我)?(?:把|将)?#(?:的出发时间|的出门时间)?(?:推迟|延后)([一二两三四五六七八九1-9])"
    r"(?:个)?小时(?:出门|出发)?[。!]?"
)
_SHIFT_EN = re.compile(r"(?:please )?(?:start|leave on) # ([1-9]|one|two) hours? later[.!]?")


def exact_departure_shift(message, original, candidate, before, after):
    """Only one named day's start can change. Its previous end must survive."""
    if before is None or after is None:
        return False
    old_hours = {h.day_index: h for h in original.day_hours}
    new_hours = {h.day_index: h for h in candidate.day_hours}
    if len(new_hours) != len(candidate.day_hours) or len(old_hours) != len(original.day_hours):
        return False
    changed = [n for n in old_hours.keys() | new_hours.keys() if old_hours.get(n) != new_hours.get(n)]
    if len(changed) != 1 or changed[0] not in new_hours:
        return False
    day = changed[0]
    if candidate != original.model_copy(update={"day_hours": candidate.day_hours}):
        return False
    text = normalize("NFKC", message).strip().casefold()
    masked, count = _day_pattern(day, original.start_date).subn("#", text)
    if count != 1:
        return False
    match = _SHIFT.fullmatch("".join(masked.split())) or _SHIFT_EN.fullmatch(masked)
    if not match:
        return False
    value = match[1]
    hours = int(value) if value.isdecimal() else {"one": 1, "two": 2, "两": 2}.get(value)
    if hours is None:
        hours = "零一二三四五六七八九".index(value)
    prior = next((d for d in before.day_plans if d.day_index == day), None)
    if not prior or not prior.hours_start or not prior.hours_end:
        return False
    h, m = map(int, prior.hours_start.split(":"))
    wanted = new_hours[day]
    if wanted.start_minute != (h + hours) * 60 + m or format_minutes(wanted.end_minute) != prior.hours_end:
        return False
    # Even an exact tool call can reorder other days or displace stops.
    def signature(trip):
        return {d.day_index: [(s.poi_id, s.booked, None if d.day_index == day else
                              (s.arrival_time, s.departure_time)) for s in d.stops] for d in trip.day_plans}

    return signature(before) == signature(after)
