"""2016 vs 2018 lidar on open ground: grid, masks, geoid basis, catalog policy, and the receipt."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "compare_lidar_2016_2018.py"
NGS_SCRIPT = REPO_ROOT / "scripts" / "check_3dep_ngs_benchmarks.py"
CONFIG = REPO_ROOT / "data_sources" / "elevation" / "lidar_comparison_tiles.json"
CATALOG = REPO_ROOT / "data_sources" / "elevation" / "dem_platform_catalog.yml"
RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_vs_2018_2026-12-15"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load(SCRIPT, "compare_lidar_2016_2018")


# -- grid and masks --------------------------------------------------------------------

def test_core_window_is_centred_on_the_grid() -> None:
    w = mod.core_window((1.0, 0.0, 719994.0, 0.0, -1.0, 2050006.0), 10012, 10012, 724924.17, 2043510.74)
    assert (w["col_off"], w["row_off"], w["moved_px"]) == (3430, 4995, [0, 0])
    left, bottom, right, top = w["bounds"]
    assert (right - left, top - bottom) == (3000.0, 3000.0)
    assert left <= 724924.17 <= right and bottom <= 2043510.74 <= top
    assert w["transform"] == [1.0, 0.0, left, 0.0, -1.0, top]


def test_core_window_moves_inside_the_grid_near_an_edge() -> None:
    w = mod.core_window((1.0, 0.0, 0.0, 0.0, -1.0, 10000.0), 10000, 10000, 9900.0, 9900.0)
    assert (w["col_off"], w["row_off"]) == (7000, 0)
    assert w["moved_px"] == [7000 - 8400, 0 - (-1400)]
    with pytest.raises(ValueError):
        mod.core_window((1.0, 0.0, 0.0, 0.0, -1.0, 0.0), 2000, 2000, 0.0, 0.0)


@pytest.mark.parametrize("lon, lat, tile", [
    (-66.87, 18.47, "N18W069"), (-65.785, 18.295, "N18W066"), (-66.9, 17.97, "N15W069"), (-67.13, 18.2, "N18W069"),
])
def test_worldcover_tiles(lon, lat, tile) -> None:
    assert mod.worldcover_tile(lon, lat) == tile


def test_horn_slope_matches_the_benchmark_script() -> None:
    ngs = _load(NGS_SCRIPT, "check_3dep_ngs_benchmarks")
    rng = np.random.default_rng(7)
    z = rng.normal(0.0, 1.0, (6, 7))
    s = mod.horn_slope(z)
    assert np.isnan(s[0]).all() and np.isnan(s[:, -1]).all()
    for r in range(1, 5):
        for c in range(1, 6):
            assert s[r, c] == pytest.approx(ngs.slope_deg(z[r - 1:r + 2, c - 1:c + 2]), abs=0.006)
    ramp = np.tile(np.arange(5.0), (5, 1)) * np.tan(np.radians(1.5))
    assert np.nanmax(np.abs(mod.horn_slope(ramp) - 1.5)) < 1e-9
    hole = ramp.copy()
    hole[2, 2] = np.nan
    holed = mod.horn_slope(hole)
    ring = np.ones((3, 3), bool)
    ring[1, 1] = False  # Horn's kernel does not use the centre pixel
    assert np.isnan(holed[1:4, 1:4][ring]).all() and holed[2, 2] == pytest.approx(1.5)


def test_erode_matches_a_brute_force_square() -> None:
    rng = np.random.default_rng(3)
    m = rng.random((30, 40)) > 0.1
    r = 2
    pad = np.pad(m, r, constant_values=False)
    brute = np.array([[pad[i:i + 2 * r + 1, j:j + 2 * r + 1].all() for j in range(40)] for i in range(30)])
    assert (mod.erode(m, r) == brute).all()
    assert (mod.erode(m, 0) == m).all()


def test_class_mask_keeps_only_pixels_10_m_inside_open_classes() -> None:
    cover = np.full((60, 60), 30, dtype="uint8")
    cover[:, 40:] = 10  # tree cover on the right
    cover[5, 5] = 50    # one built-up pixel
    m = mod.class_mask(cover, mod.OPEN_CLASSES)
    assert not m[:10].any() and not m[:, :10].any()   # array edge and the built-up pixel
    assert m[30, 29] and not m[30, 30]                # 10 px from tree cover at column 40
    assert m[20:50, 16:30].all()


def test_lattice_interpolation_is_exact_for_a_plane() -> None:
    idx = mod.lattice(301, 100)
    assert list(idx) == [0, 100, 200, 300]
    idx = mod.lattice(250, 100)
    assert list(idx) == [0, 100, 200, 249]
    plane = 0.002 * idx[:, None] - 0.001 * idx[None, :] + 0.5
    full = mod.interp_lattice(plane, idx, idx, 250, 250)
    rows, cols = np.mgrid[0:250, 0:250]
    assert np.allclose(full, 0.002 * rows - 0.001 * cols + 0.5)


def test_stats_reports_share_beyond_half_a_metre() -> None:
    s = mod.stats(np.array([0.1, -0.2, 0.6, -0.7, np.nan]))
    assert s["samples"] == 4 and s["beyond_0.5m_percent"] == 50.0
    assert mod.stats(np.array([np.nan])) == {"samples": 0}


def test_first_owner_names_the_tile_first_valid_takes() -> None:
    a = np.array([[1.0, np.nan], [np.nan, np.nan]])
    b = np.array([[5.0, 6.0], [np.nan, 7.0]])
    owner = mod.first_owner([a, b])
    assert owner.tolist() == [[0, 1], [-1, 1]]
    z = mod._first_valid([a, b])
    stacked = np.stack([a, b])
    for (r, c), i in np.ndenumerate(owner):
        assert np.isnan(z[r, c]) if i < 0 else z[r, c] == stacked[i, r, c]


def test_tile_breakdown_separates_a_one_tile_shift() -> None:
    owner = np.repeat(np.array([[0, 0, 1, 1, 2]]), 4, axis=0)
    mask = np.ones(owner.shape, bool)
    mask[:, 4] = False                      # tile 2 has no flat land
    diffs = {"dem_2016_minus_2018": np.where(owner == 1, -0.30, -0.05), "d24_minus_2018_on_geoid18": np.full(owner.shape, -0.06)}
    t = mod.tile_breakdown(owner, mask, diffs, ["a.tif", "b.tif", "c.tif"], min_px=8)
    assert [x["pixels"] for x in t["tiles"]] == [8, 8, 0]
    assert t["tiles"][2]["dem_2016_minus_2018_median_m"] is None
    assert t["tiles_counted"] == 2
    assert t["dem_2016_minus_2018_range_m"] == [-0.3, -0.05] and t["d24_minus_2018_on_geoid18_range_m"] == [-0.06, -0.06]
    assert mod.tile_breakdown(owner, mask, diffs, ["a", "b", "c"], min_px=9)["dem_2016_minus_2018_range_m"] is None


def test_tile_breakdown_separates_location_from_land_cover() -> None:
    owner = np.repeat(np.array([[0, 0, 0, 0, 1, 1, 1, 1]]), 5, axis=0)
    built = np.zeros(owner.shape, bool)
    built[:, [2, 3, 7]] = True              # built-up mostly in tile 0
    open_ = ~built
    d1618 = np.where(owner == 0, -0.02, -0.10)  # the level follows the tile, not the class
    diffs = {"dem_2016_minus_2018": d1618, "d24_minus_2018_on_geoid18": np.zeros(owner.shape)}
    t = mod.tile_breakdown(owner, open_ | built, diffs, ["a", "b"], pair={"open_flat": open_, "built_up_flat": built},
                           min_px=1, class_min_px=5)
    assert [(x["open_flat_px"], x["built_up_flat_px"]) for x in t["tiles"]] == [(10, 10), (15, 5)]
    assert [x["class_gap_m"] for x in t["tiles"]] == [0.0, 0.0]
    assert t["class_gap"] == {"classes": ["open_flat", "built_up_flat"], "of": "dem_2016_minus_2018",
                              "class_min_px": 5, "tiles": 2, "median_m": 0.0}
    site_gap = np.median(d1618[built]) - np.median(d1618[open_])
    assert site_gap > 0.03                  # yet site-wide, built-up reads higher than open
    few = mod.tile_breakdown(owner, open_ | built, diffs, ["a", "b"], pair={"open_flat": open_, "built_up_flat": built},
                             min_px=1, class_min_px=6)
    assert [x["class_gap_m"] for x in few["tiles"]] == [0.0, None] and few["class_gap"]["tiles"] == 1


def test_nearby_checkpoints_uses_distance_and_skips_points_without_2016() -> None:
    pts = [
        {"id": "a", "lon": -66.0, "lat": 18.0, "dem_2016_m": 1.0, "dem_2016_minus_2018_m": -0.1,
         "dem_2016_minus_checkpoint_on_geoid18_m": 0.0, "dem_2018_minus_checkpoint_on_geoid18_m": 0.1},
        {"id": "b", "lon": -66.0, "lat": 18.13, "dem_2016_m": 1.0, "dem_2016_minus_2018_m": -0.3,
         "dem_2016_minus_checkpoint_on_geoid18_m": -0.2, "dem_2018_minus_checkpoint_on_geoid18_m": 0.1},  # 14.4 km north
        {"id": "c", "lon": -66.15, "lat": 18.0, "dem_2016_m": 1.0, "dem_2016_minus_2018_m": 9.0,
         "dem_2016_minus_checkpoint_on_geoid18_m": 9.0, "dem_2018_minus_checkpoint_on_geoid18_m": 9.0},   # 15.9 km west
        {"id": "d", "lon": -66.0, "lat": 18.0, "dem_2016_m": None},
    ]
    n = mod.nearby_checkpoints(pts, -66.0, 18.0)
    assert n["ids"] == ["a", "b"] and n["points"] == 2 and n["radius_km"] == 15.0
    assert n["dem_2016_minus_2018_median_m"] == -0.2 and n["dem_2018_minus_checkpoint_on_geoid18_median_m"] == 0.1
    assert mod.nearby_checkpoints(pts, 0.0, 0.0)["dem_2016_minus_2018_median_m"] is None


def test_checkpoint_differences_put_both_older_surveys_on_geoid18() -> None:
    p = {"checkpoint_prvd02_m": 10.0, "dem_2018_m": 10.05, "geoid12b_minus_geoid18_m": 0.02}
    d = mod.checkpoint_differences(p, 10.2)
    assert d == {"dem_2016_m": 10.2, "dem_2016_minus_2018_m": 0.15,
                 "dem_2016_minus_checkpoint_on_geoid18_m": 0.22, "dem_2018_minus_checkpoint_on_geoid18_m": 0.07}
    assert mod.checkpoint_differences(p, None)["dem_2016_minus_2018_m"] is None
    assert mod.checkpoint_differences(p, 10.2004) == d  # differences follow from the recorded (rounded) height


# -- config and catalog ------------------------------------------------------------------

@pytest.fixture(scope="module")
def config() -> dict:
    return json.loads(CONFIG.read_text())


def test_every_site_core_has_its_2016_tiles(config: dict) -> None:
    assert config["lidar_2016_datum_source"].startswith(
        "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/metadata/PR_PuertoRico_2015/")
    for site in config["sites"]:
        core = site["core_2016_vs_2018"]
        assert core["crs"] == mod.CORE_CRS[site["utm_zone"]] and core["size_px"] == mod.CORE_PX
        assert core["grid_of"] == site["lidar_2018"][0]["url"]
        assert 0 <= core["col_off"] and 0 <= core["row_off"]
        assert site["lidar_2016"], site["site_id"]
        for part in site["lidar_2016"]:
            assert f"/OPR/Projects/{mod.PROJECT_2016}/" in part["url"] and part["url"].endswith(".tif")
            assert part["head"]["content_length"] == part["size_bytes"] and part["head"]["etag"]
            assert (part["project"], part["stated_geoid"], part["project_vertical_datum"]) == (
                mod.PROJECT_2016, "GEOID12B", "PRVD02")


@pytest.fixture(scope="module")
def products() -> dict:
    return {p["source_id"]: p for p in json.loads(CATALOG.read_text(encoding="utf-8"))["products"]}


def test_2016_dem_is_a_separate_epoch_of_the_2018_group(products: dict) -> None:
    from source_adapters.dem_platform.policy import evaluate_platform_mix, independent

    events = json.loads(CATALOG.read_text(encoding="utf-8"))["events"]
    p16, p18 = products[mod.PRODUCT_2016], products[mod.PRODUCT_2018]
    assert (p16["surface_model"], p16["vertical_datum"], p16["geoid_model"]) == ("bare_earth", "PRVD02", "GEOID12B")
    r = evaluate_platform_mix([p16, p18], events)
    assert r.merge_policy == "same_group_separate_layers" and r.separated_by == ("acquisition_window",)
    assert "Hurricane Maria (2017-09-20) falls between them" in r.notes[0]
    assert independent(p16, p18)
    assert not independent(p16, products["pr_commonwealth_lidar_2016"])  # same point cloud


# -- receipt -------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def receipt() -> dict:
    return json.loads((RECEIPT / "comparison.json").read_text())


def test_receipt_covers_every_site(receipt: dict, config: dict) -> None:
    assert [s["site_id"] for s in receipt["sites"]] == [s["site_id"] for s in config["sites"]]
    for name in mod.CLASSES:
        block = receipt["pooled"][name]
        assert block["pixels"] == sum(s["results"][name]["pixels"] for s in receipt["sites"]), name
        for key in mod.DIFFERENCES:
            assert block[key].get("samples", 0) == block["pixels"], (name, key)
            assert block[f"{key}_site_medians"] == [
                s["results"][name][key]["median_m"] for s in receipt["sites"] if s["results"][name]["pixels"]]


def test_tile_breakdown_covers_open_and_built_up_flat_ground(receipt: dict, config: dict) -> None:
    parts = {s["site_id"]: [p["url"].rsplit("/", 1)[-1] for p in s["lidar_2016"]] for s in config["sites"]}
    for s in receipt["sites"]:
        t = s["by_2016_tile"]
        assert [x["tile"] for x in t["tiles"]] == parts[s["site_id"]]
        stable = s["results"]["open_flat"]["pixels"] + s["results"]["built_up_flat"]["pixels"]
        assert sum(x["pixels"] for x in t["tiles"]) == stable, s["site_id"]
        assert t["tiles_counted"] == sum(x["pixels"] >= t["min_px"] for x in t["tiles"])
        for x in t["tiles"]:
            assert x["open_flat_px"] + x["built_up_flat_px"] == x["pixels"]
            both = min(x["open_flat_px"], x["built_up_flat_px"]) >= t["class_gap"]["class_min_px"]
            assert x["class_gap_m"] == (round(x["built_up_flat_median_m"] - x["open_flat_median_m"], 3) if both else None)
        gaps = [x["class_gap_m"] for x in t["tiles"] if x["class_gap_m"] is not None]
        assert t["class_gap"]["tiles"] == len(gaps)
        assert t["class_gap"]["median_m"] == (round(float(np.median(gaps)), 3) if gaps else None)
    assert receipt["pooled"]["by_2016_tile"] == json.loads(json.dumps(mod.pooled_tiles(receipt["sites"])))


def test_receipt_policy_is_the_catalog_policy(receipt: dict) -> None:
    assert receipt["merge_policy"] == json.loads(json.dumps(mod.merge_policy()))


def test_nearby_checkpoints_match_the_receipt_points(receipt: dict, config: dict) -> None:
    centres = {s["site_id"]: s["centre_lon_lat"] for s in config["sites"]}
    for s in receipt["sites"]:
        assert s["checkpoints_nearby"] == json.loads(json.dumps(
            mod.nearby_checkpoints(receipt["checkpoints"]["points"], *centres[s["site_id"]])))


def test_checkpoint_summary_matches_its_points(receipt: dict) -> None:
    cp = receipt["checkpoints"]
    assert cp["summary"] == json.loads(json.dumps(mod.checkpoint_summary(cp["points"])))
    for p in cp["points"]:
        expect = mod.checkpoint_differences(p, p["dem_2016_m"])
        assert {k: p[k] for k in expect} == expect, p["id"]


def test_checkpoints_record_their_sampling_and_lookups(receipt: dict) -> None:
    cp = receipt["checkpoints"]
    assert cp["source"] == "evidence/dem_sources/3dep_vertical_realization_2026-12-15/checkpoints.json"
    assert cp["dem_sampling"] == mod.DEM_SAMPLING
    lookups = cp["tnm_lookups"]
    assert lookups["answers_per_lookup"] == mod.TNM_ANSWERS >= 2
    assert set(lookups["points_where_answers_differed"]) <= {p["id"] for p in cp["points"]}
    assert all(p["tiles_2016"] >= 1 for p in cp["points"] if p["dem_2016_m"] is not None)


def test_every_tile_was_read_as_registered(receipt: dict, config: dict) -> None:
    prov = json.loads((RECEIPT / "tiles_provenance.json").read_text())
    for site in config["sites"]:
        rows = prov[site["site_id"]]
        got = {r["url"] for r in rows if r["survey"] == "2016"}
        assert got == {p["url"] for p in site["lidar_2016"]}
        for r in rows:
            if r["survey"] == "2016":
                assert len(r["sha256"]) == 64 and r["bytes"] > 0
            if r["survey"] in ("2016", "2018", "d24"):
                assert r["etag_matches_config"], r["url"]


def test_receipts_record_no_credentials() -> None:
    text = (RECEIPT / "comparison.json").read_text() + (RECEIPT / "tiles_provenance.json").read_text()
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz"):
        assert marker not in text
