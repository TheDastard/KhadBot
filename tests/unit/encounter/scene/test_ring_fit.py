"""
tests/unit/encounter/scene/test_ring_fit.py

``encounter.scene.ring_fit`` on made-up players around a known ring.
"""

from __future__ import annotations

import math
import random

import polars as pl
import pytest

from khadbot.encounter.scene.ring_fit import MIN_INSIDE, SAMPLE_SCHEMA, RingAsk, fit_rings

CENTRE = (412.0, -87.0)


def around(radius: float, distances: list[float], spot: int = 0, seed: int = 3) -> list[tuple]:
    """Samples at the given distances from ``CENTRE``, evenly turned, and whether a ring of ``radius`` holds each."""
    turn = random.Random(seed).random()
    out = []
    for i, d in enumerate(distances):
        angle = 2 * math.pi * (turn + i * 0.381966)
        out.append((spot, CENTRE[0] + d * math.cos(angle), CENTRE[1] + d * math.sin(angle), d <= radius))
    return out


def table(rows: list[tuple]) -> pl.DataFrame:
    return pl.DataFrame(rows, schema=SAMPLE_SCHEMA, orient="row")


BOTH_SIDES = [i * 0.4 for i in range(60)]  # 0 to 24 yd


@pytest.mark.parametrize("radius", [8.0, 13.2])
def test_a_ring_is_found_from_players_on_both_sides(radius):
    fit = fit_rings(table(around(radius, BOTH_SIDES)), [RingAsk(0, 0, (radius,))])[0]
    assert math.dist((fit.x, fit.y), CENTRE) < 1.5
    assert fit.misfit < 0.02
    assert fit.spread < 4
    assert fit.radii == (radius,)


def test_players_who_never_left_fit_perfectly_and_settle_little():
    fit = fit_rings(table(around(13.2, [i * 0.1 for i in range(40)])), [RingAsk(0, 0, (13.2,))])[0]
    assert fit.misfit == 0
    assert fit.spread > 8


def test_too_few_players_inside_place_nothing():
    rows = around(8, [1.0] * (MIN_INSIDE - 1) + [20.0] * 40)
    assert fit_rings(table(rows), [RingAsk(0, 0, (8.0,))]) == {}


def test_players_no_ring_holds_have_a_high_misfit():
    rows = [(0, x, 0.0, True) for x in range(0, 60, 2)] + [(0, x, 0.0, False) for x in range(1, 60, 2)]
    assert fit_rings(table(rows), [RingAsk(0, 0, (8.0,))])[0].misfit > 0.2


def test_the_size_that_fits_best_is_taken():
    asks = [RingAsk(0, 0, (13.2, 11.5, 10.0))]
    for radius in (13.2, 10.0):
        fit = fit_rings(table(around(radius, [i * 0.1 for i in range(240)])), asks)[0]
        assert (fit.radius, fit.radii) == (radius, (radius,))


def test_sizes_that_fit_as_well_give_the_largest_and_say_so():
    fit = fit_rings(table(around(8, [i * 0.1 for i in range(40)])), [RingAsk(0, 0, (10.0, 13.2, 11.5))])[0]
    assert (fit.radius, fit.radii) == (13.2, (13.2, 11.5, 10.0))


def test_the_spread_covers_every_size_that_fits():
    rows = table(around(8, [i * 0.1 for i in range(80)] + [14.0] * 40))
    sizes = (12.0, 9.0)
    both = fit_rings(rows, [RingAsk(0, 0, sizes)])[0]
    alone = [fit_rings(rows, [RingAsk(0, 0, (r,))])[0] for r in sizes]
    assert both.radii == sizes
    assert both.spread >= max(f.spread for f in alone[:1])
    apart = math.dist((alone[0].x, alone[0].y), (alone[1].x, alone[1].y))
    assert both.spread >= alone[1].spread - apart


def test_a_group_settles_its_size_together():
    clear = around(10, [i * 0.1 for i in range(240)])
    vague = around(10, [i * 0.1 for i in range(40)], spot=1)
    alone = fit_rings(table(clear + vague), [RingAsk(0, 0, (13.2, 10.0)), RingAsk(1, 1, (13.2, 10.0))])
    assert alone[1].radii == (13.2, 10.0)
    together = fit_rings(table(clear + vague), [RingAsk(0, 0, (13.2, 10.0)), RingAsk(1, 0, (13.2, 10.0))])
    assert together[1].radii == (10.0,)
