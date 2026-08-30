#!/usr/bin/env python3
"""Run day-clustering standalone against any POI dataset.

    python scripts/run_clustering.py --days 5
    python scripts/run_clustering.py --days 3 --cap 4 --text "Tokyo, cafes and temples"
    python scripts/run_clustering.py --days 4 --data ../data/tokyo_pois.json

Prints each day's district makeup and stops so clustering can be inspected
without running the API or the rest of the pipeline.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.candidates.filter import filter_pois  # noqa: E402
from app.models.poi import load_pois  # noqa: E402
from app.nlu.mock_parser import parse_preferences  # noqa: E402
from app.optimization.clustering import (  # noqa: E402
    cluster_by_day,
    dominant_district,
)
from app.optimization.distance import haversine_km  # noqa: E402


def spread_km(pois) -> float:
    """Largest distance between any two stops on a day — a compactness check."""
    if len(pois) < 2:
        return 0.0
    return max(
        haversine_km(a.lat, a.lng, b.lat, b.lng)
        for i, a in enumerate(pois)
        for b in pois[i + 1 :]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=3)
    parser.add_argument("--cap", type=int, help="override daily_intensity_cap")
    parser.add_argument("--text", default="Tokyo trip", help="free-text request")
    parser.add_argument("--data", type=Path, help="POI dataset path")
    args = parser.parse_args()

    pois = load_pois(args.data)
    preferences = parse_preferences(args.text, days=args.days)
    if args.cap is not None:
        preferences = preferences.model_copy(update={"daily_intensity_cap": args.cap})

    candidates = filter_pois(pois, preferences)
    days = cluster_by_day(candidates, args.days, preferences)

    print(f"dataset: {len(pois)} POIs -> {len(candidates)} candidates")
    print(f"request: {args.text!r}")
    print(f"cap: {preferences.daily_intensity_cap} stops/day\n")

    for day_index, stops in sorted(days.items()):
        print(
            f"Day {day_index}  [{dominant_district(stops)}]  "
            f"{len(stops)} stops, spread {spread_km(stops):.1f} km"
        )
        for poi in stops:
            print(f"    - {poi.name}  ({poi.district}, {poi.category})")
        print()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
