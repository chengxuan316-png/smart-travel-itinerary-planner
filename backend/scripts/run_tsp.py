#!/usr/bin/env python3
"""Run stop ordering standalone and compare it against the unordered input.

    python scripts/run_tsp.py --district Asakusa
    python scripts/run_tsp.py --ids senso-ji,tokyo-skytree,sumida-park
    python scripts/run_tsp.py --district Shinjuku --data ../data/tokyo_pois.json

Prints the solved order, the distance saved versus visiting the stops in
dataset order, and which solver ran.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.models.poi import load_pois  # noqa: E402
from app.optimization.distance import (  # noqa: E402
    estimate_travel_minutes,
    path_length_km,
)
from app.optimization.tsp import order_route  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--district", help="order every POI in one district")
    parser.add_argument("--ids", help="comma-separated POI ids to order")
    parser.add_argument("--data", type=Path, help="POI dataset path")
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
        selected = [poi for poi in pois if poi.district.lower() == args.district.lower()]
        if not selected:
            parser.error(f"no POIs in district {args.district!r}")
    else:
        parser.error("pass --district or --ids")

    points = [(poi.lat, poi.lng) for poi in selected]
    baseline_km = path_length_km(points, list(range(len(selected))))

    ordered, km, method = order_route(selected)

    print(f"{len(selected)} stops, solver: {method}\n")
    for position, poi in enumerate(ordered, start=1):
        print(f"  {position}. {poi.name}  ({poi.district})")

    saved = baseline_km - km
    print(f"\n  input order:  {baseline_km:.2f} km")
    print(f"  solved order: {km:.2f} km  ({saved:.2f} km saved)")
    print(f"  est. travel:  {estimate_travel_minutes(km):.0f} min")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
