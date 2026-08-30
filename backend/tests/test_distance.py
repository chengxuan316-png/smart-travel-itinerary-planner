import pytest

from app.optimization.distance import (
    distance_matrix,
    estimate_travel_minutes,
    haversine_km,
    path_length_km,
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


def test_path_length_sums_consecutive_legs():
    points = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0)]
    leg = haversine_km(0.0, 0.0, 0.0, 1.0)

    assert path_length_km(points, [0, 1, 2]) == pytest.approx(2 * leg)
    # Open path, not a loop: a single stop costs nothing.
    assert path_length_km(points, [1]) == pytest.approx(0.0)
