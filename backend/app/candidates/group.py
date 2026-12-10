"""Planning for a group: everyone's preferences folded into one trip.

The planner still solves one itinerary. What changes is what it is asked
for: the travellers' interests are blended into one set of weights, every
must-see joins the trip, places someone would rather skip are left out, and
the day runs at the slowest traveller's pace. Afterwards each stop says whom
it is for, and each traveller gets a tally, so an unfair plan is visible.

Pure functions, no I/O: the pipeline calls them before and after the solve.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Mapping, Optional, Sequence

from app.candidates.filter import _matches_any
from app.models.poi import POI

#: Each traveller's interests are scaled to this total before averaging:
#: the weight of two interests picked in the filter row (2.0 each).
#:
#: Without it, someone who ticks eight interests would outweigh someone who
#: ticks one eight to one, though they care about the trip equally. Scaled,
#: each traveller brings the same total; a long list spreads it thinner.
PER_TRAVELLER_WEIGHT = 4.0

YOU = "You"


@dataclass(frozen=True)
class Traveller:
    name: str
    #: tag -> weight, as the traveller gave them (before scaling).
    interests: Mapping[str, float] = field(default_factory=dict)
    must_visit: Sequence[str] = ()
    avoid: Sequence[str] = ()
    stops_per_day: Optional[int] = None
    is_you: bool = False


@dataclass
class GroupRequest:
    """What the group, together, asks the planner for."""

    tag_weights: Dict[str, float]
    must_visit: List[str]
    avoid: List[str]
    stops_per_day: Optional[int]
    notes: List[str]


def blend(travellers: Sequence[Traveller]) -> GroupRequest:
    """Fold everyone's preferences into one request."""
    notes: List[str] = []

    with_interests = [t for t in travellers if any(w > 0 for w in t.interests.values())]
    weights: Dict[str, float] = {}
    for traveller in with_interests:
        total = sum(w for w in traveller.interests.values() if w > 0)
        for tag, weight in traveller.interests.items():
            if weight > 0:
                share = weight / total * PER_TRAVELLER_WEIGHT / len(with_interests)
                weights[tag] = weights.get(tag, 0.0) + share

    must = list(dict.fromkeys(poi for t in travellers for poi in t.must_visit))
    wanted_by = {poi: [t.name for t in travellers if poi in t.must_visit] for poi in must}

    avoid: List[str] = []
    for traveller in travellers:
        for poi in traveller.avoid:
            if poi in wanted_by:
                # Someone asked for it by name: a must-see outranks a "rather not".
                fans = [name for name in wanted_by[poi] if name != traveller.name]
                if fans:
                    notes.append(
                        f"{_names(fans)} {_wants(fans)} {{{poi}}}, which {traveller.name} "
                        "would rather skip. It stays in: a must-see wins."
                    )
                continue
            if poi not in avoid:
                avoid.append(poi)

    paces = [(t.stops_per_day, t.name) for t in travellers if t.stops_per_day]
    stops_per_day = None
    if paces:
        stops_per_day, slowest = min(paces)
        if len({p for p, _ in paces}) > 1:
            notes.append(
                f"Days hold {stops_per_day} stops, {slowest}'s pace: the group goes at its slowest."
            )

    return GroupRequest(weights, must, avoid, stops_per_day, notes)


def fans_of(poi: POI, travellers: Sequence[Traveller]) -> List[str]:
    """Who this stop is for: travellers who named it or share its interests."""
    return [
        t.name
        for t in travellers
        if poi.id in t.must_visit or (t.interests and _matches_any(poi, list(t.interests)))
    ]


def tally(
    travellers: Sequence[Traveller],
    planned: Sequence[POI],
    names: Mapping[str, str],
) -> List[dict]:
    """Per traveller: stops for them, and which of their must-sees made it."""
    planned_ids = {poi.id for poi in planned}
    rows = []
    for traveller in travellers:
        missing = [poi for poi in traveller.must_visit if poi not in planned_ids]
        rows.append({
            "name": traveller.name,
            "is_you": traveller.is_you,
            "stops_for_them": sum(1 for poi in planned if traveller.name in fans_of(poi, [traveller])),
            "must_visit_total": len(traveller.must_visit),
            "must_visit_placed": len(traveller.must_visit) - len(missing),
            "missing": [names.get(poi, poi) for poi in missing],
        })
    return rows


def _names(names: Sequence[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _wants(names: Sequence[str]) -> str:
    return "wants" if len(names) == 1 and names[0] != YOU else "want"
