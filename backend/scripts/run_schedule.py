#!/usr/bin/env python3
"""Run time-window scheduling standalone against any set of stops.

    python scripts/run_schedule.py --district Shinjuku
    python scripts/run_schedule.py --district Shinjuku --text "Tokyo, nightlife"
    python scripts/run_schedule.py --ids senso-ji,tokyo-skytree --text "late starts"
    python scripts/run_schedule.py --district Ginza --offline

Prints the solved timetable, the waiting gaps, and anything that could not
be fitted with the reason — so opening-hours behaviour can be inspected
without the API or the frontend.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.hours import format_minutes  # noqa: E402
from app.models.poi import load_pois  # noqa: E402
from app.nlu.mock_parser import parse_preferences  # noqa: E402
from app.optimization.schedule import schedule_day  # noqa: E402
from app.optimization.travel import build_travel_matrix  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--district", help="schedule every POI in one district")
    parser.add_argument("--ids", help="comma-separated POI ids to schedule")
    parser.add_argument("--text", default="Tokyo", help="free-text request")
    parser.add_argument("--data", type=Path, help="POI dataset path")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="skip the routing API and use estimated travel times",
    )
    args = parser.parse_args()

    pois = load_pois(args.data)

    if args.ids:
        wanted = [poi_id.strip() for poi_id in args.ids.split(",")]
        by_id = {poi.id: poi for poi in pois}
        missing = [poi_id for poi_id in wanted if poi_id not in by_id]
        if missing:
            parser.error(f"unknown POI ids: {', '.join(missing)}")
        selected = [by_id[poi_id] for poi_id in wanted]
    elif args.district:
        selected = [p for p in pois if p.district.lower() == args.district.lower()]
        if not selected:
            parser.error(f"no POIs in district {args.district!r}")
    else:
        parser.error("pass --district or --ids")

    preferences = parse_preferences(args.text, days=1)
    matrix = build_travel_matrix(
        [(p.lat, p.lng) for p in selected], token="" if args.offline else None
    )
    result = schedule_day(selected, matrix, preferences)

    day = f"{format_minutes(preferences.day_start_minute)}-{format_minutes(preferences.day_end_minute)}"
    print(f"request:  {args.text!r}")
    print(f"day:      {day}   travel: {matrix.source}   solver: {result.method}")
    print(f"stops:    {len(result.stops)} scheduled, {len(result.dropped)} dropped\n")

    previous_departure = None
    for stop in result.stops:
        if previous_departure is not None:
            gap = stop.arrival_minute - previous_departure
            if gap > 0:
                print(f"           ({gap} min travelling or waiting)")
        print(
            f"  {format_minutes(stop.arrival_minute)}-"
            f"{format_minutes(stop.departure_minute)}  {stop.poi.name}"
            f"   [open {stop.poi.opening_hours}]"
        )
        previous_departure = stop.departure_minute

    for poi in result.dropped:
        print(f"  dropped: {poi.name}   [open {poi.opening_hours}, "
              f"needs {poi.avg_stay_minutes} min]")

    print(f"\n  travelling: {result.travel_minutes:.0f} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
