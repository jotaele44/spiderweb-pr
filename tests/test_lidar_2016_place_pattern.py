"""Whose is the 2016 lidar's place pattern: tile geometry, GNSS series, the three-cornered hat, the
verdict rule and the receipt. No network."""

from __future__ import annotations

import importlib.util
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "trace_lidar_2016_place_pattern.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load(SCRIPT, "trace_lidar_2016_place_pattern")


# -- geometry ------------------------------------------------------------------------------

def test_a_2016_tile_name_gives_its_epsg6566_square() -> None:
    # 19QFA23504050: y0 = 200,000 + 10 x 4050; x0 = 10 x 2350 plus the 100 km that holds the tile's point.
    assert mod.tile_footprint("19QFA23504050", 124_372.0) == (123_500.0, 240_500.0, 125_000.0, 242_000.0)
    assert mod.tile_footprint("20QKE64502400", 264_700.0) == (264_500.0, 224_000.0, 266_000.0, 225_500.0)
    with pytest.raises(ValueError):
        mod.tile_footprint("19QFA23504050", 125_100.0)          # past the square's east edge


def test_usgs_1m_tile_index_bounds_and_overlaps() -> None:
    assert mod.usgs_index_bounds(68, 203) == (680_000.0, 2_020_000.0, 690_000.0, 2_030_000.0)
    assert mod.usgs_indices((681_000, 2_021_000, 682_500, 2_022_500)) == [(68, 203)]
    assert mod.usgs_indices((680_000, 2_020_000, 690_000, 2_030_000)) == [(68, 203)]   # edges touching do not count
    assert mod.usgs_indices((689_500, 2_029_500, 691_000, 2_031_000)) == [(68, 203), (68, 204), (69, 203), (69, 204)]


def test_usgs_names_parse_with_and_without_a_zone() -> None:
    assert mod.parse_usgs_name("x/TIFF/USGS_1M_19_x68y203_PR_PuertoRicoUSVI_D24.tif") == (19, 68, 203)
    assert mod.parse_usgs_name("x/TIFF/USGS_1m_x68y203_PR_PRVI_E_2018.tif") == (None, 68, 203)
    assert mod.parse_usgs_name("x/TIFF/USGS_1M_20_x13y202_PR_PuertoRicoUSVI_D24.tif") == (20, 13, 202)
    assert mod.parse_usgs_name("x/TIFF/readme.tif") is None
    assert mod.zone_of_index(68) == 19 and mod.zone_of_index(86) == 19
    assert mod.zone_of_index(13) == 20 and mod.zone_of_index(33) == 20


@pytest.mark.parametrize("lon, lat, region, x, part", [
    (-66.10, 18.45, "main", 230_000.0, 6),       # San Juan
    (-67.14, 18.20, "main", 120_000.0, 4),       # Mayaguez
    (-66.60, 18.00, "main", 199_000.0, 6),       # on the seam: east
    (-65.45, 18.12, "vieques", 0.0, 1),
    (-65.30, 18.31, "culebra", 0.0, 3),
    (-67.90, 18.08, "mona", 0.0, 2),
    (-67.48, 18.38, "desecheo", 0.0, None),
    (-65.65, 18.33, "main", 260_000.0, 6),       # Fajardo, west of the Culebra box
])
def test_regions_and_d24_parts(lon, lat, region, x, part) -> None:
    assert mod.region_of(lon, lat) == region
    assert mod.d24_part(region, x) == part


def test_lattice_interpolation_is_exact_on_a_linear_field() -> None:
    nr, nc = np.array([0, 100, 200, 250]), np.array([0, 100, 180])
    values = 2.0 * nr[:, None] + 3.0 * nc[None, :] + 1.0
    rows, cols = np.array([0, 37, 150, 249, 250]), np.array([0, 99, 101, 179, 180])
    assert np.allclose(mod.interp_lattice(values, nr, nc, rows, cols), 2.0 * rows + 3.0 * cols + 1.0)


# -- GNSS ----------------------------------------------------------------------------------

def _tenv3(rows: list[tuple[int, float]], u0: float = 25.0) -> str:
    head = "site YYMMMDD yyyy.yyyy __MJD week d reflon _e0(m) __east(m) ____n0(m) _north(m) u0(m) ____up(m) _ant(m)"
    body = [f"PRXX 16JAN01 2016.0000 {mjd} 1877 5 -66.0 0 0.100 0 0.200 {u0} {up:.5f} 0.0 0.001 0.001 0.003"
            for mjd, up in rows]
    return "\n".join([head, *body, "short line", "PRXX bad bad bad 1 2 3 4 5 6 7 8 9"])


def test_tenv3_series_parse_sorted_with_the_reference_height_added() -> None:
    assert mod.mjd_to_date(57388) == date(2016, 1, 1) and mod.mjd_to_date(57388.9) == date(2016, 1, 1)
    days, up = mod.parse_tenv3(_tenv3([(57390, 0.002), (57388, 0.001), (57389, -0.004)]))
    assert [date.fromordinal(int(d)) for d in days] == [date(2016, 1, 1), date(2016, 1, 2), date(2016, 1, 3)]
    assert np.allclose(up, [25.001, 24.996, 25.002])


def test_windowed_levels_changes_and_rates() -> None:
    d0 = date(2015, 7, 1)
    days = np.array([(d0 + timedelta(days=i)).toordinal() for i in range(1700)], dtype=np.int64)
    rate = -0.0024
    up = rate * (days - days[0]) / 365.0
    step = date(2018, 1, 1).toordinal()
    stepped = up + np.where(days >= step, 0.05, 0.0)
    assert mod.level_at(days, up, d0 + timedelta(days=100)) == pytest.approx(rate * 100 / 365.0)
    assert mod.level_at(days, up, date(2010, 1, 1)) is None                        # no days in the window
    assert mod.level_at(days[::10], up[::10], d0 + timedelta(days=100)) is None     # 3 days < GNSS_MIN_DAYS
    got = mod.vertical_change(days, stepped, date(2017, 6, 1), date(2018, 6, 1))
    assert got == pytest.approx(0.05 + rate * (date(2018, 6, 1) - date(2017, 6, 1)).days / 365.0, abs=1e-6)
    r = mod.annual_rate(days, up)
    assert r["m_per_yr"] == pytest.approx(rate) and r["pairs"] > 1000
    assert r["span"] == ["2015-07-01", "2019-12-27"]
    assert mod.annual_rate(days[:200], up[:200]) is None                            # no one-year pairs


def test_epochs_from_the_catalog_windows_and_tile_days() -> None:
    assert mod.window_midpoint({"start": "2018-04-17", "end": "2019-04-19"}) == date(2018, 10, 17)
    assert mod.window_midpoint({"start": "2023-12-27", "end": "2025-03-20"}) == date(2024, 8, 7)
    assert mod.catalog_window(mod.SOURCE_ID_2018) == {"start": "2018-04-17", "end": "2019-04-19"}
    assert mod.catalog_window(mod.SOURCE_ID_D24) == {"start": "2023-12-27", "end": "2025-03-20"}
    assert mod.catalog_window(mod.SOURCE_ID_2016)["start"] == "2015-09-19"
    assert mod.dominant_day({"2016-03-01": [100, 40], "2016-03-02": [90, 60], "2016-03-03": [5, 60]}) == "2016-03-02"
    assert mod.dominant_day({}) is None and mod.dominant_day(None) is None


# -- the three-cornered hat and the verdict ------------------------------------------------

def _surveys(n: int, s16: float, s18: float, s24: float, seed: int = 7) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    e16, e18, e24 = rng.normal(0, s16, n), rng.normal(0, s18, n), rng.normal(0, s24, n)
    return e16 - e18, e24 - e18


def test_the_three_cornered_hat_recovers_each_surveys_spread() -> None:
    v1, v2 = _surveys(40_000, 0.06, 0.03, 0.02)
    s = mod.pair_core(v1, v2)
    assert s["survey_std_m"]["2016"] == pytest.approx(0.06, abs=0.002)
    assert s["survey_std_m"]["2018"] == pytest.approx(0.03, abs=0.002)
    assert s["survey_std_m"]["d24"] == pytest.approx(0.02, abs=0.003)
    assert s["share_2018"] == pytest.approx(0.03 ** 2 / (0.06 ** 2 + 0.03 ** 2), abs=0.02)
    assert s["r2"] == pytest.approx(s["pearson"] ** 2) and s["n"] == 40_000
    assert s["std_m"]["2016_minus_d24"] == pytest.approx(np.std(v1 - v2, ddof=1))


@pytest.mark.parametrize("s16, s18, s24, label", [
    (0.01, 0.08, 0.01, "2018's"),        # 2018 carries the place pattern: both differences move together
    (0.08, 0.01, 0.01, "2016's"),        # 2016 carries it: D24 - 2018 is flat
    (0.06, 0.04, 0.04, "mixed"),
])
def test_the_verdict_rule_names_the_survey_that_carries_the_spread(s16, s18, s24, label) -> None:
    v1, v2 = _surveys(3000, s16, s18, s24)
    stats = mod.pair_stats(v1, v2, boot=0)
    assert mod.verdict(stats)["label"] == label


def test_steady_ground_motion_reads_as_motion() -> None:
    rng = np.random.default_rng(3)
    rate = rng.normal(0, 0.01, 3000)                  # m/yr, place by place
    v1 = -2.5 * rate + rng.normal(0, 0.004, 3000)     # 2016 - 2018 = -m(2016 -> 2018)
    v2 = 5.8 * rate + rng.normal(0, 0.004, 3000)      # D24 - 2018 = +m(2018 -> D24)
    v = mod.verdict(mod.pair_stats(v1, v2, boot=0))
    assert v["label"] == "ground motion" and v["checks"]["ground motion"]["spearman"] <= -0.9


def test_pair_stats_leaves_out_land_change_and_bootstraps_the_units() -> None:
    v1, v2 = _surveys(400, 0.05, 0.03, 0.02)
    v1[:3] += 4.0                                     # an earthwork moves one difference by metres
    s = mod.pair_stats(v1, v2, boot=200, seed=11)
    assert s["left_out"] == 3 and s["n"] == 397 and s["resamples"] == 200 and s["seed"] == 11
    for k in ("spearman", "r2", "share_2018"):
        lo, hi = s["ci95"][k]
        assert lo <= s[k] <= hi, k
    assert s == mod.pair_stats(v1, v2, boot=200, seed=11)          # seeded: the receipt reproduces
    assert mod.pair_stats(v1[:9], v2[:9]) is None
    assert mod.verdict(None)["label"] == "not tested"


def test_joint_keep_drops_a_unit_out_on_either_difference() -> None:
    a = np.r_[np.linspace(-0.05, 0.05, 50), 2.0, 0.0]
    b = np.r_[np.linspace(-0.04, 0.04, 50), 0.0, -3.0]
    keep = mod.joint_keep(a, b)
    assert keep[:50].all() and not keep[50] and not keep[51]


def test_the_verdict_rule_is_the_one_fixed_before_the_run() -> None:
    assert mod.VERDICT_RULE == {
        "2018": {"min_share": 0.5, "min_r2": 0.5, "max_nmad_ratio_2016_minus_d24": 0.5},
        "2016": {"max_abs_spearman": 0.2, "max_nmad_ratio_d24_minus_2018": 0.5},
        "ground motion": {"max_spearman": -0.3},
    }
    assert (mod.GNSS_KM, mod.GNSS_HALF_WINDOW_D, mod.GNSS_MIN_DAYS, mod.GNSS_STILL_M) == (10.0, 15, 5, 0.01)


def test_seam_and_group_tables_on_synthetic_rows() -> None:
    rows = []
    for i, x in enumerate((196_000.0, 197_000.0, 198_000.0, 200_000.0, 201_000.0, 230_000.0)):
        east = x >= mod.D24_SEAM_X
        rows.append({"tile": f"t{i}", "x_m": x, "y_m": 240_000.0, "region": "main", "project_2018": "E" if east else "D",
                     "lidar2016_minus_2018_m": 0.05, "d24_minus_2018_m": 0.02 if east else -0.01,
                     "lidar2016_minus_d24_m": 0.03 if east else 0.06})
    s = mod.seam(rows)
    assert s["tiles"] == [3, 2] and s["d24_minus_2018_m"]["east_minus_west_m"] == 0.03
    assert s["lidar2016_minus_2018_m"]["east_minus_west_m"] == 0.0
    g = {r["project_2018"]: r for r in mod._group_table(rows, "project_2018")}
    assert g["D"]["tiles"] == 3 and g["E"]["tiles"] == 3 and g["E"]["d24_minus_2018_m"] == 0.02


# -- receipt -------------------------------------------------------------------------------

RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_place_pattern_2026-12-15"
D_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_flight_lines_2026-12-13"


@pytest.fixture(scope="module")
def receipt() -> dict:
    return json.loads((RECEIPT / "attribution.json").read_text())


@pytest.fixture(scope="module")
def rows() -> list[dict]:
    t = json.loads((RECEIPT / "tiles.json").read_text())
    assert t["columns"] == list(mod.TILE_COLUMNS)
    return [dict(zip(t["columns"], r)) for r in t["tiles"]]


def _json(x):
    return json.loads(json.dumps(x))


def test_coverage_accounts_for_every_counted_2016_tile(receipt: dict, rows: list[dict]) -> None:
    cov = receipt["coverage"]
    d_rows = mod.counted(mod.d_tiles())
    assert cov["tiles_2016"] == len(d_rows) and cov["read"] + len(cov["missing"]) == cov["tiles_2016"]
    assert cov["paired"] == len(rows) == cov["read"] - len(cov["under_min_pixels"])
    assert cov["missing"] == [] and cov["paired"] >= 0.9 * cov["tiles_2016"]
    assert cov["zone_fallback"] == sum(1 for r in rows if r["zone_fallback"])
    assert [r["tile"] for r in rows] == sorted(r["tile"] for r in rows)
    assert all(r["n_d24"] >= mod.TILE_MIN for r in rows)


def test_tile_rows_agree_with_the_2016_receipt(rows: list[dict]) -> None:
    d = {r["tile"]: r for r in mod.d_tiles()}
    for r in rows:
        src = d[r["tile"]]
        assert r["lidar2016_minus_2018_m"] == src["kept_median_m"] and r["n_2016"] == src["kept_n"]
        assert (r["x_m"], r["y_m"]) == (src["x_m"], src["y_m"])
        assert r["lidar2016_minus_d24_m"] == pytest.approx(r["lidar2016_minus_2018_m"] - r["d24_minus_2018_m"], abs=0.0015)
        assert r["region"] == mod.region_of(r["lon"], r["lat"]) and r["d24_part"] == mod.d24_part(r["region"], r["x_m"])
        assert r["zone"] in (19, 20) and (r["shared_cells"] == 0) == (r["shared_d24_minus_2018_m"] is None)


def test_pairs_and_verdicts_recompute_from_the_tiles(receipt: dict, rows: list[dict]) -> None:
    k1, k2, _ = mod.KEYS
    tiles = mod.pair_stats([r[k1] for r in rows], [r[k2] for r in rows])
    assert receipt["pairs"]["tiles"] == _json(tiles)
    assert receipt["verdict"] == _json(mod.verdict(tiles))
    shared = [r for r in rows if r["shared_cells"] >= 3]
    on_cells = mod.pair_stats([r["shared_2016_minus_2018_m"] for r in shared], [r["shared_d24_minus_2018_m"] for r in shared])
    assert receipt["pairs"]["tiles_on_shared_cells"] == _json(on_cells)
    assert receipt["verdict_on_shared_cells"] == _json(mod.verdict(on_cells))
    assert receipt["verdict"]["rule"] == _json(mod.VERDICT_RULE)


def test_place_tests_recompute_from_the_tiles(receipt: dict, rows: list[dict]) -> None:
    assert receipt["factors"] == _json(mod.factors(rows))
    assert receipt["d24_seam"] == _json(mod.seam(rows))
    assert receipt["by_project_2018"] == _json(mod._group_table(rows, "project_2018"))
    for k in mod.KEYS:
        assert receipt["spread"][k]["nmad_m"] == mod.summarize_nmad([r[k] for r in rows])
        assert receipt["spread"][k]["offset_by_distance"] == _json(mod.offset_by_distance(mod._as_tiles(rows, k)))
        assert receipt["surfaces"][k] == _json(mod.tile_offset_surfaces(mod._as_tiles(rows, k)))
    for reg, got in receipt["by_region"].items():
        sub = [r for r in rows if r["region"] == reg]
        assert got["tiles"] == len(sub)
        want = mod.pair_stats([r[mod.KEYS[0]] for r in sub], [r[mod.KEYS[1]] for r in sub], boot=0) if len(sub) >= 10 else None
        assert got["pairs"] == _json(want), reg
    assert sum(b["tiles"] for b in receipt["height_bands"]) == sum(1 for r in rows if mod.height_band(r["z2018_m"]))


def test_every_raster_read_is_listed_with_its_etag(receipt: dict, rows: list[dict]) -> None:
    prov = json.loads((RECEIPT / "tiles_provenance.json").read_text())
    assert prov["listed"][:10] == receipt["generated"] == RECEIPT.name.rsplit("_", 1)[1]
    assert set(prov["tiles"]) == {r["tile"] for r in rows}
    n = len(prov["rasters"])
    assert all(t and all(0 <= i < n for i in t) for t in prov["tiles"].values())
    assert {i for t in prov["tiles"].values() for i in t} == set(range(n))
    prefixes = (*(f"{mod.TNM_BUCKET}/{mod.DEM_1M_PREFIX}{p}/TIFF/" for p in (*mod.PROJECTS_2018, mod.PROJECT_D24)),
                mod.WORLDCOVER.split("{tile}")[0])
    for r in prov["rasters"]:
        assert r["etag"] and r["size"] > 0 and r["last_modified"], r["url"]
        assert r["url"].startswith(prefixes), r["url"]
    for p in prefixes:
        assert any(r["url"].startswith(p) for r in prov["rasters"]) or "PR_PRVI_" in p, p


def test_gnss_receipt_records_each_series(receipt: dict) -> None:
    g = json.loads((RECEIPT / "gnss.json").read_text())
    assert g["stations_sha256"] and g["series_url"] == mod.UNR_TENV3
    assert all(s["sha256"] and s["url"] == mod.UNR_TENV3.format(station=s["station"]) for s in g["series"] if "error" not in s)
    assert receipt["gnss"]["epochs"]["2018"] == "2018-10-17" and receipt["gnss"]["epochs"]["d24"] == "2024-08-07"
    assert receipt["gnss"]["motion_2016_to_2018"]["tiles"] <= receipt["gnss"]["tiles_beside_a_station"]["tiles"]


def test_receipts_record_no_credentials_or_local_paths() -> None:
    names = ("attribution.json", "tiles.json", "gnss.json", "tiles_provenance.json")
    text = "".join((RECEIPT / n).read_text() for n in names)
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz", "token=", "/home/", "/root/", "/tmp/"):
        assert marker not in text, marker


def test_the_documented_findings_hold_in_the_receipt(receipt: dict) -> None:
    """The claims docs/sources/dem_lidar_comparison.md makes from this receipt, as bounds."""
    tiles, cells = receipt["pairs"]["tiles"], receipt["pairs"]["cells"]
    # Mixed under the fixed rule; about three quarters of the tile variance is 2016's.
    assert receipt["verdict"]["label"] == receipt["verdict_on_shared_cells"]["label"] == "mixed"
    assert 0.15 <= tiles["ci95"]["share_2018"][0] <= tiles["share_2018"] <= tiles["ci95"]["share_2018"][1] <= 0.3
    assert 1 - cells["share_2018"] >= 0.7 and tiles["survey_std_m"]["2016"] > 1.5 * tiles["survey_std_m"]["2018"]
    # The two differences move together: the opposite of ground motion.
    assert tiles["ci95"]["spearman"][0] > 0.25
    g = receipt["gnss"]["motion_2016_to_2018"]
    assert g["tiles"] >= 1000 and g["share_still"] >= 0.95 and g["median_abs_change_m"] <= 0.005
    assert abs(g["spearman_2016_minus_2018_vs_minus_change"]) <= 0.15
    assert abs(receipt["gnss"]["motion_2018_to_d24"]["spearman_d24_minus_2018_vs_change"]) <= 0.15
    # At the checkpoints the 2016 - 2018 pattern is 2016's error, and D24 - 2018's is 2018's.
    rho = receipt["checkpoints"]["spearman"]
    assert receipt["checkpoints"]["in_counted_tiles"] >= 80
    assert rho["tile_2016_minus_2018_vs_2016_minus_checkpoint"] >= 0.5 >= 0.2 >= rho["tile_2016_minus_2018_vs_checkpoint_minus_2018"]
    assert rho["tile_d24_minus_2018_vs_checkpoint_minus_2018"] >= 0.5 and abs(rho["tile_d24_minus_2018_vs_d24_minus_checkpoint"]) <= 0.2
    # D24 - 2018 is flatter than 2016 - 2018 at every distance; 2016 - D24 is not.
    k1, k2, k3 = mod.KEYS
    for a, b, c in zip(*(receipt["spread"][k]["offset_by_distance"] for k in mod.KEYS)):
        assert b["median_abs_diff_m"] < a["median_abs_diff_m"] and c["median_abs_diff_m"] >= 0.9 * a["median_abs_diff_m"]
    # D24's own structure: a step at its part 4/6 seam and a north-south tilt the 2016 - 2018 difference lacks.
    seam = receipt["d24_seam"]
    assert abs(seam[k2]["east_minus_west_m"]) >= 0.02 and abs(seam[k3]["east_minus_west_m"]) >= 0.02
    assert abs(seam[k1]["east_minus_west_m"]) <= 0.01
    surf = receipt["surfaces"]
    assert surf[k2]["plane"]["north_m_per_100km"] >= 0.1 and surf[k3]["plane"]["north_m_per_100km"] <= -0.1
    assert abs(surf[k1]["plane"]["north_m_per_100km"]) <= 0.01 and surf[k1]["plane"]["share_of_variance"] <= 0.1
    # The weak geoid-change correlation is 2016's; distance from the 2016 base stations stays unrelated.
    assert surf[k1]["geoid18_minus_geoid12b"]["spearman"] <= -0.2 and surf[k3]["geoid18_minus_geoid12b"]["spearman"] <= -0.2
    assert abs(surf[k2]["geoid18_minus_geoid12b"]["spearman"]) <= 0.05
    assert all(abs(surf[k]["nearest_cors"]["spearman_abs_departure"]) <= 0.1 for k in mod.KEYS)
    # Ground above 300 m reads higher in 2016 - 2018 and 2016 - D24; D24 - 2018 hardly moves with height.
    bands = receipt["height_bands"]
    d24 = [b[k2] for b in bands]
    assert max(d24) - min(d24) <= 0.03
    low = [b for b in bands if float(b["band_m"].split("-")[-1]) <= 300]
    high = [b for b in bands if float(b["band_m"].split("-")[0] or 0) >= 300]
    assert len(high) == 2 and min(b[k3] for b in high) > max(b[k3] for b in low)
