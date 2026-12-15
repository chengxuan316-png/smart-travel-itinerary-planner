"""Authority comes from the current user turn and the original solved trip."""
import re

MOVE = re.compile(r"移(?:动|到|至|去|往)|改期|调换到|调去|挪|调到|调整到|换到|改到|换至|改至|搬到|调至|移成|提前到|推迟到|\b(?:move|shift|reschedule|relocate|transfer|switch|postpone|rearrange)\b", re.I)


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


def move_preview(steps, itinerary, chinese):
    """Describe a single proposed move from the solve, never as an applied edit."""
    moves = [s for s in steps if s.tool == "move_to_day"]
    if len(moves) != 1 or not itinerary or any(
        not s.ok or s.tool not in {"find_places", "move_to_day", "plan", "show_as_preview"}
        for s in steps
    ):
        return None
    args = moves[0].arguments
    if len(args["poi_ids"]) != 1:
        return None
    for day in itinerary.day_plans:
        for stop in day.stops:
            if stop.poi_id == args["poi_ids"][0] and day.day_index == args["day"]:
                if chinese:
                    return f"确认后，{stop.name} 将移至第 {day.day_index} 天，预计 {stop.arrival_time} 到达。"
                return (f"If you apply this plan, {stop.name} will move to day {day.day_index}, "
                        f"with an estimated arrival at {stop.arrival_time}.")
    return ("预览中未能将目标景点排入指定日期。" if chinese else
            "The requested stop could not be scheduled on that day in this preview.")
