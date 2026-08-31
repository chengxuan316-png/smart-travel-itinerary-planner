import pytest

from app.optimization.distance import (
    TRANSIT_OVERHEAD_MINUTES,
    TRANSIT_SPEED_KMH,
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


def walk_minutes(km: float) -> float:
    """Walking time at a typical pace, for legs without routed data."""
    return estimate_travel_minutes(km, avg_speed_kmh=5.0)


def test_short_leg_keeps_its_walking_time():
    walking = walk_minutes(0.8)
    assert hybrid_leg_minutes(0.8, walking) == walking
    assert not is_transit_leg(0.8, walking)


def test_long_leg_switches_to_transit():
    # A 5 km leg is a 60-minute walk on paper; nobody does that.
    walking = walk_minutes(5.0)
    result = hybrid_leg_minutes(5.0, walking)

    assert is_transit_leg(5.0, walking)
    assert result == pytest.approx(
        TRANSIT_OVERHEAD_MINUTES + 5.0 / TRANSIT_SPEED_KMH * 60
    )
    assert result < walking


def test_crossover_falls_out_of_the_comparison():
    """No cut-off is asserted: the modes simply cross where they cross.

    With a 12-minute overhead, 5 km/h walking and 20 km/h transit that lands
    near 1.3 km — walking below, transit above, and equal in between.
    """
    assert not is_transit_leg(1.0, walk_minutes(1.0))
    assert is_transit_leg(2.0, walk_minutes(2.0))

    crossover = next(
        km / 100 for km in range(1, 500) if is_transit_leg(km / 100, walk_minutes(km / 100))
    )
    assert 1.2 < crossover < 1.5


def test_cost_is_continuous_across_the_crossover():
    """The reason for dropping the threshold: no step where going slightly
    further suddenly gets cheaper, which the solver would exploit."""
    step = 0.01
    previous = hybrid_leg_minutes(0.5, walk_minutes(0.5))

    km = 0.5
    while km < 4.0:
        km += step
        current = hybrid_leg_minutes(km, walk_minutes(km))
        # Never cheaper than the shorter leg, and never a visible jump.
        assert current >= previous - 1e-9, f"cost fell going from {km - step} to {km}"
        assert current - previous < 0.5
        previous = current


def test_transit_includes_the_overhead_of_taking_it():
    # Not just the ride: walking to the station, waiting, transferring.
    assert transit_minutes(0.0) == pytest.approx(TRANSIT_OVERHEAD_MINUTES)
    assert transit_minutes(5.0) > 5.0 / TRANSIT_SPEED_KMH * 60


def test_a_leg_is_never_costed_above_walking_it():
    for km in (0.4, 1.6, 2.2, 9.0):
        walking = walk_minutes(km)
        assert hybrid_leg_minutes(km, walking) <= walking


def test_an_awkward_walking_route_tips_to_transit_sooner():
    """Same distance, different walking route quality.

    A 1 km leg with a clean route stays walked; one that routing says takes
    25 minutes — a river or a rail cutting in the way — switches to transit.
    """
    assert not is_transit_leg(1.0, 12.0)
    assert is_transit_leg(1.0, 25.0)


def test_path_length_sums_consecutive_legs():
    points = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)]
    leg = haversine_km(0.0, 0.0, 0.0, 1.0)

    assert path_length_km(points, [0, 1, 2]) == pytest.approx(2 * leg)
    # Open path, not a loop: a single stop costs nothing.
    assert path_length_km(points, [1]) == pytest.approx(0.0)
