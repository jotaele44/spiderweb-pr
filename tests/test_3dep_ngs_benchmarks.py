"""NGS benchmark tie: record parsing, mark selection, slope, differences, and the receipt."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_3dep_ngs_benchmarks.py"
RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "ngs_benchmarks_2026-12-15" / "benchmarks.json"
CATALOG = REPO_ROOT / "data_sources" / "elevation" / "dem_platform_catalog.yml"


def _load():
    spec = importlib.util.spec_from_file_location("check_3dep_ngs_benchmarks", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mod = _load()

# Shaped like NGS Data Explorer ``bounds`` records (values arrive as text).
LEVELED = {
    "pid": "DE5520", "name": "Z 1004", "lat": "18.4736944444", "lon": "-66.870225", "posDatum": "NAD 83(1986)",
    "epoch": "", "ellipHeight": "", "orthoHt": "73.071", "vertDatum": "PRVD02", "vertSource": "ADJUSTED",
    "vertOrder": "1", "vertClass": "2", "setting": "15 = METAL ROD DRIVEN INTO GROUND. SEE TEXT FOR ADDITIONAL INFORMATION.",
    "stability": "B", "condition": "GOOD", "lastRecovered": "20071024",
}
GNSS = {**LEVELED, "pid": "TV1527", "posDatum": "NAD 83(2011)", "epoch": "2010.00", "ellipHeight": "-40.605",
        "orthoHt": "2.317", "setting": "31 = SET IN A PAVEMENT SUCH AS STREET SIDEWALK CURB ETC."}


@pytest.mark.parametrize("setting, code, cls", [
    ("31 = SET IN A PAVEMENT SUCH AS STREET SIDEWALK CURB ETC.", 31, "ground"),
    ("7 = SET IN TOP OF CONCRETE MONUMENT", 7, "ground"),
    ("66 = SET IN ROCK OUTCROP", 66, "ground"),
    ("38 = SET IN ABUTMENT OR PIER OF LARGE BRIDGE", 38, "raised"),
    ("32 = SET IN A RETAINING WALL OR CONCRETE LEDGE", 32, "raised"),
    ("0 = UNSPECIFIED SETTING", 0, "unclassified"),
    ("", None, "unclassified"),
    (None, None, "unclassified"),
])
def test_setting_classes(setting, code, cls) -> None:
    assert mod.setting_code(setting) == code
    assert mod.setting_class(setting) == cls


def test_ground_and_raised_settings_do_not_overlap() -> None:
    assert not set(mod.GROUND_SETTINGS) & set(mod.RAISED_SETTINGS)


def test_parse_mark_types_the_record() -> None:
    m = mod.parse_mark(LEVELED)
    assert m["pid"] == "DE5520" and m["lon"] == pytest.approx(-66.870225) and m["lat"] == pytest.approx(18.4736944444)
    assert m["orthometric_height_m"] == pytest.approx(73.071)
    assert m["ellipsoid_height_m"] is None and m["ellipsoid_epoch"] is None
    assert m["setting_class"] == "ground" and m["last_recovered"] == "2007-10-24"
    assert mod.usable(m)


@pytest.mark.parametrize("change", [
    {"vertDatum": "LMSL"},
    {"vertSource": "LEVELING"},
    {"vertSource": "GPS OBS"},
    {"orthoHt": ""},
    {"lon": ""},
    {"condition": "MARK NOT FOUND"},
    {"condition": "POOR"},
    {"condition": "destroyed"},
])
def test_marks_without_a_usable_leveled_prvd02_height_are_dropped(change) -> None:
    assert not mod.usable(mod.parse_mark({**LEVELED, **change}))


@pytest.mark.parametrize("raw, iso", [("20071024", "2007-10-24"), ("2002", "2002"), ("", None), (None, None), ("10/24/2007", None)])
def test_recovery_dates(raw, iso) -> None:
    assert mod._date(raw) == iso


EVENTS = [{"event_id": "maria", "date": "2017-09-20"}, {"event_id": "quake", "date": "2020-01-07"}]


@pytest.mark.parametrize("recovered, expected", [
    ("2008-11-15", ["maria", "quake"]),
    ("2018-03-01", ["quake"]),
    ("2023-05-02", []),
    ("2017-09-20", ["quake"]),  # strictly after: a recovery on the event's day predates nothing
    ("2017", ["maria", "quake"]),  # a bare year counts from its first day
    (None, ["maria", "quake"]),
])
def test_events_since_last_recovery(recovered, expected) -> None:
    assert mod.events_since(recovered, EVENTS) == expected


def test_horn_slope() -> None:
    assert mod.slope_deg(np.zeros((3, 3))) == 0.0
    ramp = np.tile([0.0, 1.0, 2.0], (3, 1))  # 1 m rise per 1 m cell
    assert mod.slope_deg(ramp) == pytest.approx(45.0)
    assert mod.slope_deg(ramp, cell_m=2.0) == pytest.approx(26.57, abs=0.01)
    hole = ramp.copy()
    hole[0, 0] = np.nan
    assert mod.slope_deg(hole) is None
    assert mod.slope_deg(np.zeros((2, 3))) is None


def test_differences_put_2018_on_a_geoid18_basis() -> None:
    m = {**mod.parse_mark(LEVELED), "dem_2018_m": 73.107, "dem_d24_m": 73.106,
         "geoid12b_m": -44.207, "geoid18_m": -44.2139, "geoid12b_minus_geoid18_m": 0.007}
    d = mod.differences(m)
    assert d == {"d24_minus_benchmark_m": 0.035, "dem_2018_minus_benchmark_as_published_m": 0.036,
                 "dem_2018_minus_benchmark_on_geoid18_m": 0.043}


def test_observed_geoid_height_only_from_nad83_2011_ellipsoid_heights() -> None:
    sampled = {"dem_2018_m": None, "dem_d24_m": None, "geoid12b_m": -42.9624, "geoid18_m": -42.9666,
               "geoid12b_minus_geoid18_m": 0.0042}
    d = mod.differences({**mod.parse_mark(GNSS), **sampled})
    assert d["observed_geoid_height_m"] == pytest.approx(-42.922)
    assert d["observed_minus_geoid12b_m"] == pytest.approx(0.04, abs=1e-3)
    assert d["observed_minus_geoid18_m"] == pytest.approx(0.045, abs=1e-3)
    assert d["d24_minus_benchmark_m"] is None
    old = mod.differences({**mod.parse_mark({**GNSS, "posDatum": "NAD 83(CORS)"}), **sampled})
    assert "observed_geoid_height_m" not in old


# -- receipt -------------------------------------------------------------------------

@pytest.fixture(scope="module")
def receipt() -> dict:
    return json.loads(RECEIPT.read_text())


def test_receipt_selection_matches_the_script(receipt: dict) -> None:
    for m in receipt["marks"]:
        rec = {k: m[k] for k in ("vertical_datum", "vertical_source", "orthometric_height_m", "lon", "lat", "condition")}
        assert m["usable"] == mod.usable(rec), m["pid"]
        assert m["setting_class"] == mod.setting_class(m["setting"]), m["pid"]
    assert len({m["pid"] for m in receipt["marks"]}) == len(receipt["marks"])


def test_receipt_differences_match_their_inputs(receipt: dict) -> None:
    for m in receipt["marks"]:
        if m["usable"]:
            assert {k: m.get(k) for k in mod.differences(m)} == mod.differences(m), m["pid"]


def test_receipt_summary_matches_its_marks(receipt: dict) -> None:
    assert receipt["summary"] == json.loads(json.dumps(mod.summary(receipt["marks"])))


def test_receipt_queries_are_ngs_and_hashed(receipt: dict) -> None:
    src = receipt["source"]
    assert src["api"] == mod.NDE_BOUNDS and src["client"] == mod.NDE_CLIENT_NOTE
    assert len(src["queries"]) == 8
    for q in src["queries"]:
        assert q["url"].startswith(mod.NDE_BOUNDS + "?") and len(q["sha256"]) == 64
    assert sum(q["marks"] for q in src["queries"]) >= len(receipt["marks"])


def test_receipt_records_its_sampling_and_lookups(receipt: dict) -> None:
    assert mod.DEM_SAMPLING in receipt["dem_sampling"]
    lookups = receipt["tnm_lookups"]
    assert lookups["answers_per_lookup"] == mod.TNM_ANSWERS == 3
    assert set(lookups["marks_where_answers_differed"]) <= {m["pid"] for m in receipt["marks"] if m["usable"]}


def test_receipt_events_are_registered(receipt: dict) -> None:
    registered = {e["event_id"] for e in json.loads(CATALOG.read_text(encoding="utf-8"))["events"]}
    for m in receipt["marks"]:
        assert set(m["events_since_last_recovery"]) <= registered


def test_ground_marks_tie_d24_to_the_leveling(receipt: dict) -> None:
    # The documented result: D24 sits on the leveled heights, 2018 several cm above them.
    g = receipt["summary"]["ground"]
    assert g["marks"] >= 30
    assert abs(g["d24_minus_benchmark"]["median_m"]) < 0.02
    assert 0.03 < g["dem_2018_minus_benchmark_on_geoid18"]["median_m"] < 0.10
    assert -0.10 < g["d24_minus_2018_on_geoid18"]["median_m"] < -0.04


def test_receipt_records_no_credentials(receipt: dict) -> None:
    text = json.dumps(receipt)
    for marker in ("API_Key", "Authorization", "Signature", "X-Amz"):
        assert marker not in text
