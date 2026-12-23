"""2016 lidar offsets by campaign, day and flight line: time, grouping and the tests' statistics. No network."""

from __future__ import annotations

import importlib.util
import time
from datetime import date, datetime, timedelta, timezone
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
    (date(2015, 9, 18), None), (date(2015, 9, 19), 0), (date(2015, 10, 4), 0), (date(2016, 1, 25), 0),
    (date(2016, 1, 26), 1), (date(2016, 5, 15), 1), (date(2016, 5, 16), None),
    (date(2016, 12, 7), None), (date(2016, 12, 8), 2), (date(2017, 3, 16), 2), (date(2017, 3, 17), None),
])
def test_campaigns_follow_the_project_report_after_a_pre_window_period(day, campaign) -> None:
    # 1 and 2 are the report's campaigns; 0 runs from the NOAA metadata's begin date to the day before campaign 1
    assert mod.campaign_of(day) == campaign


def test_vectorized_days_match_ast_day() -> None:
    times = [_adjusted_gps(datetime(2016, 3, 20, 1, 30, tzinfo=timezone.utc), 17),     # 21:30 AST on the 19th
             _adjusted_gps(datetime(2016, 12, 31, 23, 59, 59, tzinfo=timezone.utc), 17),
             _adjusted_gps(datetime(2017, 1, 1, 4, 0, 0, tzinfo=timezone.utc), 18),       # midnight AST
             _adjusted_gps(datetime(2015, 9, 19, 11, 5, tzinfo=timezone.utc), 17)]
    got = [date(1970, 1, 1) + timedelta(days=int(n)) for n in mod.ast_day_numbers(times)]
    assert got == [mod.ast_day(t) for t in times]
    assert got == [date(2016, 3, 19), date(2016, 12, 31), date(2017, 1, 1), date(2015, 9, 19)]
    assert mod.day_counts(times + times[:1], [True, False, True, True, False]) == {
        "2015-09-19": [1, 1], "2016-03-19": [2, 1], "2016-12-31": [1, 0], "2017-01-01": [1, 1]}


def test_tile_ids_and_every_third_tile() -> None:
    url = "https://x/USGS_LPC_PR_PuertoRico_2015_19QHA39006750_LAS_2018.laz"
    assert mod.tile_id(url) == "19QHA39006750" and mod.tile_id("no tile here") is None
    assert mod.every_third("19QGA45004500") and mod.every_third("20QKF00000000")
    assert not mod.every_third("19QGA46504500") and not mod.every_third("19QGA45004650")
    assert not mod.every_third("19QHA39006750")       # 3900 // 150 = 26
    picked = [e for e in range(0, 9000, 150) if mod.every_third(f"19QGA{e:04d}0000")]
    assert picked == list(range(0, 9000, 450))


def test_read_order_is_core_tiles_then_one_lattice_after_another() -> None:
    assert mod.lattice_class("19QGA45004500") == (0, 0) and mod.lattice_class("19QGA46504650") == (1, 1)
    assert mod.lattice_class("19QGA46504500") == (1, 0) and mod.lattice_class("bad") is None
    tiles = [f"19QGA{e:04d}{n:04d}" for e in range(4500, 5400, 150) for n in range(4500, 5400, 150)]   # 6 x 6
    order = mod.read_order(tiles, first=["19QGA49504950"])
    assert order[0] == "19QGA49504950" and sorted(order) == sorted(tiles) and len(order) == len(set(order))
    ranks = [mod.LATTICE_ORDER.index(mod.lattice_class(t)) for t in order[1:]]
    assert ranks == sorted(ranks)                                    # every lattice is finished before the next
    assert order[1:4] == [t for t in sorted(tiles) if mod.every_third(t) and t != order[0]]   # the first is every_third
    assert set(mod.LATTICE_ORDER) == {(a, b) for a in range(3) for b in range(3)}


def test_noaa_keys_give_the_file_day_and_tile() -> None:
    assert mod.noaa_key("laz/geoid18/8630/20160203_19QGV49001500.copc.laz") == (date(2016, 2, 3), "19QGV49001500")
    assert mod.noaa_key("20150919_19QGV29501800.copc.laz") == (date(2015, 9, 19), "19QGV29501800")
    assert mod.noaa_key("laz/geoid18/8630/20160416_20QKF69005100.copc.laz")[1] == "20QKF69005100"
    for other in ("laz/geoid18/8630/metadata_2015_usgs_puerto_rico.xml", "laz/geoid18/8630/20160203_19QGV49001500.copc.laz.json",
                  "laz/geoid18/8630/tileindex_8630.gpkg"):
        assert mod.noaa_key(other) is None


def test_geoid18_heights_move_to_geoid12b_at_the_same_ellipsoidal_height() -> None:
    z18, n18, n12b = np.array([10.0, -2.5]), np.array([-42.10, -41.95]), np.array([-42.07, -42.00])
    z12b = mod.to_geoid12b(z18, n18, n12b)
    assert np.allclose(z12b + n12b, z18 + n18)                       # ellipsoidal height kept
    assert np.allclose(z12b, [9.97, -2.45])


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
        "blocks": 0, "segments": 0, "eta2": None, "omega2": None}
    # inside each place the second day sits 0.2 m lower
    vals = [0.0, 0.01, -0.2, -0.19, 0.5, 0.51, 0.3, 0.31]
    days = ["d1", "d1", "d2", "d2"] * 2
    out = mod.within_group_eta2(vals, days, ["A"] * 4 + ["B"] * 4)
    assert out["blocks"] == 2 and out["segments"] == 8 and out["eta2"] > 0.99 and out["omega2"] > 0.99
    # by hand: residuals -1.5 -0.5 0.5 1.5 in both blocks, group means -1 and 1; SS 10 = 8 between + 2 within;
    # 4 block-groups less 2 block means leave 2 df between, 8 - 4 = 4 within: (8 - 2 * 0.5) / (10 + 0.5)
    out = mod.within_group_eta2([1, 2, 3, 4, 11, 12, 13, 14], ["a", "a", "b", "b"] * 2, ["x"] * 4 + ["y"] * 4)
    assert (out["eta2"], out["omega2"]) == (0.8, round(7 / 10.5, 3))


def test_robust_keep_leaves_out_land_change_only() -> None:
    v = [-0.08, -0.07, -0.10, -0.05, -0.09, -0.06, -13.0, 1.7]
    assert mod.robust_keep(v).tolist() == [True] * 6 + [False, False]
    assert mod.robust_keep([0.1, 0.1, 0.1, 5.0]).tolist() == [True] * 4      # NMAD 0: nothing to scale by
    assert mod.robust_keep([0.0, 9.0]).tolist() == [True, True]
    # median 0, MAD 1, so NMAD 1.4826 and the edge at 5 NMAD is 7.413
    assert mod.robust_keep([-7.42, -1, 0, 1, 7.40], k=5).tolist() == [False, True, True, True, True]


def test_segment_factor_shares_leave_out_land_change() -> None:
    t0 = _adjusted_gps(datetime(2016, 2, 6, 13, 0, tzinfo=timezone.utc), 17)
    t1 = _adjusted_gps(datetime(2016, 3, 9, 13, 0, tzinfo=timezone.utc), 17)
    base = [(-0.10, t0), (-0.11, t0), (-0.09, t0), (-0.12, t1), (-0.08, t1), (-0.10, t1)]
    rows = [{"tile": f"T{i}", "source_id": i, "kept": 500, "median_m": v, "nmad_m": 0.02, "gps_median": g,
             "gps_min": g, "gps_max": g, "x_median": 120_000.0 + i, "y_median": 230_000.0, "z_median": 10.0}
            for i, (v, g) in enumerate(base)]
    rows.append({**rows[0], "tile": "Q", "source_id": 99, "median_m": -13.0, "nmad_m": 13.3})
    segs = mod.annotate(rows)
    out = mod.segment_summary(segs, [])
    vb = out["variance_basis"]
    assert (vb["segments"], vb["left_out"]) == (6, 1)
    assert vb["left_out_segments"]["rows"] == [["Q", 99, "2016-02-06", 500, -13.0, 13.3]]
    clean = mod.segment_summary(segs[:-1], [])
    assert out["factors"] == clean["factors"] and out["within_10km_cell"] == clean["within_10km_cell"]
    assert out["factors"]["day"]["groups"] == 2 and out["segments"] == 7     # medians and counts keep every segment


def test_scan_bins_split_a_line_by_signed_angle() -> None:
    n = mod.SCAN_MIN
    ang = np.r_[np.full(n, -20.0), np.full(n, -10.0), np.full(n, 0.0), np.full(n, 10.0), np.full(3, 20.0)]
    diff = np.r_[np.full(n, -0.12), np.full(n, -0.11), np.full(n, -0.10), np.full(n, -0.09), np.full(3, -0.08)]
    assert mod.scan_bins(ang, diff) == [[n, -0.12], [n, -0.11], [n, -0.1], [n, -0.09], [3, None]]
    # a bin holds its lower edge: -15 is left 5-15, -5 nadir, 5 right 5-15, 15 right over 15; NaN offsets drop
    out = mod.scan_bins(np.array([-15.0, -5.0, 5.0, 15.0, 0.0]), np.array([0.0, 0.0, 0.0, 0.0, np.nan]))
    assert [b[0] for b in out] == [0, 1, 1, 1, 1]


class _Fmt:
    def __init__(self, names):
        self.dimension_names = names


class _Pts:
    def __init__(self, **dims):
        self.point_format = _Fmt(list(dims))
        for k, v in dims.items():
            setattr(self, k, np.asarray(v))


def test_scan_angle_is_read_in_degrees() -> None:
    ok = np.array([True, False, True])
    assert mod._scan_deg(_Pts(scan_angle=[5000, 1, -2500]), ok).tolist() == pytest.approx([30.0, -15.0])
    assert mod._scan_deg(_Pts(scan_angle_rank=[12, 3, -7]), ok).tolist() == [12.0, -7.0]
    assert mod._scan_deg(_Pts(x=[0, 0, 0]), ok) is None


def test_scan_angle_test_separates_roll_from_smile() -> None:
    def seg(left2, left1, nadir, right1, right2):
        return {"scan": [[100, left2], [100, left1], [100, nadir], [100, right1], [100, right2]]}
    # a roll: right reads 0.02 m higher per side, left 0.02 m lower, with place scatter of no sign
    roll = [seg(-0.04 + e, -0.02 + e, 0.0 + e, 0.02 + e, 0.04 + e) for e in (-0.1, 0.0, 0.05, 0.2)]
    out = mod.scan_angle_test(roll + [{"median_m": 0.0}])
    assert out["segments_with_scan"] == 4 and out["points_by_bin"] == [400] * 5
    assert out["right_minus_left_m"]["5_15"]["median_m"] == 0.04 and out["right_minus_left_m"]["over_15"]["median_m"] == 0.08
    assert out["minus_nadir_m"]["left_5_15"]["median_m"] == -0.02 and out["minus_nadir_m"]["right_over_15"]["median_m"] == 0.04
    # a smile: both edges 0.03 m high, nothing between right and left
    smile = [seg(0.03, 0.01, 0.0, 0.01, 0.03) for _ in range(3)]
    out = mod.scan_angle_test(smile)
    assert out["right_minus_left_m"]["over_15"]["median_m"] == 0.0 and out["minus_nadir_m"]["left_over_15"]["median_m"] == 0.03
    # a bin under SCAN_MIN points (None) drops that line from that comparison only
    out = mod.scan_angle_test([seg(None, -0.02, 0.0, 0.02, 0.04), seg(-0.04, -0.02, 0.0, 0.02, 0.04)])
    assert out["right_minus_left_m"]["over_15"]["n"] == 1 and out["right_minus_left_m"]["5_15"]["n"] == 2


def test_cached_tiles_without_a_new_measurement_are_read_again(tmp_path: Path) -> None:
    import json

    old, new = tmp_path / "a.json", tmp_path / "b.json"
    old.write_text(json.dumps({"tile": "a"}))
    new.write_text(json.dumps({"tile": "b", "scan_bins_deg": list(mod.SCAN_BINS_DEG)}))
    assert not mod.cached(tmp_path / "missing.json")
    assert mod.cached(old) and mod.cached(new)
    assert not mod.cached(old, needs="scan_bins_deg") and mod.cached(new, needs="scan_bins_deg")


def test_omega_squared_does_not_reward_many_groups() -> None:
    # by hand: SS 5 = 4 between + 1 within, 1 df between, 2 within: (4 - 0.5) / (5 + 0.5)
    assert mod.omega_squared([1, 2, 3, 4], ["a", "a", "b", "b"]) == pytest.approx(3.5 / 5.5)
    assert mod.eta_squared([1, 2, 3, 4], ["a", "a", "b", "b"]) == pytest.approx(0.8)
    # noise in 50 arbitrary groups of 4: eta squared near its chance level 49/199, omega squared near 0
    rng = np.random.default_rng(7)
    v, g = rng.normal(size=200), np.repeat(np.arange(50), 4)
    assert mod.eta_squared(v, g) > 0.15 and abs(mod.omega_squared(v, g)) < 0.1
    # a real 3-level effect keeps most of its share
    v3 = np.repeat([0.0, 1.0, 2.0], 40) + rng.normal(scale=0.1, size=120)
    assert mod.omega_squared(v3, np.repeat(["a", "b", "c"], 40)) > 0.95
    # undefined: constant values, one group, or no residual degrees of freedom
    assert mod.omega_squared([2, 2, 2, 2], ["a", "a", "b", "b"]) is None
    assert mod.omega_squared([1, 2, 3], ["a", "a", "a"]) is None
    assert mod.omega_squared([1, 2, 3], ["a", "b", "c"]) is None


def test_spearman_ranks_ties_at_their_mean() -> None:
    assert mod._ranks([3.0, 1.0, 3.0, 2.0]).tolist() == [2.5, 0.0, 2.5, 1.0]
    assert mod.spearman([1, 2, 3, 4], [10, 20, 30, 1000]) == pytest.approx(1.0)
    assert mod.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    # by hand: ranks a 0 1 2 3, b 0.5 0.5 3 2 -> Pearson of the ranks
    assert mod.spearman([1, 2, 3, 4], [5, 5, 9, 7]) == pytest.approx(np.corrcoef([0, 1, 2, 3], [0.5, 0.5, 3, 2])[0, 1])
    assert mod.spearman([1, 2, 3], [5, 5, 5]) is None and mod.spearman([1, 2], [3, 4]) is None


def _surface_rows(values, xy, geoid=None):
    return [{"tile": f"t{i}", "kept_n": mod.TILE_MIN, "kept_median_m": v, "x_m": x, "y_m": y,
             "geoid18_minus_geoid12b_m": (geoid[i] if geoid else None)} for i, (v, (x, y)) in enumerate(zip(values, xy))]


def test_tile_offset_surfaces_finds_a_tilt_and_a_geoid_pattern() -> None:
    xy = [(0, 0), (100_000, 0), (0, 50_000), (100_000, 50_000), (50_000, 25_000)]
    # a pure tilt of 0.2 m per 100 km east and -0.1 m per 100 km north is all plane
    tilt = [0.2 * x / 1e5 - 0.1 * y / 1e5 for x, y in xy]
    out = mod.tile_offset_surfaces(_surface_rows(tilt, xy, geoid=[0.01, 0.02, 0.03, 0.04, 0.05]))
    assert out["plane"]["east_m_per_100km"] == 0.2 and out["plane"]["north_m_per_100km"] == -0.1
    assert out["plane"]["std_after_plane_m"] == 0.0 and out["plane"]["share_of_variance"] == 1.0
    assert out["geoid18_minus_geoid12b"]["range_m"] == [0.01, 0.05] and out["tiles"] == 5
    # offsets that follow the geoid change rank for rank, with no tilt to speak of
    g = [0.03, -0.02, 0.05, 0.0, 0.01]
    out = mod.tile_offset_surfaces(_surface_rows([-v for v in g], xy, geoid=g))
    assert out["geoid18_minus_geoid12b"]["spearman"] == -1.0
    # too few tiles, or tiles with too few points, give no fit
    few = mod.tile_offset_surfaces(_surface_rows([0.1, 0.2], xy[:2]))
    assert (few["tiles"], few["left_out"], few["plane"], few["geoid18_minus_geoid12b"]) == (2, [], None, None)
    # a quarry tile metres off is left out of the fit and named
    xy6 = xy + [(20_000, 40_000)]
    out = mod.tile_offset_surfaces(_surface_rows(tilt + [-4.0], xy6))
    assert out["left_out"] == [["t5", -4.0]] and out["tiles"] == 5 and out["plane"]["share_of_variance"] == 1.0
    thin = [{**r, "kept_n": mod.TILE_MIN - 1} for r in _surface_rows(tilt, xy)]
    assert mod.tile_offset_surfaces(thin)["tiles"] == 0


def test_nearest_cors_test_measures_from_the_closest_station() -> None:
    x0, y0 = mod.CORS_2016["PRAR"]
    # due south of PRAR, 2, 12, 22 and 25 km: no other station is nearer (PRGY lies 47 km south-west)
    rows = [{"x_m": x0, "y_m": y0 - km * 1000, "kept_median_m": v}
            for km, v in ((2, -0.07), (12, -0.10), (22, -0.13), (25, -0.01))]
    out = mod.nearest_cors_test(rows)
    assert out["stations"] == list(mod.CORS_2016) and out["km_range"] == [2.0, 25.0]
    assert [r["tiles"] for r in out["by_km"]] == [1, 1, 2, 0]
    assert out["by_km"][2]["median_m"] == -0.07 and out["by_km"][3]["median_m"] is None
    # the median is -0.085: departures 0.015, 0.015, 0.045, 0.075 rise with distance
    assert out["spearman_abs_departure"] == pytest.approx(mod.spearman([2, 12, 22, 25], [0.015, 0.015, 0.045, 0.075]), abs=1e-3)
    assert mod.nearest_cors_test(rows[:2]) is None


def test_bootstrap_is_seeded_and_brackets_the_difference() -> None:
    rng = np.random.default_rng(1)
    a, b = rng.normal(-0.2, 0.05, 80), rng.normal(-0.1, 0.05, 60)
    one, two = mod.bootstrap_median_diff(a, b), mod.bootstrap_median_diff(a, b)
    assert one == two and one["n"] == [80, 60] and one["seed"] == mod.SEED
    assert one["difference_m"] == round(float(np.median(b) - np.median(a)), 3)
    assert one["ci95_m"][0] <= one["difference_m"] <= one["ci95_m"][1] and one["ci95_m"][0] > 0
    assert mod.bootstrap_median_diff([1.0], b) is None


def test_bootstrap_median_is_seeded_and_brackets_the_median() -> None:
    v = np.random.default_rng(2).normal(-0.1, 0.03, 50)
    one = mod.bootstrap_median(v)
    assert one == mod.bootstrap_median(v) and one["n"] == 50 and one["seed"] == mod.SEED
    assert one["median_m"] == round(float(np.median(v)), 3) and one["ci95_m"][0] <= one["median_m"] <= one["ci95_m"][1]
    assert mod.bootstrap_median([0.1]) is None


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
    signed = out["other_campaign_signed_m"]
    assert list(signed) == ["c2_minus_c1"] and signed["c2_minus_c1"]["pairs"] == 2
    assert signed["c2_minus_c1"]["median_m"] == pytest.approx(-0.215, abs=1e-9)      # 2017 sits lower at the same place
    cells = {"0_0": [-0.30, -0.31], "1_0": [-0.20, -0.21, -0.17], "2_0": [-0.10, -0.07, -0.30]}
    every = np.concatenate([np.array(v) for v in cells.values()])
    between = sum(len(v) * (np.mean(v) - every.mean()) ** 2 for v in cells.values())
    assert out["shared_cells"] == 3
    share = out["place_share_on_shared_cells"]
    assert share["eta2"] == round(between / ((every - every.mean()) ** 2).sum(), 3)
    assert (share["cell_medians"], share["left_out"]) == (8, 0)
    assert share["omega2"] == round(mod.omega_squared(every, [c for c, v in cells.items() for _ in v]), 3)
    spreads = [segs[0]["along_p10_p90_m"], segs[2]["along_p10_p90_m"]]
    assert spreads[0] == 0.16 and segs[1]["along_p10_p90_m"] is None
    assert out["along_line_p10_p90_spread_m"] == {"segments_with_3_cells": 2, "median_m": round(float(np.median(spreads)), 3)}
    stripped = mod.shared_cells_only(segs)
    assert "9_9" not in stripped[2]["cells"] and mod.same_place_pairs(stripped) == out
    pairs, split = mod.cell_pairs(segs)              # the receipt keeps the pairs, not the cells
    assert pairs == [[0, 1, 2, 0.01], [0, 2, 2, -0.03], [0, 3, 1, 0.2], [1, 2, 1, -0.04], [2, 3, 1, 0.23]]
    assert {**mod.pair_summary(segs, pairs), **split} == out


def test_signed_gaps_are_the_later_campaign_minus_the_earlier() -> None:
    segs = [_seg("T", 0, 1, "2015-10-04", {"0_0": -0.10}), _seg("T", 0, 2, "2016-02-06", {"0_0": -0.12}),
            _seg("U", 0, 3, "2017-01-20", {"0_0": 0.05})]
    out = mod.pair_summary(segs, mod.cell_pairs(segs)[0])["other_campaign_signed_m"]
    assert {k: v["median_m"] for k, v in out.items()} == {"c1_minus_c0": -0.02, "c2_minus_c0": 0.15, "c2_minus_c1": 0.17}


def test_annotate_gives_day_campaign_lift_and_cell() -> None:
    t0 = _adjusted_gps(datetime(2015, 10, 4, 12, 0, tzinfo=timezone.utc), 17)
    t1 = _adjusted_gps(datetime(2016, 2, 6, 13, 0, tzinfo=timezone.utc), 17)
    segs = mod.annotate([{"gps_median": t0, "x_median": 125_000.0, "y_median": 235_000.0},
                         {"gps_median": t1, "x_median": 135_000.0, "y_median": 235_000.0, "cells": {"a": [40, 0.1]}}])
    assert [s["day"] for s in segs] == ["2015-10-04", "2016-02-06"] and [s["campaign"] for s in segs] == [0, 1]
    assert [s["lift"] for s in segs] == [0, 1] and [s["cell"] for s in segs] == ["12_23", "13_23"]
    assert "along_p10_p90_m" not in segs[0] and segs[1]["along_p10_p90_m"] is None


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


def test_each_host_has_its_own_throttle() -> None:
    assert mod.THROTTLE.gap_s == mod.REQUEST_GAP_S > 0 and mod.S3_THROTTLE.gap_s == 0.0
    assert mod.THROTTLE is not mod.S3_THROTTLE
    usgs, s3 = mod._Throttle(0.0), mod._Throttle(0.0)
    usgs.pause(0.3)                                   # a 429 from rockyweb does not hold up S3
    start = time.monotonic()
    s3.wait()
    assert time.monotonic() - start < 0.1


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


# -- receipt helpers -------------------------------------------------------------------------

def _tile(tile, file_day, days, segs=(), **kw):
    return {"tile": tile, "file_day": file_day, "point_days": days, "segments": list(segs),
            "kept": {"n": 0, "median_m": None, "nmad_m": None, "mean_m": None}, **kw}


def test_collection_days_check_the_file_day_and_count_pre_window_points() -> None:
    rows = [mod.tile_row(t) for t in (
        _tile("19QFA28003150", "2015-09-27", {"2015-09-27": [10, 4], "2015-10-04": [30, 9], "2016-02-24": [2, 1]}),
        _tile("19QGV49001500", "2016-02-03", {"2016-02-03": [5, 2], "2016-02-06": [100, 40]}),
        _tile("19QHA39006750", "2016-03-18", {"2016-03-19": [7, 3]}),                     # first day after the file day
        _tile("19QGA09003000", "2017-01-20", {"2017-01-20": [8, 1], "2017-04-01": [1, 0]}))]   # a day outside all
    out = mod.collection_days(rows)
    assert out["point_days"] == {"first": "2015-09-27", "last": "2017-04-01", "days": 8,
                                 "outside_project_window": ["2015-09-27", "2015-10-04", "2017-04-01"],
                                 "outside_campaigns": ["2017-04-01"]}
    assert out["collection_days"][0] == {"day": "2015-09-27", "campaign": 0, "tiles": 1, "points": 10, "ground_points": 4}
    assert out["before_report_window"] == {"report_first_day": "2016-01-26", "tiles": 1, "points": 40, "ground_points": 13,
                                           "tiles_by_file_day": {"2015-09-27": 1}, "tile_ids": ["19QFA28003150"]}
    assert out["file_day_check"] == {"tiles": 4, "first_point_day_equals_file_day": 3, "first_point_day_before_file_day": [],
                                     "first_point_day_after_file_day": ["19QHA39006750"]}


def test_tile_rows_are_flat_and_feed_the_tile_summary() -> None:
    t = _tile("19QGV49001500", "2016-02-03", {"2016-02-03": [5, 2]},
              segs=[{"gps_min": 5.0, "gps_max": 9.0, "x_median": 100.0, "y_median": 50.0},
                    {"gps_min": 3.0, "gps_max": 4.0, "x_median": 300.0, "y_median": 70.0}],
              kept={"n": 900, "median_m": -0.264, "nmad_m": 0.058, "mean_m": -0.265},
              same_points={"dem2016_minus_2018": {"n": 800, "median_m": -0.267}, "point_minus_dem2016": {"n": 800, "median_m": 0.003}},
              in_core_box={"n": 700, "median_m": -0.26}, geoid18_minus_geoid12b_m={"median": -0.003}, core_site="guanica")
    row = mod.tile_row(t)
    assert list(row) == list(mod.TILE_COLUMNS)
    assert (row["gps_first"], row["gps_last"], row["same_n"], row["core_n"]) == (3.0, 9.0, 800, 700)
    assert (row["x_m"], row["y_m"]) == (200, 60)
    out = mod.tile_summary([row], {"19QGV49001500": -0.25})
    assert out["tile_offsets"]["median_m"] == -0.264
    assert out["agreement"]["point_cloud_vs_2016_dem_same_points"]["point_minus_dem2016_tile_median_m"]["within"] == 1
    assert out["agreement"]["core_tiles_vs_dem_comparison"]["rows"][0]["gap_m"] == -0.01


def test_copies_crosscheck_compares_the_same_line_and_cell(tmp_path: Path) -> None:
    import json

    (tmp_path / "tiles").mkdir()
    usgs = {"tile": "T1", "url": "https://rockyweb.example/T1.laz", "head": {"etag": "u1", "last_modified": "d"},
            "same_points": {"point_minus_dem2016": {"median_m": 0.002}},
            "segments": [{"source_id": 7, "cells": {"1_1": [40, -0.30], "1_2": [40, -0.20]}},
                         {"source_id": 8, "cells": {"1_1": [40, -0.25]}}]}
    (tmp_path / "tiles" / "T1.json").write_text(json.dumps(usgs))
    noaa = {"T1": {"tile": "T1", "key": "k/20160206_T1.copc.laz", "head": {"etag": "n1"},
                   "same_points": {"point_minus_dem2016": {"median_m": 0.003}},
                   "segments": [{"source_id": 7, "cells": {"1_1": [60, -0.29], "1_2": [60, -0.21], "9_9": [60, 0.0]}},
                                {"source_id": 9, "cells": {"1_1": [60, -0.25]}}]}}
    out = mod.copies_crosscheck(noaa, tmp_path)
    assert out["cells"] == 2 and out["tiles_in_both"] == 1 and out["signed_noaa_minus_usgs_m"]["median_m"] == 0.0
    assert out["rows"][0]["usgs_etag"] == "u1" and out["rows"][0]["noaa_etag"] == "n1" and out["agree"]
    assert mod.copies_crosscheck(noaa, tmp_path / "missing")["run"] is False


def test_compact_dump_is_the_same_json() -> None:
    import json

    obj = {"a": 1, "rows": [[1, "x", None], [2, "y", 0.5]], "empty": [], "nested": {"k": [1, 2]}}
    text = mod._dump(obj, ["rows", "empty"])
    assert json.loads(text) == obj and '\n  [1,"x",null],\n  [2,"y",0.5]\n ]' in text


def test_range_reads_retry_a_body_cut_off_part_way(monkeypatch) -> None:
    import http.client

    class Resp:
        def __init__(self, data, cut):
            self.data, self.cut = data, cut

        def read(self):
            if self.cut:
                raise http.client.IncompleteRead(self.data[:3], len(self.data) - 3)
            return self.data

    calls = []

    def fake_open(rng, attempts=12):
        calls.append(rng)
        return Resp(bytes(range(10))[rng[0]:rng[1] + 1], cut=len(calls) == 1)

    f = mod.RangeFile.__new__(mod.RangeFile)     # no __init__, so no request; object.__new__ is refused for io types on 3.11
    f.url = "https://example.invalid/x.copc.laz"
    monkeypatch.setattr(f, "_open", fake_open, raising=False)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    assert f._read_range(2, 6) == bytes([2, 3, 4, 5, 6]) and calls == [(2, 6), (2, 6)]
    calls.clear()
    monkeypatch.setattr(f, "_open", lambda rng, attempts=12: Resp(b"ab", cut=False), raising=False)
    with pytest.raises(IOError, match="short range read"):
        f._read_range(0, 9, attempts=2)


def test_offset_by_distance_bins_every_tile_pair() -> None:
    def row(name, x, y, med, n=900):
        return {"tile": name, "x_m": x, "y_m": y, "kept_n": n, "kept_median_m": med}

    rows = [row("A", 0, 0, -0.10), row("B", 1500, 0, -0.12), row("C", 0, 30_000, -0.30), row("D", 0, 0, 0.0, n=10)]
    out = mod.offset_by_distance(rows, bins_km=(0, 2, 40))
    assert out[0] == {"km": [0, 2], "pairs": 1, "median_abs_diff_m": 0.02, "p90_abs_diff_m": 0.02}
    assert out[1]["pairs"] == 2 and out[1]["median_abs_diff_m"] == 0.19          # D has too few points to count
    assert mod.offset_by_distance(rows[:1]) == []


def test_rasters_close_the_least_recently_used() -> None:
    class Src:
        def __init__(self, url):
            self.url, self.closed = url, False

        def close(self):
            self.closed = True

    r = mod._Rasters(keep=2, opener=Src)
    a, b = r.get("a"), r.get("b")
    assert r.get("a") is a                      # a is now the most recent
    c = r.get("c")
    assert b.closed and not a.closed and not c.closed
    assert r.get("b") is not b and a.closed     # b reopened, a evicted


def test_source_id_blocks_and_height_bands() -> None:
    assert [mod.source_id_block(i) for i in (272, 999, 1275, 9004)] == ["0-999", "0-999", "1000-1999", "9000-9999"]
    assert [mod.height_band(z) for z in (-3.0, 49.9, 50.0, 700.0, 1500.0, None)] == [
        "-50-50", "-50-50", "50-150", "600-1400", None, None]
    segs = [{"median_m": -0.3, "day": "d1", "tile": "A"}, {"median_m": -0.1, "day": "d2", "tile": "A"},
            {"median_m": 0.2, "day": "d2", "tile": "B"}]
    out = mod._groups(segs, ["1000-1999", "1000-1999", "0-999"])
    assert [g["group"] for g in out] == ["0-999", "1000-1999"]
    assert out[1] == {"group": "1000-1999", "segments": 2, "days": 2, "tiles": 1, "median_m": -0.2, "p10_p90_m": [-0.28, -0.12]}


def test_file_day_level_is_the_first_level_holding_the_day() -> None:
    levels = [(3, {"2016-02-25": [100, 40]}), (4, {"2016-02-24": [7, 0], "2016-02-25": [90, 30]}),
              (5, {"2016-02-24": [20, 3]})]
    assert mod.file_day_level(levels, "2016-02-24") == [4, 7, 0]
    assert mod.file_day_level(levels, "2015-09-19") is None
    assert mod.file_day_level([(3, {"2016-02-24": [0, 0]})], "2016-02-24") is None


def test_depth_summary_keeps_only_tiles_still_after_their_file_day(tmp_path: Path) -> None:
    import json

    tiles = [{"tile": "A", "file_day": "2016-02-24", "point_days": {"2016-02-25": [1, 1]}},
             {"tile": "B", "file_day": "2015-09-19", "point_days": {"2015-09-19": [1, 0], "2016-02-18": [5, 2]}},
             {"tile": "C", "file_day": "2015-09-19", "point_days": {"2015-10-04": [3, 1]}},
             {"tile": "D", "file_day": None, "point_days": {"2016-03-01": [3, 1]}}]
    after = mod.first_day_after_file_day(tiles)
    assert after == ["A", "C"]
    assert mod.file_day_depth_summary(after, tmp_path / "missing.json") is None
    path = tmp_path / "depth.json"
    path.write_text(json.dumps({"checked": "t", "rule": "r", "tiles": [
        {"tile": "A", "file_day_level": 3}, {"tile": "Z", "file_day_level": 3}]}))
    out = mod.file_day_depth_summary(after, path)
    assert [r["tile"] for r in out["tiles"]] == ["A"]
    assert out["file_day_found"] == 1 and out["not_checked"] == ["C"] and out["not_found"] == []


def test_anova_sums_match_the_per_group_definition() -> None:
    rng = np.random.default_rng(7)
    v = rng.normal(size=400)
    g = rng.integers(0, 60, 400)
    n, k, total, between = mod._anova(v, g)
    keys = np.unique(g)
    want = sum(v[g == key].size * (v[g == key].mean() - v.mean()) ** 2 for key in keys)
    assert (n, k) == (400, keys.size) and total == pytest.approx(((v - v.mean()) ** 2).sum()) and between == pytest.approx(want)
    assert mod._anova([], []) == (0, 0, 0.0, 0.0)


# -- tile lists ----------------------------------------------------------------------------

DEM = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1m/Projects/{p}/TIFF/USGS_1m_{t}_{p}.tif"


def _old_pager(get, dataset: str, bbox) -> list[dict]:
    """The TNM pager D used up to vector H (removed): it stopped at the first empty page and kept repeats."""
    import json
    import urllib.parse

    items, offset = [], 0
    while True:
        q = urllib.parse.urlencode({"datasets": dataset, "bbox": ",".join(f"{v}" for v in bbox), "max": "1000",
                                    "offset": str(offset)})
        page = json.loads(get(f"{mod.TNM_API}?{q}"))
        got = page.get("items", [])
        items.extend(got)
        offset += len(got)
        if not got or offset >= int(page.get("total", 0)):
            return items


def test_the_strict_listing_gives_d_what_the_old_pager_lost(monkeypatch) -> None:
    import json
    import sys

    a, b = (DEM.format(p="PR_PRVI_A_2018", t=t) for t in ("x86y204", "x87y204"))
    # an error answer, then the API's repeat: the second page holds an item the first page already had
    answers = [{"error": "Expecting value", "showToast": True},
               {"items": [{"downloadURL": a}, {"downloadURL": b}], "total": 3}, {"items": [{"downloadURL": a}], "total": 3}]
    chk = sys.modules[mod.tnm_listing.__module__]

    def fake_get(seq):
        it = iter(seq)
        return lambda url: json.dumps(next(it)).encode()

    assert _old_pager(fake_get(answers), mod.DEM_2018_DATASET, mod.PR_BBOX) == []            # every tile silently lost
    assert len(_old_pager(fake_get(answers[1:]), mod.DEM_2018_DATASET, mod.PR_BBOX)) == 3    # the repeat kept
    monkeypatch.setattr(chk.time, "sleep", lambda s: None)
    monkeypatch.setattr(chk, "get", fake_get(answers + answers[1:] + answers[1:]))
    dem, info = mod.dem_2018_tiles()
    assert [d["url"] for d in dem] == [a, b] and info["kept"] == 2 and info["duplicates"] == [a]
    assert info["answers"] == [{"total": 3, "rows": 3, "unique": 2}] * 3 and not info["answers_differed"]


def test_d_lists_keep_their_tiles_once(monkeypatch) -> None:
    a = DEM.format(p="PR_PRVI_A_2018", t="x86y204")
    items = [{"downloadURL": a, "boundingBox": {"minX": 0}}, {"downloadURL": a},
             {"downloadURL": DEM.format(p="PR_PuertoRicoUSVI_D24", t="x86y204").replace("_2018", "")},
             {"downloadURL": a.replace(".tif", ".xml")}]
    monkeypatch.setattr(mod, "tnm_listing", lambda params: (items, {"answers": [], "duplicates": [], "answers_differed": False}))
    dem, info = mod.dem_2018_tiles()
    assert dem == [{"url": a, "bbox": {"minX": 0}, "title": None}] and info["kept"] == 1
    laz = "https://rockyweb.usgs.gov/x/USGS_LPC_PR_PuertoRico_2015_19QGA58002700_LAS_2018.laz"
    lpc = [{"title": mod.LPC_TITLE + " 19QGA58002700", "downloadLazURL": laz}, {"title": mod.LPC_TITLE, "downloadURL": laz},
           {"title": "USGS Lidar Point Cloud PR Other 19QGA58002700", "downloadURL": laz.replace("2015", "2019")}]
    monkeypatch.setattr(mod, "tnm_listing", lambda params: (lpc, {"answers": [], "duplicates": [], "answers_differed": False}))
    tiles, info = mod.lpc_tiles()
    assert list(tiles) == ["19QGA58002700"] and tiles["19QGA58002700"]["url"] == laz and info["kept"] == 1
    lpc.append({"title": mod.LPC_TITLE, "downloadURL": laz.replace("/x/", "/y/")})
    with pytest.raises(ValueError, match="two URLs"):
        mod.lpc_tiles()
    assert mod.tnm_params("d") == {"datasets": "d", "bbox": "-67.95,17.85,-65.2,18.55"}


def test_staged_listings_name_their_tiles() -> None:
    keys = ["StagedProducts/Elevation/1m/Projects/PR_PRVI_A_2018/TIFF/USGS_1m_x86y204_PR_PRVI_A_2018.tif",
            "StagedProducts/Elevation/1m/Projects/PR_PRVI_VI_B1_2018/TIFF/USGS_1m_x31y202_PR_PRVI_VI_B1_2018.tif",
            "StagedProducts/Elevation/1m/Projects/PR_PRVI_A_2018/metadata/USGS_1m_x86y204_PR_PRVI_A_2018.xml",
            "StagedProducts/Elevation/1m/Projects/PR_PRVI_A_2018/TIFF/USGS_1m_x86y204_PR_PRVI_E_2018.tif"]
    got = mod.staged_dem_tiles(keys)
    assert got == {"PR_PRVI_A_2018": [f"{mod.BUCKET}/{keys[0]}"], "PR_PRVI_VI_B1_2018": [f"{mod.BUCKET}/{keys[1]}"]}
    page = ('<a href="USGS_LPC_PR_PuertoRico_2015_19QGA58002700_LAS_2018.laz">x</a> '
            "metadata/USGS_LPC_PR_PuertoRico_2015_19QFA10005700_LAS_2018_meta.xml USGS_LPC_PR_Other_19QFA10005850_LAS_2018")
    assert mod.lpc_names(page) == {"19QGA58002700", "19QFA10005700"}


def test_set_comparisons_and_fingerprints() -> None:
    c = mod.compare_sets(["a", "b", "b"], ["b", "c"])
    assert c == {"a": 2, "b": 2, "both": 1, "only_a": ["a"], "only_b": ["c"], "equal": False}
    assert mod.compare_sets("ab", "ba")["equal"]
    assert mod.url_digest(["b", "a", "a"]) == mod.url_digest(["a", "b"]) != mod.url_digest(["a"])


def test_boxes_overlap_edges_included() -> None:
    box = {"minX": 0.0, "maxX": 1.0, "minY": 0.0, "maxY": 1.0}
    assert mod.boxes_overlap(box, {"minX": 1.0, "maxX": 2.0, "minY": 0.5, "maxY": 2.0})       # shared edge
    assert not mod.boxes_overlap(box, {"minX": 1.01, "maxX": 2.0, "minY": 0.0, "maxY": 1.0})
    assert not mod.boxes_overlap(box, None) and not mod.boxes_overlap({}, box)


def test_a_missing_project_in_the_box_stops_the_all_clear() -> None:
    same = {"equal": True, "only_a": [], "only_b": []}
    comparisons = {k: same for k in ("dem_tnm_vs_staged", "lpc_tnm_vs_rockyweb", "d_dem_read_vs_staged",
                                     "lpc_usgs_vs_noaa")}
    local = {"usgs": None, "noaa": None}
    rows = [{"why_unread": "earlier_tile_filled"}]

    def verdict(overlaps: bool) -> dict:
        excluded = {"PR_PRVI_X_2018": {"tiles": 5, "overlaps_bbox": overlaps}}
        return mod.tile_list_verdict(comparisons, excluded, local, rows, {"T1": 0}, [])

    off_box, in_box = verdict(False), verdict(True)
    assert off_box["dem_list_complete"] and off_box["no_reference_lost"]
    assert off_box["excluded_projects_off_box"] == ["PR_PRVI_X_2018"]
    # TNM lacking a whole project inside the box leaves it out of the staged set too, so the two sets still
    # agree: only the overlap check sees the gap, and no reference may then be called safe.
    assert not in_box["dem_list_complete"] and not in_box["no_reference_lost"]
    assert in_box["excluded_projects_off_box"] == []
    assert not mod.tile_list_verdict(comparisons, {}, local, rows, {"T1": 3}, [])["no_reference_lost"]


def test_unread_tiles_are_sorted_by_why() -> None:
    box = {"minX": 0.0, "maxX": 1.0, "minY": 0.0, "maxY": 1.0}
    unread = [{"url": "u/2_E.tif", "bbox": box}, {"url": "u/9_far.tif", "bbox": {"minX": 5.0, "maxX": 6.0, "minY": 5.0, "maxY": 6.0}}]
    lpc = {"T1": {"minX": 0.5, "maxX": 0.6, "minY": 0.5, "maxY": 0.6}, "T2": {"minX": 0.9, "maxX": 1.5, "minY": 0.9, "maxY": 1.5}}
    rows = mod.unread_tile_rows(unread, ["T1", "T2"], lpc, {"T1": ["u/2_A_PR_PRVI_.tif", "wc.tif"], "T2": ["u/1_PR_PRVI_.tif"]})
    assert [r["why_unread"] for r in rows] == ["earlier_tile_filled", "no_overlap"]
    assert rows[0]["overlapping_2016_tiles"] == 2 and rows[0]["examined"][0]["dem_read"] == ["u/2_A_PR_PRVI_.tif"]
    assert "second_look_ground_read" not in rows[0] and rows[0]["examined"][0]["ground_read"] is None
    rows = mod.unread_tile_rows(unread[:1], ["T1", "T2"], lpc, {"T1": ["u/3_PR_PRVI_.tif"], "T2": ["u/1_PR_PRVI_.tif"]},
                                {"T1": 0, "T2": 120})
    assert rows[0]["why_unread"] == "not_explained" and [e["earlier_read"] for e in rows[0]["examined"]] == [False, True]
    assert rows[0]["second_look_ground_read"] == {"T1": 0}             # the rule's verdict stands; the look is beside it
    assert mod.unread_tile_rows(unread[:1], ["T1"], lpc, None)[0]["why_unread"] == "no_cache"
    assert mod.unread_tile_rows(unread[:1], ["T1"], lpc, {})[0]["why_unread"] == "not_explained"   # tile not cached


def test_tiles_around_go_by_their_boxes_not_their_names() -> None:
    # TNM boxes of 2016 tiles near 66.82 W, 18.08 N: the square letter changes along the row.
    boxes = {"19QGA58002700": {"minX": -66.8301, "maxX": -66.8159, "minY": 18.0769, "maxY": 18.0904},
             "19QGV56502700": {"minX": -66.8443, "maxX": -66.8301, "minY": 18.0768, "maxY": 18.0904},
             "19QGV58002550": {"minX": -66.8301, "maxX": -66.8159, "minY": 18.0633, "maxY": 18.0769},
             "19QGV55002400": {"minX": -66.8584, "maxX": -66.8442, "minY": 18.0497, "maxY": 18.0633},
             "19QGA58002850": None}
    assert mod.tiles_around("19QGA58002700", boxes) == ["19QGV56502700", "19QGV58002550"]
    assert mod.tiles_around("nope", boxes) == []


# -- receipt -------------------------------------------------------------------------------

RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_flight_lines_2026-12-13"


def _table(name: str, key: str) -> list[dict]:
    import json

    data = json.loads((RECEIPT / name).read_text())
    return [dict(zip(data["columns"], row)) for row in data[key]]


@pytest.fixture(scope="module")
def receipt() -> dict:
    import json

    return json.loads((RECEIPT / "attribution.json").read_text())


@pytest.fixture(scope="module")
def segments() -> list[dict]:
    import json

    segs = mod.annotate(_table("segments.json", "segments"))
    for i, *bins in json.loads((RECEIPT / "scan.json").read_text())["scan"]:
        segs[i]["scan"] = bins
    return segs


@pytest.fixture(scope="module")
def pairs() -> list[list]:
    import json

    return json.loads((RECEIPT / "pairs.json").read_text())["pairs"]


@pytest.fixture(scope="module")
def tiles() -> list[dict]:
    return _table("tiles.json", "tiles")


def test_segment_summary_recomputes_from_the_segments_and_pairs(receipt: dict, segments: list[dict], pairs: list[list]) -> None:
    import json

    got = json.loads(json.dumps(mod.segment_summary(segments, pairs)))
    for key, value in got.items():
        assert receipt["summary"][key] == value, key


def test_segments_and_pairs_are_well_formed(receipt: dict, segments: list[dict], pairs: list[list]) -> None:
    assert len(segments) == receipt["summary"]["segments"] and all(s["kept"] >= mod.SEGMENT_MIN for s in segments)
    assert all(s["median_m"] is not None for s in segments)
    assert all(0 <= i < j < len(segments) and n >= 1 for i, j, n, _ in pairs)
    assert len({(i, j) for i, j, _, _ in pairs}) == len(pairs)


def test_scan_bins_are_well_formed(receipt: dict, segments: list[dict]) -> None:
    import json

    scan = json.loads((RECEIPT / "scan.json").read_text())
    assert scan["bins_deg"] == list(mod.SCAN_BINS_DEG) and scan["labels"] == list(mod.SCAN_LABELS)
    idx = [r[0] for r in scan["scan"]]
    assert idx == sorted(set(idx)) and all(0 <= i < len(segments) for i in idx)
    for _, *bins in scan["scan"]:
        assert len(bins) == len(mod.SCAN_LABELS)
        assert all(n >= 0 and ((m is None) == (n < mod.SCAN_MIN)) for n, m in bins)
    st = receipt["summary"]["scan_angle"]
    assert st["segments_with_scan"] == len(idx) and sum(st["points_by_bin"]) == sum(n for _, *b in scan["scan"] for n, _ in b)


def test_tile_summary_recomputes_from_the_tiles(receipt: dict, tiles: list[dict]) -> None:
    import json

    got = json.loads(json.dumps(mod.tile_summary(tiles, mod.c_tile_medians())))
    for key, value in got.items():
        assert receipt["summary"][key] == value, key


def test_every_tile_was_read_from_the_noaa_copy(receipt: dict, tiles: list[dict]) -> None:
    import json

    prov = json.loads((RECEIPT / "tiles_provenance.json").read_text())
    rows = {r[0]: dict(zip(prov["noaa_tile_columns"], r)) for r in prov["noaa_tiles"]}
    assert set(rows) == {t["tile"] for t in tiles} and len(rows) == len(tiles) == receipt["tiles_read"]
    assert receipt["tiles_read"] + len(receipt["tiles_failed"]) <= receipt["tiles_listed"]
    assert receipt["bytes_read"] == sum(t["bytes_read"] for t in tiles)
    assert prov["noaa_url"] == f"{mod.NOAA_BUCKET}/<key>" and prov["noaa_metadata_etag"]
    for t in tiles:
        r = rows[t["tile"]]
        day, tile = mod.noaa_key(r["key"])
        assert tile == t["tile"] and day.isoformat() == t["file_day"] and r["key"].startswith(mod.NOAA_PREFIX)
        assert r["etag"] and r["content_length"] > 0
    common = receipt["tiles_common"]
    assert common["point_format"] == [6] and common["gps_time_type"] == [1] and common["las_version"] == ["1.4"]
    assert common["levels_read"] == [f"0-{mod.COPC_LEVELS}"]
    assert all("NAD83(2011) / UTM zone" in c and "PRVD02" in c for c in common["crs"])


def test_every_point_day_falls_in_a_collection_period(receipt: dict) -> None:
    s = receipt["summary"]
    assert s["point_days"]["outside_campaigns"] == [] and s["segment_days_outside_campaigns"] == []
    early = [d for d in s["point_days"]["outside_project_window"] if d < mod.PROJECT_WINDOW[0].isoformat()]
    assert early and all(mod.campaign_of(date.fromisoformat(d)) == 0 for d in early)


def test_each_tiles_file_name_date_is_its_first_point_day(receipt: dict) -> None:
    check = receipt["summary"]["file_day_check"]
    after = check["first_point_day_after_file_day"]
    assert check["first_point_day_before_file_day"] == []
    assert check["first_point_day_equals_file_day"] + len(after) == check["tiles"] == receipt["tiles_read"]
    if after:                                   # the sample missed the day; a deeper level holds it
        depth = receipt["file_day_depth"]
        assert [r["tile"] for r in depth["tiles"]] == after and depth["file_day_found"] == len(after)
        assert depth["not_checked"] == depth["not_found"] == []
        assert all(r["file_day_level"] > mod.COPC_LEVELS and r["file_day_points"] > 0 for r in depth["tiles"])


def test_the_copies_and_the_2016_dem_agree(receipt: dict) -> None:
    copies = receipt["copies"]
    assert copies["run"] and copies["agree"] and abs(copies["signed_noaa_minus_usgs_m"]["median_m"]) <= mod.COPIES_M
    assert copies["cells"] == sum(r["cells"] for r in copies["rows"])
    pm = receipt["summary"]["agreement"]["point_cloud_vs_2016_dem_same_points"]["point_minus_dem2016_tile_median_m"]
    assert abs(pm["median"]) <= mod.COPIES_M
    core = receipt["summary"]["agreement"]["core_tiles_vs_dem_comparison"]
    assert core["tiles"] == core["dem_tiles_with_1ha"] and core["within"] == core["tiles"]


def test_receipts_record_no_credentials() -> None:
    names = ("attribution.json", "segments.json", "pairs.json", "scan.json", "tiles.json", "tiles_provenance.json")
    text = "".join((RECEIPT / n).read_text() for n in names)
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz", "token="):
        assert marker not in text


def test_the_documented_findings_hold_in_the_receipt(receipt: dict) -> None:
    """The claims docs/sources/dem_lidar_comparison.md makes from this receipt, as bounds."""
    s = receipt["summary"]
    signed = s["same_place"]["other_campaign_signed_m"]
    # Collection periods differ overall but not where they overlap: the difference is where each flew.
    assert abs(s["campaign"]["campaign2_minus_campaign1"]["difference_m"]) >= 0.05
    assert abs(signed["c2_minus_c1"]["median_m"]) <= 0.01 and abs(signed["c1_minus_c0"]["median_m"]) <= 0.01
    # Two lines over the same 100 m cells agree whatever separates them.
    for k in ("same_day_other_line", "other_day_same_campaign", "other_campaign"):
        assert s["same_place"]["pairs"][k]["median_abs_gap_m"] <= 0.015, k
    assert s["same_place_cells"]["place_share_on_shared_cells"]["omega2"] >= 0.9
    # The place pattern is not a tilt, the geoid change or distance from the GNSS base stations.
    surf = s["tile_offset_surfaces"]
    assert surf["plane"]["share_of_variance"] <= 0.1 and abs(surf["geoid18_minus_geoid12b"]["spearman"]) <= 0.3
    assert abs(surf["nearest_cors"]["spearman_abs_departure"]) <= 0.1
    # Offsets drift apart with distance.
    gaps = [r["median_abs_diff_m"] for r in s["offset_by_distance"]]
    assert gaps[0] < gaps[-1]
    # Line geometry: no roll; right minus left beyond 15 degrees is under a centimetre.
    assert abs(s["scan_angle"]["right_minus_left_m"]["over_15"]["median_m"]) <= 0.01


# -- tile lists receipt (vector H) ---------------------------------------------------------

LISTS = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_tile_lists_2026-12-22"


@pytest.fixture(scope="module")
def tile_lists() -> dict:
    import json

    return json.loads((LISTS / "tile_lists.json").read_text())


@pytest.fixture(scope="module")
def d_provenance() -> dict:
    import json

    return json.loads((RECEIPT / "tiles_provenance.json").read_text())


def test_d_tile_lists_equal_the_independent_listings(tile_lists: dict) -> None:
    c, ind, tnm = tile_lists["comparisons"], tile_lists["independent"], tile_lists["tnm"]
    assert c["dem_tnm_vs_staged"]["equal"] and c["lpc_tnm_vs_rockyweb"]["equal"]
    assert c["lpc_rockyweb_vs_s3_browse"]["equal"] and c["lpc_rockyweb_vs_s3_metadata"]["equal"]
    staged = ind["dem_2018_staged"]
    assert staged["tiles"] == sum(staged["projects"].values()) == tnm["dem_2018"]["kept"]
    assert staged["sha256"] == tnm["dem_2018"]["sha256_kept"] and ind["lpc_rockyweb"]["sha256"] == tnm["lpc"]["sha256_kept"]
    assert ind["lpc_rockyweb"]["tiles"] == tnm["lpc"]["kept"] and ind["lpc_s3"]["laz_keys"] == 0
    # The projects outside the query are the Virgin Islands', east of the box by their own GeoTIFF headers.
    assert sorted(staged["excluded"]) == ["PR_PRVI_VI_B1_2018", "PR_PRVI_VI_B2_2018"]
    assert all(not e["overlaps_bbox"] and e["lonlat_box_from_headers"]["minX"] > mod.PR_BBOX[2]
               for e in staged["excluded"].values())
    v = tile_lists["verdict"]
    assert v["dem_list_complete"] and v["lpc_list_complete"] and v["d_read_only_listed_tiles"]


def test_the_lookups_record_their_answers(tile_lists: dict) -> None:
    for key in ("dem_2018", "lpc"):
        t = tile_lists["tnm"][key]
        assert len(t["answers"]) == mod.TNM_ANSWERS
        assert all(a["rows"] >= a["unique"] and a["rows"] >= a["total"] for a in t["answers"]), key
        assert t["kept"] <= max(a["unique"] for a in t["answers"])
    dem = tile_lists["tnm"]["dem_2018"]
    assert all(a["rows"] - a["unique"] <= len(dem["duplicates"]) for a in dem["answers"])


def test_d_read_only_tiles_its_list_held(tile_lists: dict, d_provenance: dict) -> None:
    read = [u for u in d_provenance["rasters_read"] if "_PR_PRVI_" in u]
    c = tile_lists["comparisons"]["d_dem_read_vs_staged"]
    assert c["only_a"] == [] and c["a"] == len(read) == tile_lists["independent"]["d_dem_read"]["tiles"]
    assert c["b"] - c["a"] == len(c["only_b"]) == len(tile_lists["unread_tiles"]["rows"])
    assert sorted(r["url"] for r in tile_lists["unread_tiles"]["rows"]) == c["only_b"]
    noaa = [row[0] for row in d_provenance["noaa_tiles"]]
    assert tile_lists["independent"]["noaa_8630"]["sha256"] == mod.url_digest(noaa)


def test_the_verdict_follows_from_the_receipt(tile_lists: dict) -> None:
    rows = tile_lists["unread_tiles"]["rows"]
    second = {t: g for r in rows for t, g in r.get("second_look_ground_read", {}).items()}
    got = mod.tile_list_verdict(tile_lists["comparisons"], tile_lists["independent"]["dem_2018_staged"]["excluded"],
                                tile_lists["local_catalogues"], rows, second, sorted(tile_lists["usgs_only"]))
    assert got == tile_lists["verdict"]


def test_unread_tiles_follow_the_rule_fixed_before_the_run(tile_lists: dict) -> None:
    rows = tile_lists["unread_tiles"]["rows"]
    for r in rows:
        ex = r["examined"]
        assert len(ex) == r["overlapping_2016_tiles"]
        for e in ex:
            if e["dem_read"] is not None:
                assert e["earlier_read"] == any(u < r["url"] for u in e["dem_read"])
        if not ex:
            assert r["why_unread"] == "no_overlap"
        elif tile_lists["unread_tiles"]["cache"] is None:
            assert r["why_unread"] == "no_cache"
        else:
            assert r["why_unread"] == ("earlier_tile_filled" if all(e["earlier_read"] for e in ex) else "not_explained")
    v = tile_lists["verdict"]
    assert v["unread_tiles"] == len(rows) and sum(v["unread_why"].values()) == len(rows)
    assert v["unread_all_explained"] == all(r["why_unread"] in ("no_overlap", "earlier_tile_filled") for r in rows)
    # Second look, outside the rule: each 2016 tile that read no earlier DEM tile, and its ground points in D's receipt.
    ground = {t["tile"]: t["ground_read"] for t in _table("tiles.json", "tiles")}
    second = {}
    for r in rows:
        failing = {e["tile"]: e["ground_read"] for e in r["examined"] if not e["earlier_read"]}
        assert r.get("second_look_ground_read", {}) == (failing if r["why_unread"] == "not_explained" else {})
        assert all(e["ground_read"] == ground[e["tile"]] for e in r["examined"])
        second.update(failing if r["why_unread"] == "not_explained" else {})
    assert v["second_look"] == {"2016_tiles_reading_no_earlier_dem_tile": len(second),
                                "of_which_without_ground_points": sum(g == 0 for g in second.values())}
    assert v["no_reference_lost"] == (v["dem_list_complete"] and all(g == 0 for g in second.values())
                                      and "no_cache" not in v["unread_why"])


def test_the_usgs_copy_holds_one_tile_noaa_lacks(tile_lists: dict) -> None:
    c = tile_lists["comparisons"]["lpc_usgs_vs_noaa"]
    assert c["only_a"] == ["19QGA58002700"] and c["only_b"] == [] and c["b"] == 4452
    t = tile_lists["usgs_only"]["19QGA58002700"]
    h = t["header"]
    assert t["head"]["etag"] and t["head"]["content_length"] > 0 and t["tile_metadata"]["etag"]
    assert h["point_count"] > 0 and sum(h["points_by_return"]) == h["point_count"]
    assert all(lo <= hi for lo, hi in zip(h["mins"], h["maxs"]))
    assert t["tile_metadata"]["bounding"] == {"westbc": t["tnm_bbox"]["minX"], "eastbc": t["tnm_bbox"]["maxX"],
                                              "southbc": t["tnm_bbox"]["minY"], "northbc": t["tnm_bbox"]["maxY"]}
    around = t["tiles_around_in_noaa"]
    assert 3 <= len(around) <= 8 and all(around.values())     # its neighbours are in NOAA 8630; only it is missing


def test_local_catalogues_agree_where_present(tile_lists: dict) -> None:
    for c in (tile_lists["local_catalogues"]["usgs"], tile_lists["local_catalogues"]["noaa"]):
        if c:
            assert c["equals_staged"] and c["dem_2018_rows"] - c["dem_2018_unique"] == len(c["repeated"])


def test_tile_list_receipt_records_no_credentials_or_local_paths() -> None:
    text = (LISTS / "tile_lists.json").read_text()
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz", "token=", "/home/", "/root/", "/tmp/"):
        assert marker not in text
