"""What in 2016's vertical control makes its place pattern (vector F): record parsers, sampling, the
rules fixed before the run, and the receipt. No network."""

from __future__ import annotations

import importlib.util
import io
import json
import struct
import zipfile
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_lidar_2016_control.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load(SCRIPT, "check_lidar_2016_control")


# -- transcribed records -------------------------------------------------------------------

def test_reobservations_are_the_reports_102_rows() -> None:
    r = mod.reobservations()
    assert len(r) == 102 and r["NVA-1"] == -0.013 and r["VVA-26"] == -0.073 and r["VVA-85"] == -0.009
    assert set(mod.SAME_VISIT) <= set(r) and len(mod.SAME_VISIT) == 15
    assert not set(mod.REOBSERVED_ONLY_DATED) & set(r)


def test_table5_drops_only_nva_85() -> None:
    ids = ["NVA-1", "NVA-82", "NVA-85", "NVA-130", "VVA-1"]
    assert mod.table5_nva(ids) == ["NVA-1", "NVA-82", "NVA-130"]
    t5 = mod.REPORT_FIGURES["table5"]
    assert t5["nva"] + t5["vva"] == t5["checkpoints"] == 212
    assert mod.LISTED_CHECKPOINTS == 128 + 85 == mod.STATED_CHECKPOINTS["n"] - len(mod.NUMBERING_GAPS)


def test_monuments_are_the_reports_thirteen() -> None:
    assert len(mod.MONUMENTS) == 13 and len({m[1] for m in mod.MONUMENTS}) == 13
    for m in mod.MONUMENTS:
        row = dict(zip(mod.MONUMENT_COLUMNS, m))
        if row["reported_dz_m"] is not None:
            assert row["reported_dz_m"] == pytest.approx(row["observed_m"] - row["data_sheet_m"], abs=0.0015)
    assert [m[0] for m in mod.MONUMENTS if m[6] is None] == ["BERRIOS", "COCO", "UPRM GPS 13"]


# -- pure helpers --------------------------------------------------------------------------

@pytest.mark.parametrize("z, band", [(-3.0, "<300"), (299.99, "<300"), (300.0, "300-600"), (599.9, "300-600"),
                                     (600.0, ">=600"), (None, None), (float("nan"), None)])
def test_height_bands(z, band) -> None:
    assert mod.height_band(z) == band


def test_nearest_cors_is_the_closest_station() -> None:
    x, y = mod.CORS_2016["PRAR"]
    assert mod.nearest_cors(x, y) == ("PRAR", 0.0)
    name, km = mod.nearest_cors(x + 300.0, y + 400.0)
    assert name == "PRAR" and km == pytest.approx(0.5)


def test_edge_distance_and_seams() -> None:
    # 19QFA23504050 is the EPSG:6566 square (123,500, 240,500)-(125,000, 242,000).
    assert mod.edge_distance("19QFA23504050", 123_600.0, 241_000.0) == pytest.approx(100.0)
    assert mod.edge_distance("19QFA23504050", 124_250.0, 241_250.0) == pytest.approx(750.0)
    assert mod.edge_distance("19QFA23504050", 123_500.0, 241_000.0) == 0.0
    assert mod.edge_distance("19QFA23504050", 124_000.0, 240_000.0) is None      # south of the square
    assert mod.edge_distance("19QFA23504050", 125_100.0, 241_000.0) is None      # east of it
    assert mod.at_seam(0.0) and mod.at_seam(100.0) and not mod.at_seam(100.1) and not mod.at_seam(None)


def test_surface_fit_recovers_a_quadratic_field() -> None:
    rng = np.random.default_rng(1)
    x, y = rng.uniform(0, 2e5, 60), rng.uniform(0, 1e5, 60)
    v = 0.02 + 1e-7 * x - 2e-7 * y + 3e-12 * x * y
    s = mod.surface_fit(x, y, v)
    assert s["n"] == 60 and s["r2"] == 1.0 and s["adj_r2"] == 1.0 and np.allclose(s["residuals"], 0, atol=1e-9)
    noise = rng.normal(0, 1, 60)
    assert mod.surface_fit(x, y, noise)["adj_r2"] < 0.2
    assert mod.surface_fit(x[:7], y[:7], v[:7]) is None and mod.surface_fit(x, y, np.zeros(60)) is None


@pytest.mark.parametrize("omega, adj_r2, verdict", [
    (0.35, 0.10, "block-like"), (0.10, 0.35, "smooth"), (0.25, 0.20, "undetermined"),
    (0.15, 0.01, "undetermined"), (0.25, None, "block-like"), (None, None, "undetermined"),
])
def test_shape_verdict(omega, adj_r2, verdict) -> None:
    assert mod.shape_verdict(omega, adj_r2) == verdict


def _s(rho, lo):
    return {"rho": rho, "ci95": [lo, lo + 0.2]}


@pytest.mark.parametrize("own, other, verdict", [
    (_s(0.7, 0.55), _s(-0.05, -0.2), "2016's"),
    (_s(0.1, -0.1), _s(0.6, 0.45), "2018's"),
    (_s(0.5, 0.3), _s(0.45, 0.25), "mixed"),
    (_s(0.3, 0.1), _s(0.0, -0.2), "not confirmed"),
    (_s(0.7, 0.15), _s(0.0, -0.2), "not confirmed"),       # rho high but the interval reaches 0.15
    (None, _s(0.0, -0.2), "not tested"),
])
def test_f1_verdict(own, other, verdict) -> None:
    assert mod.f1_verdict(own, other) == verdict


def test_spearman_ci_is_seeded_and_bounded() -> None:
    a = np.arange(30.0)
    s = mod.spearman_ci(a, a ** 3)
    assert s["rho"] == 1.0 and s["ci95"] == [1.0, 1.0] and s["seed"] == mod.SEED and s["resamples"] == mod.BOOT
    rng = np.random.default_rng(3)
    b = a + rng.normal(0, 10, 30)
    assert mod.spearman_ci(a, b, boot=300) == mod.spearman_ci(a, b, boot=300)
    assert mod.spearman_ci(a, np.ones(30)) is None


def test_gate_is_the_rule_fixed_before_the_run() -> None:
    rep = mod.REPORT_FIGURES["dem_nva"]
    stats = {"samples": rep["n"], "mean_m": rep["mean_m"], "rmse_m": rep["rmse_m"]}
    assert mod.gate(stats)["passed"]
    assert mod.gate({**stats, "samples": 123})["checks"]["n"] is False
    assert mod.gate({**stats, "mean_m": -0.033})["passed"] is False
    assert mod.gate({**stats, "rmse_m": 0.105})["passed"] is False
    assert mod.G0_RULE["n_tol"] == 3 and mod.G0_RULE["mean_tol_m"] == mod.G0_RULE["rmse_tol_m"] == 0.01
    assert mod.F1_RULE == {**mod.F1_RULE, "min_rho": 0.4, "min_ci_low": 0.2, "max_abs_other": 0.2}
    assert mod.F2_RULE == {"tolerance_m": 0.02} and mod.SHAPE_RULE == {"min_share": 0.2, "margin": 0.1}


def test_leg_readings_of_the_average_dz() -> None:
    r = mod.leg_readings()
    assert r["identity_rms_from_mean_and_std_m"] == pytest.approx(0.0829, abs=1e-4)
    gaps = [x["leg_control_minus_dewberry_checkpoints_m"] for x in r["readings"]]
    assert gaps[:2] == [-0.073, 0.051] and gaps[2:] == [None, None]
    assert r["readings"][3]["zero_mean_normal_with_this_rms"] == {"mean_abs_m": 0.066, "std_abs_m": 0.05}


# -- sampling ------------------------------------------------------------------------------

def test_bilinear_weights_use_cell_centres() -> None:
    assert mod.bilinear_weights(2.5, 3.5) == (2, 3, 0.0, 0.0)          # a cell centre
    assert mod.bilinear_weights(3.0, 4.0) == (2, 3, 0.5, 0.5)          # a cell corner
    assert mod.bilinear_weights(2.75, 3.25) == (2, 2, 0.25, 0.75)


def test_pixel_and_bilinear_on_a_linear_field() -> None:
    rasterio = pytest.importorskip("rasterio")
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin

    rows, cols = np.mgrid[0:8, 0:8]
    values = (10.0 * rows + cols).astype("float32")            # value at cell centre (r + .5, c + .5)
    values[0, 0] = -999999.0
    tr = from_origin(1000.0, 2000.0, 1.0, 1.0)
    profile = {"driver": "GTiff", "height": 8, "width": 8, "count": 1, "dtype": "float32",
               "transform": tr, "nodata": -999999.0, "crs": "EPSG:6566"}
    with MemoryFile() as mf:
        with mf.open(**profile) as dst:
            dst.write(values, 1)
        with mf.open() as src:
            assert isinstance(src, rasterio.io.DatasetReader)
            # (x, y) = (1003.3, 1996.6): row 3.4, col 3.3 -> containing cell (3, 3); bilinear 10*(3.4-.5) + (3.3-.5)
            p, b = mod._pixel_and_bilinear(src, 1003.3, 1996.6)
            assert p == pytest.approx(33.0) and b == pytest.approx(10 * 2.9 + 2.8)
            assert mod._pixel_and_bilinear(src, 999.0, 1996.6) == (None, None)          # west of the raster
            p, b = mod._pixel_and_bilinear(src, 1000.6, 1999.4)                        # next to the nodata cell
            assert p is None and b is None
            p, b = mod._pixel_and_bilinear(src, 1007.9, 1992.1)                        # last cell: edge, boundless
            assert p == pytest.approx(77.0) and b is None


def test_tile_lookups_take_the_union_of_repeated_answers(monkeypatch) -> None:
    answers = iter([[], ["a16"], ["a16"]])                     # the API first answers with nothing
    tnm = iter([([], ["d24"]), (["b18"], ["d24"]), (["b18"], [])])
    monkeypatch.setattr(mod, "_opr_2016", lambda *a: [{"downloadURL": u} for u in next(answers)])
    monkeypatch.setattr(mod, "_tnm_tiles", lambda *a: next(tnm))
    opr, u18, u24, sizes = mod.tile_lookups(-66.1, 18.4)
    assert (opr, u18, u24) == (["a16"], ["b18"], ["d24"])
    assert sizes == [[0, 0, 1], [1, 1, 1], [1, 1, 0]] and len(sizes) == mod.LOOKUP_REPEATS == 3


# -- parsers -------------------------------------------------------------------------------

def _xlsx(rows: list[list]) -> bytes:
    strings: list[str] = []
    xml_rows = []
    for i, row in enumerate(rows, 1):
        cells = []
        for j, v in enumerate(row):
            ref = f"{'ABCDEFG'[j]}{i}"
            if v is None:
                cells.append(f'<c r="{ref}"/>')
            elif isinstance(v, str):
                strings.append(v)
                cells.append(f'<c r="{ref}" t="s"><v>{len(strings) - 1}</v></c>')
            else:
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
        xml_rows.append(f'<row r="{i}">{"".join(cells)}</row>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("xl/sharedStrings.xml", "<sst>" + "".join(f"<si><t>{s}</t></si>" for s in strings) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet><sheetData>{''.join(xml_rows)}</sheetData></worksheet>")
    return buf.getvalue()


def test_checkpoint_workbook_rows_normalise_the_zero_padded_ids() -> None:
    blob = _xlsx([["POINT #", "NORTHING (m)", "EASTING (m)", "ELEV. (m)"],
                  ["NVA-1", 253301.5, 222000.25, 12.345],
                  ["VVA-01", 240000.0, 180000.0, 3.21],
                  ["VVA-02", 240000.0, None, 3.21],
                  ["note", 1.0, 2.0, 3.0]])
    rows = mod.checkpoint_rows(mod.xlsx_rows(blob))
    assert rows == [
        {"id": "NVA-1", "workbook_id": "NVA-1", "type": "NVA", "northing_m": 253301.5, "easting_m": 222000.25, "elev_m": 12.345},
        {"id": "VVA-1", "workbook_id": "VVA-01", "type": "VVA", "northing_m": 240000.0, "easting_m": 180000.0, "elev_m": 3.21},
    ]


def test_gcp_workbook_rows() -> None:
    blob = _xlsx([["Station", "Northing", "Easting", "Ellipsoid"], ["PRAR", 260000.5, 230000.25, -18.543],
                  [None, "PRGY", 1.0, 2.0], ["prgy", 1.0, 2.0, 3.0]])
    assert mod.gcp_rows(mod.xlsx_rows(blob)) == [{"name": "PRAR", "values": [260000.5, 230000.25, -18.543]},
                                                 {"name": "PRGY", "values": [1.0, 2.0]}]


def _dbf(fields: list[tuple[str, str, int]], records: list[tuple[bool, list[str]]]) -> bytes:
    header_len, rec_len = 32 + 32 * len(fields) + 1, 1 + sum(f[2] for f in fields)
    out = bytearray(struct.pack("<BBBBIHH20x", 3, 126, 12, 15, len(records), header_len, rec_len))
    for name, ftype, flen in fields:
        out += struct.pack("<11sc4xBB14x", name.encode(), ftype.encode(), flen, 0)
    out += b"\x0d"
    for deleted, vals in records:
        out += b"*" if deleted else b" "
        for (_, _, flen), v in zip(fields, vals):
            out += v.encode("latin-1").ljust(flen)[:flen]
    return bytes(out + b"\x1a")


def test_dbf_records_skip_deleted_rows() -> None:
    blob = _dbf([("Point_ID", "C", 10), ("Elev_m", "N", 12)],
                [(False, ["NVA-3", "12.345"]), (True, ["NVA-4", "1.0"]), (False, ["VVA-7", ""])])
    assert mod.dbf_records(blob) == [{"Point_ID": "NVA-3", "Elev_m": 12.345}, {"Point_ID": "VVA-7", "Elev_m": None}]


def test_fgdc_facts() -> None:
    xml = ("<metadata><westbc>-67.0</westbc><eastbc>-65.5</eastbc><northbc>18.4</northbc><southbc>17.8</southbc>"
           "<begdate>20160130</begdate><enddate>20160205</enddate>"
           "<procstep><procdesc>Dewberry surveyed to provide 82 calibration points.  Thirteen (13) existing NGS "
           "monuments were checked. Flight lines were matched.</procdesc><procdate>20160301</procdate></procstep>"
           "<procstep><procdesc>The data were adjusted to control. Vertical accuracy is achieved through the "
           "adjustment to ground control survey points.</procdesc></procstep></metadata>")
    f = mod.fgdc_facts(xml)
    assert f["bbox"] == {"west": -67.0, "east": -65.5, "north": 18.4, "south": 17.8}
    assert (f["begdate"], f["enddate"], f["procdate"]) == ("20160130", "20160205", "20160301")
    assert f["counts"] == [{"n": 82, "what": "calibration points"}] and f["ngs_monuments_stated"] == ["Thirteen (13)"]
    assert f["adjustment_sentences"] == ["The data were adjusted to control.",
                                         "Vertical accuracy is achieved through the adjustment to ground control survey points."]


def test_cors_coordinate_file_gives_the_nad83_arp_height() -> None:
    text = ("Retrieved from NGS DataBase on 12/15/26 at 10:00:00.\n"
            "| ITRF2008 POSITION (EPOCH 2005.0) ... ellipsoid height = -17.111 m |\n"
            "| NAD_83 (2011) POSITION (EPOCH 2010.0)\n| Computed in Jan 2012\n|   X = 1 m\n"
            "|   ellipsoid height =  -18.543   m |\n| NAD_83 (2011) POSITION (EPOCH 2010.0) L1 PHASE CENTER\n"
            "|   ellipsoid height =  -18.400   m |\n")
    assert mod.cors_arp_height(text) == {"epoch": "2010.0", "arp_ellipsoid_height_m": -18.543, "retrieved": "12/15/26"}
    assert mod.cors_arp_height("nothing")["arp_ellipsoid_height_m"] is None


# -- the receipt ---------------------------------------------------------------------------

RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_control_2026-12-15"


@pytest.fixture(scope="module")
def control() -> dict:
    return json.loads((RECEIPT / "control.json").read_text())


@pytest.fixture(scope="module")
def rows() -> list[dict]:
    t = json.loads((RECEIPT / "checkpoints.json").read_text())
    assert t["columns"] == list(mod.CHECKPOINT_COLUMNS)
    return [dict(zip(t["columns"], r)) for r in t["points"]]


def test_checkpoint_rows_and_their_errors(rows: list[dict]) -> None:
    assert len(rows) == mod.LISTED_CHECKPOINTS and len({r["id"] for r in rows}) == len(rows)
    assert sum(r["type"] == "NVA" for r in rows) == 128 and not {r["id"] for r in rows} & set(mod.NUMBERING_GAPS)
    for r in rows:
        for s in ("pixel", "bilinear"):
            d16, d18, d24 = r[f"dem_2016_{s}_m"], r[f"dem_2018_{s}_m"], r[f"dem_d24_{s}_m"]
            assert r[f"e16_{s}_m"] == (None if d16 is None else round(d16 - r["elev_m"], 3))
            assert r[f"e18_{s}_m"] == (None if d18 is None else round(d18 - r["elev_m"], 3))
            assert r[f"e24_{s}_m"] == (None if d24 is None else round(d24 + r["geoid18_minus_geoid12b_m"] - r["elev_m"], 3))
        assert (r["tile_2016"] is None) == (r["dem_2016_pixel_m"] is None)
        assert r["in_table5"] == (r["type"] == "VVA" or r["id"] != "NVA-85")
        assert r["height_band"] == mod.height_band(r["elev_m"])
        assert r["cors"] == mod.nearest_cors(r["easting_m"], r["northing_m"])[0]
        assert r["reobserved"] == (r["id"] in mod.reobservations() or r["id"] in mod.REOBSERVED_ONLY_DATED)


def test_g0_reproduces_dewberrys_dem_test(control: dict, rows: list[dict]) -> None:
    g0 = control["g0"]
    ids = mod.table5_nva([r["id"] for r in rows])
    by_id = {r["id"]: r for r in rows}
    assert g0["points"] == len(ids) == 127
    assert g0["pixel"] == mod.summarize(by_id[i]["e16_pixel_m"] for i in ids)
    assert g0["gate"] == _json(mod.gate(g0["pixel"])) and g0["gate"]["passed"]
    rep = mod.REPORT_FIGURES["dem_nva"]
    for k in ("mean_m", "median_m", "std_m", "rmse_m", "min_m", "max_m"):
        assert g0["pixel"][k] == rep[k], k                    # exact at 3 decimals, with NVA-82 in the void
    assert g0["pixel"]["samples"] == 126


def _json(x):
    return json.loads(json.dumps(x))


def _nva(rows):
    return [r for r in rows if r["type"] == "NVA" and r["in_table5"]]


def test_f1_and_f2_recompute_from_the_checkpoints(control: dict, rows: list[dict]) -> None:
    nva = _nva(rows)
    f1 = [r for r in nva if None not in (r["tile_2016_minus_2018_m"], r["e16_pixel_m"], r["e18_pixel_m"])]
    tile = [r["tile_2016_minus_2018_m"] for r in f1]
    assert control["f1"]["points"] == len(f1)
    assert control["f1"]["e16_vs_tile"] == mod.spearman_ci([r["e16_pixel_m"] for r in f1], tile)
    assert control["f1"]["minus_e18_vs_tile"] == mod.spearman_ci([-r["e18_pixel_m"] for r in f1], tile)
    assert control["f1"]["verdict"] == mod.f1_verdict(control["f1"]["e16_vs_tile"], control["f1"]["minus_e18_vs_tile"])
    both = [r for r in nva if r["e16_pixel_m"] is not None and r["e18_pixel_m"] is not None]
    f2 = control["f2"]
    assert f2["e16"] == _json(mod.bootstrap_median([r["e16_pixel_m"] for r in both]))
    assert f2["e18"] == _json(mod.bootstrap_median([r["e18_pixel_m"] for r in both]))
    gap = round(f2["e16"]["median_m"] - f2["e18"]["median_m"], 3)
    assert f2["median_e16_minus_median_e18_m"] == gap
    assert f2["closes"] == (abs(gap - f2["rule"]["target_m"]) <= mod.F2_RULE["tolerance_m"])


def test_f3_checkpoint_shape_recomputes(control: dict, rows: list[dict]) -> None:
    got = mod.shape_test([{**r, "x_m": r["easting_m"], "y_m": r["northing_m"]} for r in _nva(rows)], "e16_pixel_m")
    assert _json(got) == control["f3"]["checkpoints_e16"]


def test_contradiction_checks_recompute(control: dict, rows: list[dict]) -> None:
    c = control["checks"]
    t5 = _nva(rows)
    assert c["nva_vs_vva"]["nva"] == mod.summarize(r["e16_pixel_m"] for r in t5)
    assert c["pixel_vs_bilinear"] == mod.summarize(r["e16_pixel_m"] - r["e16_bilinear_m"] for r in t5
                                                    if r["e16_pixel_m"] is not None and r["e16_bilinear_m"] is not None)
    assert c["tile_seam"]["points_at_seam"] == sum(mod.at_seam(r["edge_m"]) for r in t5)
    assert c["reobserved_vs_single"]["reobserved"] == sum(r["reobserved"] for r in rows) == 103
    assert [x["id"] for x in c["no_2016_tile"]] == [r["id"] for r in rows if r["tile_2016"] is None]
    assert c["counts"]["workbook"] == len(rows) and c["counts"]["zero_padded_workbook_ids"] == 9
    assert c["gcp_workbook_is_cors_only"] is True
    # Only the south-east void lacks 2016, and only two VVA points lack 2018.
    assert c["missing_dem_values"] == {k: [r["id"] for r in rows if r[f"dem_{k}_pixel_m"] is None] for k in ("2016", "2018", "d24")}
    assert c["missing_dem_values"] == {"2016": ["NVA-82", "NVA-85", "VVA-33"], "2018": ["VVA-11", "VVA-23"], "d24": []}
    assert c["tile_lookups"]["repeats"] == mod.LOOKUP_REPEATS and c["tile_lookups"]["points_where_answers_differed"] == {}
    assert all(r["edge_m"] is not None for r in rows if r["tile_2016"] is not None)


def test_the_documented_findings_hold_in_the_receipt(control: dict) -> None:
    """The claims docs/sources/dem_lidar_comparison.md makes from this receipt, as bounds."""
    # G0 reproduces Table 14 exactly; F1 puts the tile pattern on 2016; F2 closes.
    assert control["g0"]["gate"]["passed"] and control["f1"]["verdict"] == "2016's"
    f1 = control["f1"]
    assert f1["e16_vs_tile"]["rho"] >= 0.7 and f1["e16_vs_tile"]["ci95"][0] >= 0.6
    assert abs(f1["minus_e18_vs_tile"]["rho"]) <= 0.1 and f1["bilinear"]["e16_vs_tile"]["rho"] >= 0.7
    f2 = control["f2"]
    assert f2["closes"] and -0.08 <= f2["median_e16_minus_median_e18_m"] <= -0.065
    assert f2["e16"]["ci95_m"][1] < 0 < f2["e18"]["ci95_m"][0] and f2["e24_on_geoid12b"]["ci95_m"][0] < 0 < f2["e24_on_geoid12b"]["ci95_m"][1]
    # F3 cannot tell blocks from a smooth field at either level.
    for k in ("checkpoints_e16", "tiles_2016_minus_2018"):
        f3 = control["f3"][k]
        assert f3["verdict"] == "undetermined" and max(v for v in f3["omega2"].values() if v is not None) < 0.21
        assert f3["omega2"]["height_band"] < 0.05
    # F5: the checkpoints' VRS realization sits about 3 cm below leveled PRVD02; BERRIOS and COCO were left out.
    f5 = control["f5"]
    assert f5["all_leveled_prvd02"]["samples"] == 12 and -0.04 <= f5["all_leveled_median"]["median_m"] <= -0.025
    assert f5["reported_na_but_leveled"] == ["BERRIOS", "COCO"]
    assert f5["geoid12b_misfit_at_leveled_marks"]["samples"] == 9 and abs(f5["geoid12b_misfit_at_leveled_marks"]["median_m"]) <= 0.01
    # F6: one template bounding box; F7: LEG's base heights are NGS's, its orthometric column is no single geoid's.
    assert control["f6"]["bbox_identical"] and control["f6"]["checkpoints_outside_bbox"] == 72
    assert control["f7"]["ellipsoid_heights_agree"] and control["f7"]["max_abs_table_minus_ngs_m"] <= 0.011
    assert all(s["std_m"] >= 0.035 for s in control["f7"]["orthometric_column"].values())
    # The interim subset sits about 10 cm lower in e16, and its place explains it: the tile pattern
    # differs by -0.08 m there, and e16 less the tile median does not differ.
    iv = control["checks"]["interim_vs_rest"]
    assert iv["nva_median_diff_interim_minus_rest"]["ci95_m"][1] < -0.05
    assert iv["nva_median_diff_interim_minus_rest_tile"]["ci95_m"][1] < -0.04
    lo, hi = iv["nva_median_diff_interim_minus_rest_e16_less_tile"]["ci95_m"]
    assert lo < 0 < hi and iv["interim_prj_vertical"] == ["NAVD_1988"] and iv["elevation_mismatches"] == []
    assert control["checks"]["pixel_vs_bilinear"]["rmse_m"] <= 0.02


def test_provenance_lists_every_record_with_its_etag(control: dict) -> None:
    prov = json.loads((RECEIPT / "provenance.json").read_text())
    assert prov["retrieved"] == control["generated"] == RECEIPT.name.rsplit("_", 1)[1]
    assert prov["files"]["project_report"]["etag"] == prov["project_report_etag_expected"] == mod.REPORT_2016_ETAG
    for k, f in prov["files"].items():
        assert f["url"].startswith(mod.STAGED) or f["url"] == mod.REPORT_2016, k
        assert f.get("etag"), k
        if "sha256" in f:
            assert len(f["sha256"]) == 64 and f["bytes"] > 0, k
    assert sorted(prov["cors"]) == sorted(mod.CORS_HEIGHTS_2016)
    assert sorted(prov["monuments"]) == sorted(m[1] for m in mod.MONUMENTS)
    assert prov["rasters"] and all(r["etag"] and r["url"].startswith("https://") for r in prov["rasters"])
    assert prov["e_receipt"] == str(mod.E_RECEIPT.relative_to(REPO_ROOT))


def test_receipt_records_no_credentials_or_local_paths() -> None:
    text = "".join((RECEIPT / n).read_text() for n in ("control.json", "checkpoints.json", "provenance.json"))
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz", "token=", "/home/", "/root/", "/tmp/", "@"):
        assert marker not in text, marker
