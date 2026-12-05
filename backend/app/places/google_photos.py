"""One photo per place, from Google Places, fetched fresh every time.

Two requests: Place Details asks for the place's `photos` (the cheapest,
IDs-only tier), and Place Photo turns the first photo's name into an image
URL (`skipHttpRedirect` returns the URL as JSON instead of the bytes).

Nothing here is stored. Google's terms let a place id be kept indefinitely
but say a photo name cannot be cached and expires, so it is looked up again
for each request; the key never leaves the server.
"""

import json
import logging
import re
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_PLACES = "https://places.googleapis.com/v1"
_TIMEOUT_SECONDS = 6.0

#: A Google place id: letters, digits, underscores and dashes. Checked so a
#: crafted id can never become a different API path.
_PLACE_ID = re.compile(r"^[A-Za-z0-9_-]{10,300}$")

MAX_WIDTH_PX = 1600


def is_available() -> bool:
    return bool(settings.google_places_api_key) and settings.google_places_photos


def valid_place_id(place_id: str) -> bool:
    return bool(_PLACE_ID.match(place_id))


#: How many of Google's photos to consider; it lists the most relevant first.
_PHOTO_CANDIDATES = 6


def pick_photo(photos: list) -> dict:
    """The photo that will look best on a wide card.

    Google's first photo is often a portrait snapshot or a close-up, which
    crops badly to a 4:3 tile. Among the first few, prefer a large landscape
    one, then any landscape one, then Google's own first choice. Uses only
    the sizes Place Details already returned: no extra requests.
    """
    candidates = photos[:_PHOTO_CANDIDATES]

    def size(photo: dict) -> tuple:
        return int(photo.get("widthPx") or 0), int(photo.get("heightPx") or 0)

    def landscape(photo: dict) -> bool:
        width, height = size(photo)
        return height > 0 and width >= 1.25 * height

    for photo in candidates:
        if landscape(photo) and size(photo)[0] >= 1200:
            return photo
    for photo in candidates:
        if landscape(photo):
            return photo
    return photos[0]


def fetch_photo(place_id: str, max_width: int = 480) -> Optional[dict]:
    """The place's best card photo as {photo_uri, author_name, author_uri, maps_uri}.

    None when the place has no photo or Google could not be reached: a card
    without a photo still works, so this never raises.
    """
    if not is_available() or not valid_place_id(place_id):
        return None
    key = settings.google_places_api_key or ""
    width = max(1, min(int(max_width), MAX_WIDTH_PX))

    try:
        details = httpx.get(
            f"{_PLACES}/places/{place_id}",
            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": "photos"},
            timeout=_TIMEOUT_SECONDS,
        )
        if details.status_code != 200:
            logger.warning("Place Details for a photo answered %s", details.status_code)
            return None
        photos = details.json().get("photos") or []
        if not photos:
            return None
        photo = pick_photo(photos)
        name = photo.get("name", "")
        if not name.startswith(f"places/{place_id}/photos/"):
            return None

        media = httpx.get(
            f"{_PLACES}/{name}/media",
            params={"maxWidthPx": width, "skipHttpRedirect": "true"},
            headers={"X-Goog-Api-Key": key},
            timeout=_TIMEOUT_SECONDS,
        )
        if media.status_code != 200:
            logger.warning("Place Photo answered %s", media.status_code)
            return None
        photo_uri = media.json().get("photoUri")
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Could not fetch a place photo (%s)", error)
        return None

    if not photo_uri:
        return None
    author = (photo.get("authorAttributions") or [{}])[0]
    return {
        "photo_uri": photo_uri,
        "author_name": author.get("displayName"),
        "author_uri": author.get("uri"),
        "maps_uri": photo.get("googleMapsUri"),
    }


# --- cities -----------------------------------------------------------------

_SEARCH = f"{_PLACES}/places:searchText"
_city_lock = Lock()


def _load_city_ids(path: Path) -> Dict[str, str]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def city_place_id(city: str) -> Optional[str]:
    """A city's Google place id, looked up once and then kept.

    The lookup asks Text Search for `places.id` only (the IDs-only tier).
    Keeping the id is allowed; photos for it are still fetched fresh.
    """
    name = city.strip()
    if not name or not is_available():
        return None
    path = Path(settings.city_place_ids_path)
    with _city_lock:
        known = _load_city_ids(path)
    if name in known:
        return known[name]

    try:
        response = httpx.post(
            _SEARCH,
            headers={
                "X-Goog-Api-Key": settings.google_places_api_key or "",
                "X-Goog-FieldMask": "places.id",
            },
            json={"textQuery": name, "pageSize": 1},
            timeout=_TIMEOUT_SECONDS,
        )
        if response.status_code != 200:
            logger.warning("City lookup answered %s", response.status_code)
            return None
        places = response.json().get("places") or []
    except (httpx.HTTPError, ValueError) as error:
        logger.warning("Could not look up a city (%s)", error)
        return None

    place_id = places[0].get("id") if places else None
    if not place_id or not valid_place_id(place_id):
        return None
    with _city_lock:
        known = _load_city_ids(path)
        known[name] = place_id
        try:
            path.write_text(
                json.dumps(dict(sorted(known.items())), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
        except OSError as error:
            # Costs a repeat lookup next time, nothing worse.
            logger.warning("Could not save a city place id (%s)", error)
    return place_id


def fetch_city_photo(city: str, max_width: int = 800) -> Optional[dict]:
    place_id = city_place_id(city)
    return fetch_photo(place_id, max_width) if place_id else None
