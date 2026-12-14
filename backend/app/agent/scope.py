"""Authority comes from the current user turn and the original solved trip."""
import re

MOVE = re.compile(r"移(?:动|到|至|去|往)|改期|调换到|调去|挪|调到|调整到|换到|改到|换至|改至|搬到|调至|移成|提前到|推迟到|\b(?:move|shift|reschedule|relocate|transfer|switch|postpone|rearrange)\b", re.I)
PIN = re.compile(r"点(?:钟)?去|预约|已订|订了|固定|锁定|定在|门票|有票|\b(?:book(?:ed|ing)?|tickets?|reservation|pin|fixed|lock)\b", re.I)
NEGATE = re.compile(r"别|不要|不用|无需|没有|取消|怎么|如何|是否|\b(?:no|not|never|without|cancel|how|don.t)\b", re.I)


def authorized_time(message, minute):
    if not PIN.search(message) or NEGATE.search(message):
        return False
    for m in re.finditer(r"(?<!\d)(\d{1,2})(?::(\d{2})\s*(am|pm)?|点(?:(\d{1,2})分?|半)?|\s*(am|pm)\b)", message.lower()):
        h, suffix = int(m[1]), m[3] or m[5]
        if suffix:
            h = h % 12 + (12 if suffix == "pm" else 0)
        elif h < 12 and re.search("下午|晚上", message[max(0,m.start()-3):m.start()]):
            h += 12
        minutes = int(m[2] or m[4] or (30 if "半" in m[0] else 0))
        if minutes < 60 and h * 60 + minutes == minute:
            return True
    return False


def broad(before, after):
    if before is None or after is None:
        return True
    def index(trip):
        return {s.poi_id: d.day_index for d in trip.day_plans for s in d.stops}
    old, new = index(before), index(after)
    reordered = sum(
        [s.poi_id for s in left.stops] != [s.poi_id for s in right.stops]
        for left, right in zip(before.day_plans, after.day_plans)
    )
    return (reordered >= 3 or len(before.day_plans) != len(after.day_plans)
            or bool(set(old.values()) - set(new.values()))
            or sum(old.get(k) != new.get(k) for k in old.keys() | new.keys()) >= 3)
