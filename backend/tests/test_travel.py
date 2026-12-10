import httpx
import pytest

from app.optimization.travel import (
    MAX_MATRIX_POINTS,
    SOURCE_ESTIMATE,
    SOURCE_MAPBOX,
    build_travel_matrix,
    clear_cache,
)

SENSO_JI = (35.7148, 139.7967)
NAKAMISE = (35.7137, 139.7964)
SUMIDA = (35.7168, 139.8016)

POINTS = [SENSO_JI, NAKAMISE, SUMIDA]

MATRIX_RESPONSE = {
    "code": "Ok",
    "durations": [[0, 104.7, 532.0], [104.7, 0, 577.6], [532.0, 577.6, 0]],
    "distances": [[0, 145.2, 738.9], [145.2, 0, 802.3], [738.9, 802.3, 0]],
}


def response(status: int, payload: dict) -> httpx.Response:
    """A response with its request attached, as httpx requires before
    raise_for_status() can be called."""
    return httpx.Response(
        status, json=payload, request=httpx.Request("GET", "https://api.mapbox.com/")
    )


@pytest.fixture(autouse=True)
def _clear_matrix_cache():
    clear_cache()
    yield
    clear_cache()


def test_estimates_when_no_token_is_configured():
    matrix = build_travel_matrix(POINTS, token="")

    assert matrix.source == SOURCE_ESTIMATE
    assert matrix.is_estimated
    assert matrix.minutes[0][1] > 0
    assert matrix.minutes[0][0] == 0.0


def test_uses_mapbox_when_a_token_is_available(monkeypatch):
    def fake_get(url, params=None, timeout=None):
        assert "directions-matrix" in url
        # Mapbox wants lng,lat — verify we are not sending lat,lng.
        assert "139.7967,35.7148" in url
        assert params["access_token"] == "tok"
        return response(200, MATRIX_RESPONSE)

    monkeypatch.setattr(httpx, "get", fake_get)
    matrix = build_travel_matrix(POINTS, token="tok", profile="walking")

    assert matrix.source == SOURCE_MAPBOX
    assert not matrix.is_estimated
    assert matrix.minutes[0][1] == pytest.approx(104.7 / 60)
    assert matrix.kilometres[0][2] == pytest.approx(0.7389)


def test_real_walking_time_exceeds_the_straight_line_estimate(monkeypatch):
    estimated = build_travel_matrix(POINTS, token="")

    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: response(200, MATRIX_RESPONSE)
    )
    clear_cache()
    routed = build_travel_matrix(POINTS, token="tok")

    # Streets are longer than straight lines; this is the whole point of
    # calling the API.
    assert routed.kilometres[0][2] > estimated.kilometres[0][2]


def test_estimate_lands_near_the_real_walking_numbers():
    """The fallback has to be honest, not just present.

    These are real Mapbox walking results for these Asakusa stops. The
    estimate should land within about 30% of them — before the detour factor
    and walking speed were calibrated, it was optimistic by roughly 4x on
    time, which would have promised a pace nobody could keep.
    """
    real_km = {(0, 2): 0.74, (1, 2): 0.80, (0, 1): 0.15}
    real_minutes = {(0, 2): 8.9, (1, 2): 9.6, (0, 1): 1.7}

    matrix = build_travel_matrix(POINTS, token="", profile="walking")

    for (i, j), expected in real_km.items():
        assert matrix.kilometres[i][j] == pytest.approx(expected, rel=0.35)
    for (i, j), expected in real_minutes.items():
        assert matrix.minutes[i][j] == pytest.approx(expected, rel=0.35)


def test_estimate_uses_a_profile_appropriate_speed():
    walking = build_travel_matrix(POINTS, token="", profile="walking")
    driving = build_travel_matrix(POINTS, token="", profile="driving")

    assert driving.minutes[0][2] < walking.minutes[0][2]
    # Distance does not change with the profile, only the time does.
    assert driving.kilometres[0][2] == pytest.approx(walking.kilometres[0][2])


def test_long_legs_are_recosted_as_transit(monkeypatch):
    """Routed walking times survive on short legs and are replaced on long ones."""
    from app.optimization.distance import TRANSIT_OVERHEAD_MINUTES, TRANSIT_SPEED_KMH

    # Point 2 is deliberately far: a 6 km walk Mapbox reports as 72 minutes.
    far = [SENSO_JI, NAKAMISE, (35.6595, 139.7005)]
    payload = {
        "code": "Ok",
        "durations": [[0, 104.7, 4320.0], [104.7, 0, 4400.0], [4320.0, 4400.0, 0]],
        "distances": [[0, 145.2, 6000.0], [145.2, 0, 6100.0], [6000.0, 6100.0, 0]],
    }
    monkeypatch.setattr(httpx, "get", lambda *a, **k: response(200, payload))

    matrix = build_travel_matrix(far, token="tok", profile="walking")

    # Short leg: untouched.
    assert matrix.minutes[0][1] == pytest.approx(104.7 / 60)
    # Long leg: re-costed at transit speed, not left as a 72-minute walk.
    assert matrix.minutes[0][2] == pytest.approx(
        TRANSIT_OVERHEAD_MINUTES + 6.0 / TRANSIT_SPEED_KMH * 60
    )
    assert matrix.minutes[0][2] < 4320.0 / 60
    # Distance is unchanged — only the time reflects the mode.
    assert matrix.kilometres[0][2] == pytest.approx(6.0)


def test_non_walking_profiles_are_not_recosted(monkeypatch):
    payload = {
        "code": "Ok",
        "durations": [[0, 60.0, 900.0], [60.0, 0, 950.0], [900.0, 950.0, 0]],
        "distances": [[0, 145.2, 6000.0], [145.2, 0, 6100.0], [6000.0, 6100.0, 0]],
    }
    monkeypatch.setattr(httpx, "get", lambda *a, **k: response(200, payload))

    matrix = build_travel_matrix(POINTS, token="tok", profile="cycling")

    # Cycling was an explicit choice; a long leg stays a bike ride.
    assert matrix.minutes[0][2] == pytest.approx(900.0 / 60)


def test_falls_back_when_the_request_fails(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(httpx, "get", boom)
    matrix = build_travel_matrix(POINTS, token="tok")

    assert matrix.source == SOURCE_ESTIMATE
    assert matrix.minutes[0][1] > 0


def test_falls_back_on_a_non_ok_payload(monkeypatch):
    monkeypatch.setattr(
        httpx,
        "get",
        lambda *a, **k: response(200, {"code": "NoRoute"}),
    )
    matrix = build_travel_matrix(POINTS, token="tok")
    assert matrix.source == SOURCE_ESTIMATE


def test_falls_back_on_an_http_error(monkeypatch):
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: response(401, {"message": "no"})
    )
    matrix = build_travel_matrix(POINTS, token="tok")
    assert matrix.source == SOURCE_ESTIMATE


def test_unroutable_leg_falls_back_for_that_pair_only(monkeypatch):
    partial = {
        "code": "Ok",
        "durations": [[0, None, 532.0], [None, 0, 577.6], [532.0, 577.6, 0]],
        "distances": [[0, None, 738.9], [None, 0, 802.3], [738.9, 802.3, 0]],
    }
    monkeypatch.setattr(httpx, "get", lambda *a, **k: response(200, partial))
    matrix = build_travel_matrix(POINTS, token="tok")

    assert matrix.source == SOURCE_MAPBOX
    assert matrix.minutes[0][1] > 0  # estimated, not left as None
    assert matrix.minutes[0][2] == pytest.approx(532.0 / 60)


def test_too_many_points_estimates_without_calling(monkeypatch):
    def fail(*args, **kwargs):
        raise AssertionError("should not call the API")

    monkeypatch.setattr(httpx, "get", fail)
    points = [(35.6 + i * 0.001, 139.7) for i in range(MAX_MATRIX_POINTS + 1)]

    assert build_travel_matrix(points, token="tok").source == SOURCE_ESTIMATE


def test_fewer_than_two_points_needs_no_matrix(monkeypatch):
    monkeypatch.setattr(
        httpx, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call"))
    )
    assert build_travel_matrix([SENSO_JI], token="tok").minutes == [[0.0]]
    assert build_travel_matrix([], token="tok").minutes == []


def test_repeat_requests_are_served_from_cache(monkeypatch):
    calls = []

    def counting_get(*args, **kwargs):
        calls.append(1)
        return response(200, MATRIX_RESPONSE)

    monkeypatch.setattr(httpx, "get", counting_get)

    build_travel_matrix(POINTS, token="tok")
    build_travel_matrix(POINTS, token="tok")

    assert len(calls) == 1


# --- lines on the map ------------------------------------------------------------


def test_walking_legs_are_drawn_along_streets_and_transit_legs_are_not(monkeypatch):
    """Each walk gets Mapbox's street line; a transit hop gets none (the map
    draws an arc), since a walking line is not where the train goes."""
    from app.optimization import pipeline

    # No token is set (conftest), so matrices are estimated offline; only the
    # street lines are faked.
    asked = []

    def fake_street_paths(hops, profile):
        asked.extend(hops)
        return [[[b[1], b[0]], [round((a[1] + b[1]) / 2, 6), a[0]], [b[1], b[0]]] for a, b in hops]

    monkeypatch.setattr(pipeline, "street_paths", fake_street_paths)

    plan = pipeline.build_itinerary("", 2, city="Tokyo")

    legs = [leg for day in plan.day_plans for leg in day.legs]
    walks = [leg for leg in legs if leg.mode == "walk"]
    transit = [leg for leg in legs if leg.mode == "transit"]
    assert walks and all(leg.path for leg in walks)
    assert all(leg.path is None for leg in transit)
    assert len(asked) == len(walks)  # one request per walk, none for transit


def test_no_token_means_no_street_lines():
    from app.optimization import pipeline

    plan = pipeline.build_itinerary("", 2, city="Tokyo")

    assert all(leg.path is None for day in plan.day_plans for leg in day.legs)


def test_street_path_is_cached_per_hop(monkeypatch):
    from app.config import settings
    from app.optimization import travel

    monkeypatch.setattr(settings, "mapbox_token", "pk.test")
    calls = []

    class Answer:
        status_code = 200

        @staticmethod
        def json():
            return {"routes": [{"geometry": {"coordinates": [[139.7, 35.6], [139.71, 35.61]]}}]}

    monkeypatch.setattr(travel.httpx, "get", lambda *a, **k: calls.append(a) or Answer())
    hop = ((35.6, 139.7), (35.61, 139.71))

    first = travel.street_paths([hop, hop], "walking")
    travel.street_paths([hop], "walking")

    assert first[0] == [[139.7, 35.6], [139.71, 35.61]]
    assert len(calls) == 1
