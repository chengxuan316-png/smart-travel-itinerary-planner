import socket
from ipaddress import ip_address
from typing import List

import pytest

from app.config import settings
from app.day_routes import catalog as day_routes
from app.models.poi import POI, load_pois
from app.optimization import travel
from app.places import google_places


@pytest.fixture(autouse=True)
def block_external_network(request, monkeypatch):
    """Offline tests may use loopback test servers, but never external services."""
    if request.node.get_closest_marker("live"):
        return

    def check_host(host):
        if isinstance(host, bytes):
            host = host.decode("ascii")
        if host is None or host == "localhost":
            return
        try:
            if ip_address(host).is_loopback:
                return
        except ValueError:
            pass
        # pytest.fail bypasses the application's normal network error fallbacks.
        pytest.fail(f"Offline test attempted external network access to {host!r}")

    resolve = socket.getaddrinfo

    def local_resolve(host, *args, **kwargs):
        check_host(host)
        return resolve(host, *args, **kwargs)

    def local_connect(connect):
        def guarded(sock, address):
            if sock.family in (socket.AF_INET, socket.AF_INET6):
                check_host(address[0])
            return connect(sock, address)
        return guarded

    monkeypatch.setattr(socket, "getaddrinfo", local_resolve)
    monkeypatch.setattr(socket.socket, "connect", local_connect(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", local_connect(socket.socket.connect_ex))


@pytest.fixture(autouse=True)
def fresh_gateway_client(monkeypatch):
    """The gateway client is shared per process; each test starts without one,
    so a test's fake transport never leaks into the next test."""
    from app.llm import gateway
    monkeypatch.setattr(gateway, "_client", None)
    yield
    gateway.close()


@pytest.fixture(autouse=True)
def trips_in_a_temp_file(monkeypatch, tmp_path):
    """Each test gets its own empty trips database, never the real one."""
    monkeypatch.setattr(settings, "trips_db_path", tmp_path / "trips.sqlite3")


@pytest.fixture(autouse=True)
def offline_by_default(monkeypatch):
    """Keep the suite off the network.

    Every credential the app reads from .env has to be cleared here. With a
    key present, pipeline tests would otherwise call the real API on every
    run — slow, flaky, and billable. Tests that exercise a live path set the
    credential back explicitly, or pass a stub.

    This is easy to get wrong by omission: when the Claude parser was added,
    only MAPBOX_TOKEN was cleared, so the first real ANTHROPIC_API_KEY put
    the whole suite on the network — 10s to 48s, and one test failed because
    Claude parsed a phrase differently from the mock. Add new credentials
    here at the same time you add them to Settings.
    """
    monkeypatch.setattr(settings, "mapbox_token", None)
    monkeypatch.setattr(settings, "anthropic_api_key", None)
    monkeypatch.setattr(settings, "google_places_api_key", None)
    monkeypatch.setattr(settings, "llm_gateway_url", None)
    monkeypatch.setattr(settings, "llm_gateway_key", None)
    travel.clear_cache()
    google_places.clear_cache()
    day_routes.clear_cache()


@pytest.fixture(scope="session")
def tokyo_pois() -> List[POI]:
    """The real Phase 1 dataset."""
    return load_pois()


def make_poi(poi_id: str, lat: float, lng: float, **overrides) -> POI:
    """Build a synthetic POI for tests that need controlled geometry."""
    fields = {
        "id": poi_id,
        "name": poi_id.replace("-", " ").title(),
        "lat": lat,
        "lng": lng,
        "district": "TestDistrict",
        "category": "landmark",
        "tags": [],
        "opening_hours": "24/7",
        "avg_stay_minutes": 30,
        "price_tier": "free",
    }
    fields.update(overrides)
    return POI.model_validate(fields)
