import pytest

from app.optimization.distance import (
    TRANSIT_OVERHEAD_MINUTES,
    TRANSIT_SPEED_KMH,
    TRANSIT_THRESHOLD_KM,
    distance_matrix,
    estimate_travel_minutes,
    haversine_km,
    hybrid_leg_minutes,
    is_transit_leg,
    path_length_km,
    transit_minutes,
)

TOKYO_STATION = (35.6812, 139.7671)
SHIBUYA_STATION = (35.6580, 139.7016)


def test_known_real_world_distance():
    # Tokyo Station to Shibuya Station is roughly 6.5 km as the crow flies.
    km = haversine_km(*TOKYO_STATION, *SHIBUYA_STATION)
    assert 6.0 < km < 7.0


def test_distance_to_self_is_zero():
    assert haversine_km(*TOKYO_STATION, *TOKYO_STATION) == pytest.approx(0.0)


def test_distance_is_symmetric():
    forward = haversine_km(*TOKYO_STATION, *SHIBUYA_STATION)
    backward = haversine_km(*SHIBUYA_STATION, *TOKYO_STATION)
    assert forward == pytest.approx(backward)


def test_travel_time_scales_with_distance():
    assert estimate_travel_minutes(15.0, avg_speed_kmh=15.0) == pytest.approx(60.0)
    assert estimate_travel_minutes(0.0) == pytest.approx(0.0)


def test_travel_time_rejects_nonpositive_speed():
    with pytest.raises(ValueError):
        estimate_travel_minutes(5.0, avg_speed_kmh=0)


def test_distance_matrix_is_symmetric_with_zero_diagonal():
    points = [TOKYO_STATION, SHIBUYA_STATION, (35.7148, 139.7967)]
    matrix = distance_matrix(points)

    assert len(matrix) == 3
    for i in range(3):
        assert matrix[i][i] == 0.0
        for j in range(3):
            assert matrix[i][j] == pytest.approx(matrix[j][i])


def test_short_leg_keeps_its_walking_time():
    walking = 12.0
    assert hybrid_leg_minutes(0.8, walking) == walking
    assert not is_transit_leg(0.8)


def test_long_leg_switches_to_transit_speed():
    # A 5 km leg is a 60-minute walk on paper; nobody does that.
    walking = 60.0
    result = hybrid_leg_minutes(5.0, walking)

    assert is_transit_leg(5.0)
    assert result == pytest.approx(
        TRANSIT_OVERHEAD_MINUTES + 5.0 / TRANSIT_SPEED_KMH * 60
    )
    assert result < walking


def test_switch_point_is_exactly_the_threshold():
    walking = 99.0
    just_under = TRANSIT_THRESHOLD_KM - 0.001
    just_over = TRANSIT_THRESHOLD_KM + 0.001

    # At the threshold itself the leg is still walked.
    assert hybrid_leg_minutes(TRANSIT_THRESHOLD_KM, walking) == walking
    assert hybrid_leg_minutes(just_under, walking) == walking
    assert hybrid_leg_minutes(just_over, walking) != walking
    assert hybrid_leg_minutes(just_over, walking) == pytest.approx(
        transit_minutes(just_over)
    )


def test_transit_includes_the_overhead_of_taking_it():
    # Not just the ride: walking to the station, waiting, transferring.
    assert transit_minutes(0.0) == pytest.approx(TRANSIT_OVERHEAD_MINUTES)
    assert transit_minutes(5.0) > 5.0 / TRANSIT_SPEED_KMH * 60


def test_transit_is_faster_than_walking_past_the_threshold():
    # The rule only ever makes a long leg cheaper, never more expensive.
    for km in (2.0, 5.0, 12.0):
        walking = estimate_travel_minutes(km, avg_speed_kmh=5.0)
        assert hybrid_leg_minutes(km, walking) < walking


def test_a_leg_is_never_costed_above_walking_it():
    """Guards the perverse incentive that the overhead was added to remove.

    Without the min(), a leg just past the threshold cost 4.5 minutes
    against 18 for one just under it, so the solver preferred longer routes.
    """
    for km in (1.6, 1.8, 2.2):
        walking = estimate_travel_minutes(km, avg_speed_kmh=5.0)
        assert hybrid_leg_minutes(km, walking) <= walking


def test_crossing_the_threshold_does_not_get_much_cheaper():
    """A step down at the threshold is unavoidable with a fixed cut-off, but
    it has to stay small or the solver exploits it."""
    under = estimate_travel_minutes(TRANSIT_THRESHOLD_KM, avg_speed_kmh=5.0)
    over_km = TRANSIT_THRESHOLD_KM + 0.01
    over = hybrid_leg_minutes(over_km, estimate_travel_minutes(over_km, avg_speed_kmh=5.0))

    assert under - over < 3.0


def test_path_length_sums_consecutive_legs():
    points = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)]
    leg = haversine_km(0.0, 0.0, 0.0, 1.0)

    assert path_length_km(points, [0, 1, 2]) == pytest.approx(2 * leg)
    # Open path, not a loop: a single stop costs nothing.
    assert path_length_km(points, [1]) == pytest.approx(0.0)
