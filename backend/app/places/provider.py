"""Which POIs a request is planned from, chosen by the city it names.

The curated local dataset covers its own city: hand-checked hours, free,
and stable enough to test against. Every other city comes from Google
Places when a key is configured. Without one, a request for another city is
refused with an explanation — never quietly answered with the dataset's
city, which is what used to happen.
"""

from dataclasses import dataclass
from typing import List

from app.config import settings
from app.models.poi import POI, load_pois
from app.places import google_places

#: Where a request's POIs came from, as reported to the client.
SOURCE_LOCAL = "local_dataset"
SOURCE_GOOGLE = "google_places"


class PlacesError(Exception):
    """No POIs could be provided for the requested city."""


class UnsupportedCityError(PlacesError):
    """The city needs live data and none is configured."""


class PlacesUnavailableError(PlacesError):
    """Live data is configured but could not be loaded."""


@dataclass(frozen=True)
class CityPlaces:
    city: str
    pois: List[POI]
    source: str


def _same_city(a: str, b: str) -> bool:
    """"Tokyo", "tokyo" and "Tokyo, Japan" are one city."""
    def key(name: str) -> str:
        return name.split(",")[0].strip().casefold()

    return key(a) == key(b)


def places_for_city(city: str) -> CityPlaces:
    dataset_city = settings.poi_dataset_city
    is_dataset_city = not city or _same_city(city, dataset_city)
    if is_dataset_city and not (google_places.is_available() and settings.prefer_live_places):
        return CityPlaces(dataset_city, load_pois(), SOURCE_LOCAL)
    if is_dataset_city:
        # Live first for its ratings; the curated dataset if Google fails.
        try:
            pois = google_places.fetch_city(city or dataset_city)
        except google_places.PlacesApiError:
            pois = []
        if pois:
            return CityPlaces(city or dataset_city, pois, SOURCE_GOOGLE)
        return CityPlaces(dataset_city, load_pois(), SOURCE_LOCAL)

    if not google_places.is_available():
        raise UnsupportedCityError(
            f"{city} isn't available yet: only {dataset_city} works without live "
            f"place data. Set GOOGLE_PLACES_API_KEY in backend/.env to plan other cities."
        )

    try:
        pois = google_places.fetch_city(city)
    except google_places.PlacesApiError as error:
        raise PlacesUnavailableError(f"Couldn't load places for {city}: {error}") from error

    if not pois:
        raise PlacesUnavailableError(
            f"Google Places returned no places with opening hours for {city}."
        )
    return CityPlaces(city, pois, SOURCE_GOOGLE)
