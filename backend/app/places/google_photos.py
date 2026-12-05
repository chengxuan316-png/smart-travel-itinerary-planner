"""One photo per place, from Google Places, fetched fresh every time.

Two requests: Place Details asks for the place's `photos` (the cheapest,
IDs-only tier), and Place Photo turns the first photo's name into an image
URL (`skipHttpRedirect` returns the URL as JSON instead of the bytes).

Nothing here is stored. Google's terms let a place id be kept indefinitely
but say a photo name cannot be cached and expires, so it is looked up again
for each request; the key never leaves the server.
"""

import logging
import re
from typing import Optional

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


def fetch_photo(place_id: str, max_width: int = 480) -> Optional[dict]:
    """The place's first photo as {photo_uri, author_name, author_uri, maps_uri}.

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
        photo = photos[0]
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
