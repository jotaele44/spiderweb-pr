"""2016 lidar offsets by campaign, day and flight line: time, grouping and the tests' statistics. No network."""

from __future__ import annotations

import importlib.util
import time
from datetime import date, datetime, timezone
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "attribute_lidar_2016_offsets.py"
GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load(SCRIPT, "attribute_lidar_2016_offsets")


def _adjusted_gps(utc: datetime, leap: int) -> float:
    return (utc - GPS_EPOCH).total_seconds() + leap - 1e9


# -- time and grouping -------------------------------------------------------------------

@pytest.mark.parametrize("utc, leap", [
    (datetime(2016, 3, 19, 10, 56, tzinfo=timezone.utc), 17),
    (datetime(2016, 12, 31, 23, 59, 59, tzinfo=timezone.utc), 17),
    (datetime(2017, 1, 1, 0, 0, 0, tzinfo=timezone.utc), 18),
    (datetime(2017, 3, 16, 18, 0, tzinfo=timezone.utc), 18),
])
def test_gps_to_utc_takes_off_the_leap_seconds_of_its_date(utc, leap) -> None:
    assert mod.gps_to_utc(_adjusted_gps(utc, leap)) == utc


def test_days_are_local_so_an_evening_flight_keeps_its_date() -> None:
    late = _adjusted_gps(datetime(2016, 3, 20, 1, 30, tzinfo=timezone.utc), 17)   # 21:30 AST on the 19th
    assert mod.gps_to_utc(late).date() == date(2016, 3, 20)
    assert mod.ast_day(late) == date(2016, 3, 19)


@pytest.mark.parametrize("day, campaign", [
    (date(2016, 1, 25), None), (date(2016, 1, 26), 1), (date(2016, 5, 15), 1), (date(2016, 5, 16), None),
    (date(2016, 12, 7), None), (date(2016, 12, 8), 2), (date(2017, 3, 16), 2), (date(2017, 3, 17), None),
])
def test_campaigns_follow_the_project_report(day, campaign) -> None:
    assert mod.campaign_of(day) == campaign


def test_tile_ids_and_every_third_tile() -> None:
    url = "https://x/USGS_LPC_PR_PuertoRico_2015_19QHA39006750_LAS_2018.laz"
    assert mod.tile_id(url) == "19QHA39006750" and mod.tile_id("no tile here") is None
    assert mod.every_third("19QGA45004500") and mod.every_third("20QKF00000000")
    assert not mod.every_third("19QGA46504500") and not mod.every_third("19QGA45004650")
    assert not mod.every_third("19QHA39006750")       # 3900 // 150 = 26
    picked = [e for e in range(0, 9000, 150) if mod.every_third(f"19QGA{e:04d}0000")]
    assert picked == list(range(0, 9000, 450))


def test_lifts_split_on_long_gaps_only() -> None:
    h = 3600.0
    times = [10 * h, 0.0, 1 * h, 2.5 * h, 9 * h, 30 * h]
    assert mod.lifts(times) == [1, 0, 0, 0, 1, 2]


# -- statistics ------------------------------------------------------------------------------

def test_eta_squared_is_the_between_group_share() -> None:
    assert mod.eta_squared([1, 1, 3, 3], ["a", "a", "b", "b"]) == pytest.approx(1.0)
    assert mod.eta_squared([1, 3, 1, 3], ["a", "a", "b", "b"]) == pytest.approx(0.0)
    v, g = [0.0, 1.0, 4.0, 5.0, 2.0], ["a", "a", "b", "b", "c"]
    m = np.mean(v)
    between = 2 * (0.5 - m) ** 2 + 2 * (4.5 - m) ** 2 + (2 - m) ** 2
    assert mod.eta_squared(v, g) == pytest.approx(between / np.sum((np.array(v) - m) ** 2))
    assert mod.eta_squared([2, 2, 2], ["a", "b", "c"]) is None and mod.eta_squared([1], ["a"]) is None


def test_within_group_eta2_removes_place_first() -> None:
    # days differ only because they flew different places: nothing is left inside a place
    vals = [0.0, 0.0, 0.5, 0.5]
    assert mod.within_group_eta2(vals, ["d1", "d1", "d2", "d2"], ["A", "A", "B", "B"]) == {
        "blocks": 0, "segments": 0, "eta2": None}
    # inside each place the second day sits 0.2 m lower
    vals = [0.0, 0.01, -0.2, -0.19, 0.5, 0.51, 0.3, 0.31]
    days = ["d1", "d1", "d2", "d2"] * 2
    out = mod.within_group_eta2(vals, days, ["A"] * 4 + ["B"] * 4)
    assert out["blocks"] == 2 and out["segments"] == 8 and out["eta2"] > 0.99


def test_bootstrap_is_seeded_and_brackets_the_difference() -> None:
    rng = np.random.default_rng(1)
    a, b = rng.normal(-0.2, 0.05, 80), rng.normal(-0.1, 0.05, 60)
    one, two = mod.bootstrap_median_diff(a, b), mod.bootstrap_median_diff(a, b)
    assert one == two and one["n"] == [80, 60] and one["seed"] == mod.SEED
    assert one["difference_m"] == round(float(np.median(b) - np.median(a)), 3)
    assert one["ci95_m"][0] <= one["difference_m"] <= one["ci95_m"][1] and one["ci95_m"][0] > 0
    assert mod.bootstrap_median_diff([1.0], b) is None


def test_bilinear_is_exact_on_a_plane_and_nan_off_the_grid() -> None:
    z = np.add.outer(np.arange(5.0) * 2.0, np.arange(6.0) * 0.5)
    rows, cols = np.array([0.0, 1.25, 3.5, 3.99, -0.1, 2.0]), np.array([0.0, 2.5, 4.75, 4.99, 1.0, 5.0])
    out = mod.bilinear_many(z, rows, cols)
    assert np.allclose(out[:4], rows[:4] * 2.0 + cols[:4] * 0.5)
    assert np.isnan(out[4]) and np.isnan(out[5])
    z[1, 2] = np.nan
    assert np.isnan(mod.bilinear_many(z, np.array([1.5]), np.array([2.5]))[0])


def test_cell_medians_group_by_100_m_and_drop_thin_cells() -> None:
    x = np.r_[np.full(40, 1050.0), np.full(10, 1150.0), np.full(30, -20.0)]
    y = np.r_[np.full(40, 2010.0), np.full(10, 2010.0), np.full(30, 5.0)]
    d = np.r_[np.linspace(-0.3, -0.1, 40), np.zeros(10), np.full(30, 0.25)]
    out = mod.cell_medians(x, y, d)
    assert out == {"10_20": [40, round(float(np.median(d[:40])), 3)], "-1_0": [30, 0.25]}
    assert mod.cell_medians(np.array([]), np.array([]), np.array([])) == {}


def _seg(tile, chunk, sid, day, cells, median=0.0):
    campaign = mod.campaign_of(date.fromisoformat(day))
    return {"tile": tile, "chunk": chunk, "source_id": sid, "day": day, "campaign": campaign, "median_m": median,
            "cells": {c: [50, v] for c, v in cells.items()},
            "along_p10_p90_m": (round(float(np.percentile(list(cells.values()), 90) - np.percentile(list(cells.values()), 10)), 3)
                                if len(cells) >= 3 else None)}


def test_same_place_pairs_compare_only_shared_cells() -> None:
    segs = [
        _seg("T", 0, 1, "2016-03-19", {"0_0": -0.30, "1_0": -0.20, "2_0": -0.10}),   # place carries -0.3..-0.1
        _seg("T", 0, 2, "2016-03-19", {"0_0": -0.31, "1_0": -0.21}),                 # same day, other line: 0.01
        _seg("T", 5, 7, "2016-04-02", {"1_0": -0.17, "2_0": -0.07, "9_9": 0.4}),     # other day: 0.03
        _seg("T", 9, 3, "2017-01-20", {"2_0": -0.30}),                               # other campaign: 0.20 lower
    ]
    out = mod.same_place_pairs(segs)
    p = out["pairs"]
    assert p["same_day_other_line"] == {"pairs": 1, "median_abs_gap_m": 0.01, "p90_abs_gap_m": 0.01}
    assert p["other_day_same_campaign"]["pairs"] == 2 and p["other_day_same_campaign"]["median_abs_gap_m"] == 0.035
    assert p["other_campaign"]["pairs"] == 2 and p["same_line"]["pairs"] == 0
    assert out["other_campaign_signed_c2_minus_c1_m"] == pytest.approx(-0.215, abs=1e-9)
    cells = {"0_0": [-0.30, -0.31], "1_0": [-0.20, -0.21, -0.17], "2_0": [-0.10, -0.07, -0.30]}
    every = np.concatenate([np.array(v) for v in cells.values()])
    between = sum(len(v) * (np.mean(v) - every.mean()) ** 2 for v in cells.values())
    assert out["shared_cells"] == 3
    assert out["place_share_of_variance_on_shared_cells"] == pytest.approx(between / ((every - every.mean()) ** 2).sum())
    spreads = [segs[0]["along_p10_p90_m"], segs[2]["along_p10_p90_m"]]
    assert spreads[0] == 0.16 and segs[1]["along_p10_p90_m"] is None
    assert out["along_line_p10_p90_spread_m"] == {"segments_with_3_cells": 2, "median_m": round(float(np.median(spreads)), 3)}
    stripped = mod.shared_cells_only(segs)
    assert "9_9" not in stripped[2]["cells"] and mod.same_place_pairs(stripped) == out


def test_relation_orders_campaign_then_day_then_line() -> None:
    a = {"campaign": 1, "day": "2016-03-19", "source_id": 1}
    assert mod.relation(a, {**a, "campaign": 2, "day": "2017-01-20"}) == "other_campaign"
    assert mod.relation(a, {**a, "day": "2016-03-20"}) == "other_day_same_campaign"
    assert mod.relation(a, {**a, "source_id": 2}) == "same_day_other_line"
    assert mod.relation(a, dict(a)) == "same_line"


def test_chunk_size_comes_from_the_laszip_vlr() -> None:
    class V:
        def __init__(self, user_id, data):
            self.user_id, self.record_data = user_id, data

    class H:
        def __init__(self, vlrs):
            self.vlrs = vlrs

    data = bytes(12) + (12345).to_bytes(4, "little") + bytes(18)
    assert mod._chunk_size(H([V("LASF_Projection", b"x"), V("laszip encoded", data)])) == 12345
    assert mod._chunk_size(H([])) == 50_000


def test_throttle_spaces_requests_across_threads() -> None:
    t = mod._Throttle(0.02)
    start = time.monotonic()
    for _ in range(4):
        t.wait()
    assert time.monotonic() - start >= 0.06
    t.pause(0.05)
    start = time.monotonic()
    t.wait()
    assert time.monotonic() - start >= 0.04
