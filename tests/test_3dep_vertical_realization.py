"""3DEP geoid realizations: statement parsing, sampling helpers, and the receipt."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_3dep_vertical_realization.py"
RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "3dep_vertical_realization_2026-12-15"


def _load():
    spec = importlib.util.spec_from_file_location("check_3dep_vertical_realization", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()

# Statements as they appear in the surveys' own records.
VENDOR_XML = """<metadata><idinfo><descript><abstract>... a horizontal projection/datum of NAD83 (2011),
Puerto Rico and Virgin Islands, meters and vertical datum of PRVD02 (GEOID12B), meters. Lidar ...</abstract>
<lidar><ldrinfo><ldrgeoid>National Geodetic Survey (NGS) Geoid12B</ldrgeoid></ldrinfo></lidar></descript></idinfo>
<spref><vertdef><altsys><altdatum>Puerto Rico Vertical Datum of 2002, Geoid 12B</altdatum></altsys></vertdef></spref></metadata>"""
LPC_REPORT = 'COMPD_CS["NAD83(2011) / UTM zone 19N + PRVD02 height - Geoid18 (Meters)", VERT_CS["PRVD02 height - Geoid18 (Meters)", VERT_DATUM["Puerto Rico Vertical Datum of 2002",2005]]'


@pytest.mark.parametrize("text, geoid", [
    ("Puerto Rico Vertical Datum of 2002, Geoid 12B", "GEOID12B"),
    ("National Geodetic Survey (NGS) Geoid12B", "GEOID12B"),
    ("vertical datum of PRVD02 (GEOID12B)", "GEOID12B"),
    ("PRVD02 height - Geoid18 (Meters)", "GEOID18"),
    ("realized with the GEOID18 geoid model", "GEOID18"),
    ("referenced to the North American Vertical Datum of 1988 (NAVD88)", None),
    (None, None),
])
def test_normalize_geoid(text, geoid) -> None:
    assert mod.normalize_geoid(text) == geoid


@pytest.mark.parametrize("text, datum", [
    ("Puerto Rico Vertical Datum of 2002, Geoid 12B", "PRVD02"),
    ("PRVD02 height - Geoid18 (Meters)", "PRVD02"),
    ("VIVD09 height - Geoid18 (Meters)", "VIVD09"),
    ("referenced to the North American Vertical Datum of 1988 (NAVD88)", "NAVD88"),
    ("Mean High Water", None),
])
def test_datum_of(text, datum) -> None:
    assert mod.datum_of(text) == datum


def test_fgdc_vertical_reads_altdatum_lidar_geoid_and_sentence() -> None:
    v = mod.fgdc_vertical(VENDOR_XML)
    assert v == {
        "altdatum": "Puerto Rico Vertical Datum of 2002, Geoid 12B",
        "geoid_element": "National Geodetic Survey (NGS) Geoid12B",
        "datum_sentence": "vertical datum of PRVD02 (GEOID12B)",
    }


def test_lpc_vert_cs() -> None:
    assert mod.lpc_vert_cs(LPC_REPORT) == "PRVD02 height - Geoid18 (Meters)"
    assert mod.lpc_vert_cs("no crs here") is None


def test_parse_campaigns_from_the_vendor_lineage() -> None:
    text = ("The lidar data were acquired over two different acquisition campaigns. The first campaign occurred from "
            "January 26, 2016 through May 15, 2016 and acquired two thousand ... The second campaign occurred from\n"
            "December 8, 2016 through March 16, 2017 and acquired ...")
    assert mod.parse_campaigns(text) == [{"start": "2016-01-26", "end": "2016-05-15"},
                                         {"start": "2016-12-08", "end": "2017-03-16"}]
    assert mod.parse_campaigns("no campaign here") == []


def test_2016_collection_receipt() -> None:
    stated = json.loads((REPO_ROOT / "evidence" / "dem_sources" / "3dep_vertical_realization_2026-11-30"
                         / "geoid_statements_2016.json").read_text())
    usgs = stated["usgs_deliverables"]
    assert (usgs["vertical_datums"], usgs["geoid_models"]) == (["PRVD02"], ["GEOID12B"])
    assert len(usgs["files"]) == 4 and all(f["etag"] for f in usgs["files"])
    assert usgs["campaigns"] == [{"start": "2016-01-26", "end": "2016-05-15"}, {"start": "2016-12-08", "end": "2017-03-16"}]
    noaa = stated["noaa_bulk_point_cloud"]
    assert (noaa["vertical_datum"], noaa["geoid_model"]) == ("PRVD02", "GEOID18")  # NOAA's re-referenced copy
    assert stated["differences_report_2016_2018"]["etag"]


def test_bilinear_corners_and_centre() -> None:
    w = np.array([[0.0, 1.0], [2.0, 3.0]])
    assert mod.bilinear(w, 0.0, 0.0) == 0.0 and mod.bilinear(w, 1.0, 1.0) == 3.0
    assert mod.bilinear(w, 0.5, 0.5) == pytest.approx(1.5)


def test_fractional_pixel_inverts_the_transform() -> None:
    # North-up 2 m grid: (103, 195) is 1.5 columns and 2.5 rows from the corner.
    assert mod.fractional_pixel((2.0, 0.0, 100.0, 0.0, -2.0, 200.0), 103.0, 195.0) == pytest.approx((2.5, 1.5))
    # A rotated grid: the forward transform of the result gives the point back.
    a, b, c, d, e, f = 1.0, 0.5, 10.0, 0.3, -1.0, 50.0
    row, col = mod.fractional_pixel((a, b, c, d, e, f), 13.7, 44.2)
    assert (c + a * col + b * row, f + d * col + e * row) == pytest.approx((13.7, 44.2))


def _plane_raster(nodata_cell: tuple[int, int] | None = None):
    """A 1 m, 12 x 12 raster of the plane z = 0.1 x + 0.05 y (pixel centres), with optional nodata."""
    rasterio = pytest.importorskip("rasterio")
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    transform = from_origin(1000.0, 2000.0, 1.0, 1.0)
    rows, cols = np.mgrid[0:12, 0:12]
    xs, ys = 1000.0 + cols + 0.5, 2000.0 - rows - 0.5
    z = (0.1 * xs + 0.05 * ys).astype("float64")
    if nodata_cell:
        z[nodata_cell] = -9999.0
    mem = MemoryFile()
    with mem.open(driver="GTiff", width=12, height=12, count=1, dtype="float64", crs="EPSG:6566",
                  transform=transform, nodata=-9999.0) as dst:
        dst.write(z, 1)
    assert rasterio  # imported for the MemoryFile above
    return mem.open()


def test_sample_raster_interpolates_at_the_point() -> None:
    # Bilinear interpolation is exact on a plane, so the value at any point inside the pixel-centre lattice is
    # the plane's. The defective version returned the mean of the four cells around the containing pixel's
    # top-left corner, i.e. the plane at that corner: 0.1 * 1003 + 0.05 * 1996 = 200.1 here, not 200.17.
    with _plane_raster() as src:
        for x, y in ((1003.7, 1995.6), (1005.2, 1990.9), (1001.5, 1998.5), (1010.49, 1989.51)):
            assert mod.sample_raster(src, x, y) == pytest.approx(0.1 * x + 0.05 * y, abs=1e-9), (x, y)


def test_sample_raster_returns_none_outside_or_next_to_nodata() -> None:
    with _plane_raster(nodata_cell=(4, 3)) as src:
        assert mod.sample_raster(src, 999.0, 1995.0) is None and mod.sample_raster(src, 1005.0, 2000.5) is None
        assert mod.sample_raster(src, 1003.4, 1995.4) is None  # pixel (4, 3) is one of the four centres around it
        assert mod.sample_raster(src, 1007.2, 1991.2) == pytest.approx(0.1 * 1007.2 + 0.05 * 1991.2)


def test_tnm_answers_without_their_items_are_not_read_as_empty() -> None:
    # Seen 2026-12-15: HTTP 200 with an error object and no items, alternating with good answers.
    assert mod.tnm_answer_items({"error": "Expecting value: line 1 column 1 (char 0)", "showToast": True}) is None
    assert mod.tnm_answer_items({"errors": [], "items": [{"downloadURL": "a.tif"}], "total": 2}) is None  # cut short
    assert mod.tnm_answer_items([]) is None
    good = {"errors": [], "filteredOut": 0, "items": [{"downloadURL": "a.tif"}], "messages": [], "total": 1}
    assert mod.tnm_answer_items(good) == [{"downloadURL": "a.tif"}]
    assert mod.tnm_answer_items({"items": [], "total": 0}) == []


def test_tnm_items_asks_again_and_then_raises(monkeypatch) -> None:
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    answers = iter([b'{"error": "x"}', b"<html>", b'{"items": [{"downloadURL": "t.tif"}], "total": 1}'])
    monkeypatch.setattr(mod, "get", lambda url: next(answers))
    assert mod.tnm_items({"bbox": "0,0,1,1"}) == [{"downloadURL": "t.tif"}]
    monkeypatch.setattr(mod, "get", lambda url: b'{"error": "x"}')
    with pytest.raises(RuntimeError, match="no complete answer in 3 tries"):
        mod.tnm_items({"bbox": "0,0,1,1"}, attempts=3)


def _fake_tnm(answers):
    """A fake ``get`` for the TNM API: the next answer each call (an exception is raised), and the queries asked."""
    import urllib.parse

    seq, asked = iter(answers), []

    def fake(url: str) -> bytes:
        asked.append(dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query)))
        a = next(seq)
        if isinstance(a, Exception):
            raise a
        return a if isinstance(a, bytes) else json.dumps(a).encode()

    return fake, asked


def test_tnm_listing_pages_to_the_total_and_drops_a_repeat(monkeypatch) -> None:
    # Seen 2026-12-20 for vector D's 2018 query: total 489, 488 items on the first page, and at offset 488 one item
    # the first page already held. The API counts the repeat in its total.
    items = [{"downloadURL": f"t{i}.tif"} for i in range(4)]
    fake, asked = _fake_tnm([{"items": items, "total": 5}, {"items": [items[1]], "total": 5}])
    monkeypatch.setattr(mod, "get", fake)
    got, info = mod.tnm_listing({"datasets": "d", "bbox": "0,0,1,1"}, answers=1)
    assert got == items
    assert info == {"answers": [{"total": 5, "rows": 5, "unique": 4}], "duplicates": ["t1.tif"], "answers_differed": False}
    assert [(q["offset"], q["max"], q["datasets"]) for q in asked] == [("0", "1000", "d"), ("4", "1000", "d")]


def test_tnm_page_asks_again_for_an_incomplete_page_and_then_raises(monkeypatch) -> None:
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    good = {"items": [{"downloadURL": "a.tif"}], "total": 3}
    fake, asked = _fake_tnm([OSError("HTTP Error 504: Gateway Time-out"), {"error": "x", "showToast": True}, [],
                             {"items": [], "total": 3},           # empty while offset 0 is below the total
                             {"items": [{"downloadURL": "a.tif"}], "total": True}, good])
    monkeypatch.setattr(mod, "get", fake)
    assert mod.tnm_page({"datasets": "d"}, 0) == ([{"downloadURL": "a.tif"}], 3) and len(asked) == 6
    fake, _ = _fake_tnm([{"items": [], "total": 3}, {"items": [], "total": 0}])
    monkeypatch.setattr(mod, "get", fake)
    assert mod.tnm_page({}, 3) == ([], 3) and mod.tnm_page({}, 0) == ([], 0)   # an empty page at the total is complete
    monkeypatch.setattr(mod, "get", lambda url: b'{"error": "x"}')
    with pytest.raises(RuntimeError, match="no complete page in 2 tries"):
        mod.tnm_page({}, 0, attempts=2)


def test_tnm_listing_takes_the_union_of_its_answers(monkeypatch) -> None:
    a, b = {"downloadURL": "a.tif", "n": 1}, {"downloadURL": "b.tif"}
    fake, _ = _fake_tnm([{"items": [a, b], "total": 2}, {"items": [{"downloadURL": "a.tif", "n": 2}], "total": 1},
                         {"items": [b, a], "total": 2}])
    monkeypatch.setattr(mod, "get", fake)
    got, info = mod.tnm_listing({}, answers=3)
    assert got == [a, b]                       # ordered by URL, the first copy of each kept
    assert info["answers"] == [{"total": 2, "rows": 2, "unique": 2}, {"total": 1, "rows": 1, "unique": 1},
                               {"total": 2, "rows": 2, "unique": 2}]
    assert info["answers_differed"] and info["duplicates"] == []


def test_tnm_lookups_take_the_union_of_their_answers(monkeypatch) -> None:
    answers = iter([(["t1"], ["d1"]), (["t1", "t2"], ["d1"]), (["t1"], ["d1"])])
    monkeypatch.setattr(mod, "_tnm_tiles", lambda lon, lat: next(answers))
    assert mod.tnm_tiles_union(-66.0, 18.0, answers=3) == (["t1", "t2"], ["d1"], True)
    monkeypatch.setattr(mod, "_tnm_tiles", lambda lon, lat: (["t1"], []))
    assert mod.tnm_tiles_union(-66.0, 18.0) == (["t1"], [], False)


def test_summarize_skips_missing_values() -> None:
    s = mod.summarize([0.01, -0.01, 0.03, None, float("nan")])
    assert s["samples"] == 3 and s["median_m"] == 0.01 and s["mean_m"] == 0.01
    assert mod.summarize([]) == {"samples": 0}


def test_update_config_writes_each_parts_geoid() -> None:
    cfg = {"sites": [{"site_id": "s", "lidar_2018": [{"project": "PR_PRVI_F_2018"}], "lidar_d24": {"project": "PR_PuertoRicoUSVI_D24"}}]}
    stated = {"generated": "2026-11-26", "surveys": {
        "2018": {"blocks": [{"project": "PR_PRVI_F_2018", "vertical_datums": ["PRVD02"], "geoid_models": ["GEOID12B"],
                             "files": [{"url": "u", **mod.fgdc_vertical(VENDOR_XML)}]}]},
        "d24": {"parts": [{"part": "PR_PuertoRicoUSVI_1_D24", "vert_cs": "PRVD02 height - Geoid18 (Meters)",
                           "vertical_datums": ["PRVD02"], "geoid_models": ["GEOID18"]}]}}}
    out = mod.update_config(cfg, stated)
    part, d24 = out["sites"][0]["lidar_2018"][0], out["sites"][0]["lidar_d24"]
    assert (part["stated_geoid"], part["project_vertical_datum"]) == ("GEOID12B", "PRVD02")
    assert part["project_datum_text"] == "vertical datum of PRVD02 (GEOID12B)"
    assert (d24["stated_geoid"], d24["project_vertical_datum"]) == ("GEOID18", "PRVD02")


def test_update_config_refuses_a_block_with_two_geoids() -> None:
    cfg = {"sites": [{"site_id": "s", "lidar_2018": [{"project": "B"}], "lidar_d24": {"project": "D"}}]}
    stated = {"generated": "x", "surveys": {
        "2018": {"blocks": [{"project": "B", "vertical_datums": ["PRVD02"], "geoid_models": ["GEOID12B", "GEOID18"], "files": [{"url": "u", "datum_sentence": "s", "altdatum": "a"}]}]},
        "d24": {"parts": [{"vert_cs": "PRVD02 height - Geoid18 (Meters)", "vertical_datums": ["PRVD02"], "geoid_models": ["GEOID18"]}]}}}
    with pytest.raises(RuntimeError):
        mod.update_config(cfg, stated)


@pytest.fixture(scope="module")
def checkpoints() -> dict:
    return json.loads((RECEIPT / "checkpoints.json").read_text())


def test_checkpoint_summary_matches_its_points(checkpoints: dict) -> None:
    pts = [p for p in checkpoints["points"] if None not in (p["dem_2018_m"], p["dem_d24_m"], p["geoid12b_minus_geoid18_m"])]
    s = checkpoints["summary"]
    assert s["points_with_both_surveys"] == len(pts) > 50
    d24 = np.array([p["dem_d24_m"] - p["checkpoint_prvd02_m"] for p in pts])
    assert s["d24_minus_checkpoint"]["median_m"] == pytest.approx(float(np.median(d24)), abs=1e-3)
    on18 = np.array([p["dem_2018_m"] + p["geoid12b_minus_geoid18_m"] - p["checkpoint_prvd02_m"] for p in pts])
    assert s["dem_2018_minus_checkpoint_on_geoid18"]["median_m"] == pytest.approx(float(np.median(on18)), abs=1e-3)
    assert all(p["checkpoint_geoid"].upper() == "GEOID18" for p in checkpoints["points"])


def test_d24_meets_its_own_checkpoints(checkpoints: dict) -> None:
    # USGS reports NVA RMSEz 4.50 cm for D24 at these points; sampled at the points, the DEM gives 4.4 cm.
    s = checkpoints["summary"]["d24_minus_checkpoint"]
    assert abs(s["median_m"]) < 0.02 and abs(s["rmse_m"] - 0.045) <= 0.005


def test_receipt_records_its_sampling_and_lookups(checkpoints: dict) -> None:
    assert checkpoints["dem_sampling"] == f"DEM and geoid grids: {mod.DEM_SAMPLING}"
    lookups = checkpoints["tnm_lookups"]
    assert lookups["answers_per_lookup"] == mod.TNM_ANSWERS == 3
    assert set(lookups["points_where_answers_differed"]) <= {p["id"] for p in checkpoints["points"]}
    assert all(p["tiles_2018"] >= 1 and p["tiles_d24"] >= 1 for p in checkpoints["points"])


def test_receipts_record_no_credentials(checkpoints: dict) -> None:
    text = json.dumps(checkpoints) + (RECEIPT / "geoid_statements.json").read_text()
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz"):
        assert marker not in text
