#!/usr/bin/env python3
"""Add Google place ids to the curated dataset, so its places can show photos.

    python scripts/resolve_place_ids.py --dry-run   # show what would be written
    python scripts/resolve_place_ids.py             # write data/tokyo_pois.json

One Text Search per POI that has no id yet, asking only for `places.id`
(the cheapest, IDs-only tier) and biased to within a few hundred metres of
the POI, so the top result is the place itself. Place ids are the one part
of Places data Google allows to be stored indefinitely, which is why they
can live in the dataset while photos are always fetched fresh.

Needs GOOGLE_PLACES_API_KEY in backend/.env. Safe to re-run: POIs that
already have an id are skipped.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402

from app.config import settings  # noqa: E402

ENDPOINT = "https://places.googleapis.com/v1/places:searchText"
BIAS_METRES = 400.0


def resolve(poi: dict, key: str) -> str:
    response = httpx.post(
        ENDPOINT,
        headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": "places.id"},
        json={
            "textQuery": f"{poi['name']}, {poi['district']}, {settings.poi_dataset_city}",
            "pageSize": 1,
            "locationBias": {
                "circle": {
                    "center": {"latitude": poi["lat"], "longitude": poi["lng"]},
                    "radius": BIAS_METRES,
                }
            },
        },
        timeout=10.0,
    )
    response.raise_for_status()
    places = response.json().get("places") or []
    return places[0]["id"] if places else ""


def with_ids(raw: str, ids: dict) -> str:
    """The dataset text with a "google_place_id" line added per resolved POI.

    Edits the text rather than re-serialising it, so nothing else in the
    file changes (re-dumping would rewrite 35.6720 as 35.672, for one).
    """
    for poi_id, place_id in ids.items():
        start = raw.index(f'"id": {json.dumps(poi_id)}')
        end = raw.index("\n  }", start)
        raw = raw[:end] + f',\n    "google_place_id": {json.dumps(place_id)}' + raw[end:]
    return raw


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    key = settings.google_places_api_key
    if not key:
        sys.exit("GOOGLE_PLACES_API_KEY is not set in backend/.env")

    path = Path(settings.poi_data_path)
    raw = path.read_text(encoding="utf-8")
    pois = json.loads(raw)
    todo = [poi for poi in pois if not poi.get("google_place_id")]
    print(f"{len(todo)} of {len(pois)} POIs need a place id")

    found = {}
    for poi in todo:
        try:
            place_id = resolve(poi, key)
        except httpx.HTTPError as error:
            sys.exit(f"Stopped at {poi['id']}: {error}")
        print(f"  {poi['id']:28} {place_id or '(no match)'}")
        if place_id:
            found[poi["id"]] = place_id

    if args.dry_run:
        print("Dry run: nothing written.")
        return
    path.write_text(with_ids(raw, found), encoding="utf-8")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
