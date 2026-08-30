import itertools

import pytest

from app.optimization.distance import distance_matrix, path_length_km
from app.optimization.tsp import (
    EXACT_SOLVE_MAX_POIS,
    METHOD_EXACT,
    METHOD_HEURISTIC,
    METHOD_TRIVIAL,
    order_route,
)
from tests.conftest import make_poi


def brute_force_best_length(pois) -> float:
    points = [(poi.lat, poi.lng) for poi in pois]
    return min(
        path_length_km(points, order)
        for order in itertools.permutations(range(len(pois)))
    )


def line_pois(count: int, spacing: float = 0.01):
    """POIs evenly spaced along a line of latitude."""
    return [make_poi(f"p{i}", 35.6, 139.7 + i * spacing) for i in range(count)]


def test_empty_and_single_stop_days():
    assert order_route([]) == ([], 0.0, METHOD_TRIVIAL)

    single = line_pois(1)
    ordered, km, method = order_route(single)
    assert ordered == single and km == 0.0 and method == METHOD_TRIVIAL


def test_exact_solver_finds_the_known_optimal_order():
    # Four points on a line, shuffled. The optimal open path walks the line.
    ordered_pois = line_pois(4)
    shuffled = [ordered_pois[2], ordered_pois[0], ordered_pois[3], ordered_pois[1]]

    ordered, km, method = order_route(shuffled)

    assert method == METHOD_EXACT
    assert [poi.id for poi in ordered] in (
        ["p0", "p1", "p2", "p3"],
        ["p3", "p2", "p1", "p0"],
    )
    assert km == pytest.approx(brute_force_best_length(shuffled), rel=1e-6)


def test_exact_solver_matches_brute_force_on_scattered_points():
    scattered = [
        make_poi("a", 35.66, 139.70),
        make_poi("b", 35.71, 139.80),
        make_poi("c", 35.69, 139.70),
        make_poi("d", 35.67, 139.77),
        make_poi("e", 35.72, 139.77),
        make_poi("f", 35.65, 139.75),
    ]
    _, km, method = order_route(scattered)

    assert method == METHOD_EXACT
    assert km == pytest.approx(brute_force_best_length(scattered), rel=1e-6)


def test_heuristic_runs_above_the_cutoff_and_returns_a_valid_permutation():
    pois = line_pois(EXACT_SOLVE_MAX_POIS + 3)
    shuffled = pois[::-1][:4] + pois[4:]

    ordered, km, method = order_route(shuffled)

    assert method == METHOD_HEURISTIC
    assert sorted(poi.id for poi in ordered) == sorted(poi.id for poi in shuffled)
    assert len(ordered) == len(shuffled)
    assert km > 0


def test_heuristic_beats_the_unordered_baseline():
    pois = [
        make_poi("s0", 35.60, 139.70),
        make_poi("s1", 35.75, 139.85),
        make_poi("s2", 35.62, 139.72),
        make_poi("s3", 35.73, 139.83),
        make_poi("s4", 35.64, 139.74),
        make_poi("s5", 35.71, 139.81),
        make_poi("s6", 35.66, 139.76),
        make_poi("s7", 35.69, 139.79),
        make_poi("s8", 35.68, 139.78),
        make_poi("s9", 35.67, 139.77),
    ]
    points = [(poi.lat, poi.lng) for poi in pois]
    baseline = path_length_km(points, list(range(len(pois))))

    _, km, method = order_route(pois)

    assert method == METHOD_HEURISTIC
    assert km < baseline


def test_heuristic_solves_a_line_optimally():
    # A line has an obvious optimum, so the heuristic should find it exactly.
    pois = line_pois(EXACT_SOLVE_MAX_POIS + 2)
    shuffled = [pois[5], pois[1], pois[9], pois[0], pois[3], pois[7], pois[2], pois[8], pois[4], pois[6]]

    ordered, km, _ = order_route(shuffled)
    ids = [poi.id for poi in ordered]

    assert ids in (
        [f"p{i}" for i in range(len(pois))],
        [f"p{i}" for i in reversed(range(len(pois)))],
    )
    matrix = distance_matrix([(p.lat, p.lng) for p in pois])
    assert km == pytest.approx(sum(matrix[i][i + 1] for i in range(len(pois) - 1)))


def test_ordering_is_reproducible():
    pois = line_pois(5)
    shuffled = [pois[3], pois[0], pois[4], pois[1], pois[2]]

    first = order_route(shuffled)
    second = order_route(shuffled)

    assert [p.id for p in first[0]] == [p.id for p in second[0]]
    assert first[1] == pytest.approx(second[1])


def test_input_list_is_not_mutated():
    pois = line_pois(4)
    original = list(pois)
    order_route(pois)
    assert pois == original


def test_real_day_of_stops_is_ordered_sensibly(tokyo_pois):
    asakusa = [poi for poi in tokyo_pois if poi.district == "Asakusa"]
    points = [(poi.lat, poi.lng) for poi in asakusa]
    baseline = path_length_km(points, list(range(len(asakusa))))

    _, km, method = order_route(asakusa)

    assert method == METHOD_EXACT
    assert km <= baseline
