#!/usr/bin/env python3
"""Test both 3DEP lidar surveys against NGS leveled PRVD02 benchmark heights.

PRVD02 is a leveled datum. NGS publishes the adjusted leveled height of each bench
mark; no lidar survey supplied those heights, so they test the 2018 survey (PRVD02
through GEOID12B) and D24 (PRVD02 through GEOID18) independently of the surveys'
own control and of USGS's D24 checkpoints.

For each comparison site box (``box_nad83`` in the 2026-11-26 comparison receipt)
the script asks the NGS Data Explorer API (``geodesy.noaa.gov/api/nde/bounds``)
for every mark, keeps those with an ADJUSTED PRVD02 height whose condition is not
MARK NOT FOUND or POOR, and classes each by its NGS setting code: ground level
(pavement, top of a concrete monument, slab, rod, rock outcrop) or raised (bridge,
wall, structure). Ground-level marks are the primary sample.

At each mark it samples both surveys' 1 m DEMs (bilinear, cloud-optimised GeoTIFF
windows over HTTP; nothing raster is stored), the local slope of the D24 DEM, and
the GEOID12B and GEOID18 grids. The 2018 DEM is also put on a GEOID18 basis
(+ GEOID12B - GEOID18), as for the D24 checkpoints. Marks with an NAD 83(2011)
ellipsoidal height also give an observed geoid height N = h - H, compared with
both models.

Each mark lists the registered events (the platform catalog's ``events``) dated
after it was last recovered: its published height predates them.

    python scripts/check_3dep_ngs_benchmarks.py            # receipt under evidence/dem_sources/ngs_benchmarks_<date>/
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable, Mapping

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.check_3dep_vertical_realization import (  # noqa: E402
    DEM_SAMPLING,
    GEOID_GRIDS,
    TNM_ANSWERS,
    _dem_value,
    _gdal_env,
    _ssl,
    sample_raster,
    tnm_tiles_union,
)
from scripts.run_dem_vs_3dep_lidar import summarize  # noqa: E402

COMPARISON_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_comparison_2026-11-26" / "comparison.json"
CATALOG_PATH = REPO_ROOT / "data_sources" / "elevation" / "dem_platform_catalog.yml"
NDE_BOUNDS = "https://geodesy.noaa.gov/api/nde/bounds"
# NDE requests carry urllib's own User-Agent. With a project-named User-Agent the API
# answered with an HTML page instead of JSON (observed 2026-12-03); the receipt says so.
NDE_CLIENT_NOTE = ("NDE requests sent Python urllib's default User-Agent: with a project-named User-Agent "
                   "(spiderweb-pr-ngs-benchmarks/1.0) the API returned an HTML page instead of JSON on 2026-12-03.")

# NGS setting codes seen on PRVD02 marks in the site boxes. Ground level: the disk or
# rod is at the ground surface the bare-earth DEM models. Raised: it is on a structure.
GROUND_SETTINGS = {
    7: "top of concrete monument",
    15: "metal rod driven into ground",
    31: "pavement, sidewalk or curb",
    35: "mat foundation or concrete slab",
    59: "stainless steel rod in sleeve",
    66: "rock outcrop",
}
RAISED_SETTINGS = {
    32: "retaining wall or concrete ledge",
    34: "footings of small or medium structures",
    36: "massive structure",
    37: "massive retaining wall",
    38: "abutment or pier of a large bridge",
    41: "large structure on bedrock",
}
EXCLUDED_CONDITIONS = frozenset({"MARK NOT FOUND", "POOR", "DESTROYED"})
LEVELED_SOURCE = "ADJUSTED"


# -- pure helpers (unit-tested) ---------------------------------------------------

def setting_code(setting: str | None) -> int | None:
    """'31 = SET IN A PAVEMENT ...' -> 31."""
    head = (setting or "").split("=", 1)[0].strip()
    return int(head) if head.isdigit() else None


def setting_class(setting: str | None) -> str:
    code = setting_code(setting)
    if code in GROUND_SETTINGS:
        return "ground"
    if code in RAISED_SETTINGS:
        return "raised"
    return "unclassified"


def _num(value: object) -> float | None:
    text = str(value or "").strip()
    try:
        return float(text)
    except ValueError:
        return None


def _date(yyyymmdd: str | None) -> str | None:
    t = (yyyymmdd or "").strip()
    if len(t) == 8 and t.isdigit():
        return f"{t[:4]}-{t[4:6]}-{t[6:]}"
    if len(t) == 4 and t.isdigit():
        return t
    return None


def parse_mark(rec: Mapping) -> dict:
    """One NDE record as typed fields."""
    pos_datum = str(rec.get("posDatum", "")).strip()
    return {
        "pid": str(rec["pid"]).strip(),
        "name": str(rec.get("name", "")).strip(),
        "lon": _num(rec.get("lon")),
        "lat": _num(rec.get("lat")),
        "position_datum": pos_datum,
        "orthometric_height_m": _num(rec.get("orthoHt")),
        "vertical_datum": str(rec.get("vertDatum", "")).strip(),
        "vertical_source": str(rec.get("vertSource", "")).strip(),
        "vertical_order": str(rec.get("vertOrder", "")).strip() or None,
        "vertical_class": str(rec.get("vertClass", "")).strip() or None,
        "ellipsoid_height_m": _num(rec.get("ellipHeight")),
        "ellipsoid_epoch": str(rec.get("epoch", "")).strip() or None,
        "setting": str(rec.get("setting", "")).strip(),
        "setting_class": setting_class(rec.get("setting")),
        "stability": str(rec.get("stability", "")).strip() or None,
        "condition": str(rec.get("condition", "")).strip(),
        "last_recovered": _date(rec.get("lastRecovered")),
    }


def usable(mark: Mapping) -> bool:
    """An adjusted (leveled) PRVD02 height on a mark that was found in usable condition."""
    return (mark["vertical_datum"] == "PRVD02" and mark["vertical_source"] == LEVELED_SOURCE
            and mark["orthometric_height_m"] is not None and mark["lon"] is not None and mark["lat"] is not None
            and mark["condition"].upper() not in EXCLUDED_CONDITIONS)


def events_since(last_recovered: str | None, events: Iterable[Mapping]) -> list[str]:
    """Event ids dated after the mark was last recovered (all of them if it never was)."""
    return [e["event_id"] for e in events if last_recovered is None or e["date"] > last_recovered]


def slope_deg(window: np.ndarray, cell_m: float = 1.0) -> float | None:
    """Horn slope at the centre of a 3 x 3 window of heights."""
    z = np.asarray(window, dtype="float64")
    if z.shape != (3, 3) or not np.isfinite(z).all():
        return None
    dzdx = ((z[0, 2] + 2 * z[1, 2] + z[2, 2]) - (z[0, 0] + 2 * z[1, 0] + z[2, 0])) / (8 * cell_m)
    dzdy = ((z[2, 0] + 2 * z[2, 1] + z[2, 2]) - (z[0, 0] + 2 * z[0, 1] + z[0, 2])) / (8 * cell_m)
    return round(float(np.degrees(np.arctan(np.hypot(dzdx, dzdy)))), 2)


def differences(mark: Mapping) -> dict:
    """DEM minus benchmark, both surveys; the 2018 DEM also on a GEOID18 basis."""
    h = mark["orthometric_height_m"]
    d18, d24, dn = mark.get("dem_2018_m"), mark.get("dem_d24_m"), mark.get("geoid12b_minus_geoid18_m")
    on18 = None if None in (d18, dn) else d18 + dn
    out = {
        "d24_minus_benchmark_m": None if d24 is None else round(d24 - h, 3),
        "dem_2018_minus_benchmark_as_published_m": None if d18 is None else round(d18 - h, 3),
        "dem_2018_minus_benchmark_on_geoid18_m": None if on18 is None else round(on18 - h, 3),
    }
    eh, n12, n18 = mark.get("ellipsoid_height_m"), mark.get("geoid12b_m"), mark.get("geoid18_m")
    if eh is not None and mark.get("position_datum") == "NAD 83(2011)" and None not in (n12, n18):
        n_obs = eh - h
        out.update({"observed_geoid_height_m": round(n_obs, 3),
                    "observed_minus_geoid12b_m": round(n_obs - n12, 3),
                    "observed_minus_geoid18_m": round(n_obs - n18, 3)})
    return out


DIFF_KEYS = ("d24_minus_benchmark_m", "dem_2018_minus_benchmark_as_published_m", "dem_2018_minus_benchmark_on_geoid18_m")


def summary(marks: list[Mapping]) -> dict:
    def block(sample: list[Mapping]) -> dict:
        both = [m for m in sample if m.get("d24_minus_benchmark_m") is not None
                and m.get("dem_2018_minus_benchmark_on_geoid18_m") is not None]
        out = {k.removesuffix("_m"): summarize([m[k] for m in both]) for k in DIFF_KEYS}
        out["d24_minus_2018_on_geoid18"] = summarize([m["d24_minus_benchmark_m"] - m["dem_2018_minus_benchmark_on_geoid18_m"]
                                                      for m in both])
        out["marks"] = len(both)
        return out

    use = [m for m in marks if m["usable"]]
    ground = [m for m in use if m["setting_class"] == "ground"]
    geoid = [m for m in use if "observed_geoid_height_m" in m]
    return {
        "marks_returned": len(marks),
        "prvd02_marks": sum(m["vertical_datum"] == "PRVD02" for m in marks),
        "usable_marks": len(use),
        "usable_by_setting_class": {c: sum(m["setting_class"] == c for m in use) for c in ("ground", "raised", "unclassified")},
        "ground": block(ground),
        "ground_low_slope": block([m for m in ground if m.get("slope_d24_deg") is not None and m["slope_d24_deg"] < 5.0]),
        "all_usable": block(use),
        "ground_by_site": {s: block([m for m in ground if m["site_id"] == s])
                           for s in sorted({m["site_id"] for m in ground})},
        "geoid_check": {
            "marks": len(geoid),
            "observed_minus_geoid12b": summarize([m["observed_minus_geoid12b_m"] for m in geoid]),
            "observed_minus_geoid18": summarize([m["observed_minus_geoid18_m"] for m in geoid]),
        },
    }


# -- I/O ---------------------------------------------------------------------------

def _get(url: str, attempts: int = 4) -> bytes:
    req = urllib.request.Request(url)
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(req, context=_ssl(), timeout=120) as r:
                return r.read()
        except OSError:
            if attempt == attempts:
                raise
            time.sleep(3 * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def query_box(site_id: str, box: list[float]) -> tuple[dict, list[dict]]:
    w, s, e, n = box
    url = f"{NDE_BOUNDS}?{urllib.parse.urlencode({'minlat': s, 'maxlat': n, 'minlon': w, 'maxlon': e})}"
    body = _get(url)
    records = json.loads(body)
    return {"site_id": site_id, "url": url, "marks": len(records), "sha256": hashlib.sha256(body).hexdigest()}, records


def _slope_at(urls: list[str], lon: float, lat: float) -> float | None:
    import rasterio
    from pyproj import Transformer
    from rasterio.windows import Window

    for u in urls:
        with rasterio.open("/vsicurl/" + u) as src:
            x, y = Transformer.from_crs("EPSG:6318", src.crs, always_xy=True).transform(lon, lat)
            b = src.bounds
            if not (b.left <= x <= b.right and b.bottom <= y <= b.top):
                continue
            r, c = src.index(x, y)
            z = src.read(1, window=Window(c - 1, r - 1, 3, 3), boundless=True, fill_value=np.nan).astype("float64")
            if src.nodata is not None:
                z[z == src.nodata] = np.nan
            s = slope_deg(z, abs(src.res[0]))
            if s is not None:
                return s
    return None


def measure(marks: list[dict], events: list[Mapping], differed: list[str] | None = None) -> list[dict]:
    """DEM, slope and geoid values at each usable mark; ``differed`` collects the marks whose TNM answers differed."""
    import rasterio

    _gdal_env()
    grids = {k: rasterio.open("/vsicurl/" + u) for k, u in GEOID_GRIDS.items()}
    grid_lock = threading.Lock()  # the geoid grid handles are shared by the threads; GDAL handles are not thread-safe

    def one(m: dict) -> dict:
        m["events_since_last_recovery"] = events_since(m["last_recovered"], events)
        if not m["usable"]:
            return m
        lon, lat = m["lon"], m["lat"]
        u18, u24, answers_differed = tnm_tiles_union(lon, lat)
        if answers_differed and differed is not None:
            differed.append(m["pid"])
        h18, k18 = _dem_value(u18, lon, lat)
        h24, k24 = _dem_value(u24, lon, lat)
        with grid_lock:
            n12 = sample_raster(grids["GEOID12B"], lon % 360, lat)
            n18 = sample_raster(grids["GEOID18"], lon % 360, lat)
        m.update({
            "dem_2018_m": None if h18 is None else round(h18, 3), "tiles_2018": k18,
            "dem_d24_m": None if h24 is None else round(h24, 3), "tiles_d24": k24,
            "slope_d24_deg": _slope_at(u24, lon, lat),
            "geoid12b_m": None if n12 is None else round(n12, 4), "geoid18_m": None if n18 is None else round(n18, 4),
            "geoid12b_minus_geoid18_m": None if None in (n12, n18) else round(n12 - n18, 4),
        })
        m.update(differences(m))
        return m

    with ThreadPoolExecutor(6) as pool:
        return list(pool.map(one, marks))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--receipt-dir", default=None)
    args = p.parse_args(argv)
    generated = time.strftime("%Y-%m-%d")
    out = Path(args.receipt_dir) if args.receipt_dir else REPO_ROOT / "evidence" / "dem_sources" / f"ngs_benchmarks_{generated}"
    out.mkdir(parents=True, exist_ok=True)

    boxes = [(s["site_id"], s["box_nad83"]) for s in json.loads(COMPARISON_RECEIPT.read_text())["sites"]]
    events = json.loads(CATALOG_PATH.read_text(encoding="utf-8")).get("events", [])
    queries, marks, seen = [], [], set()
    for site_id, box in boxes:
        q, records = query_box(site_id, box)
        queries.append(q)
        print(f"{site_id}: {q['marks']} marks", flush=True)
        for rec in records:
            m = parse_mark(rec)
            if m["pid"] in seen:
                continue
            seen.add(m["pid"])
            m["site_id"] = site_id
            m["usable"] = usable(m)
            marks.append(m)
    differed: list[str] = []
    marks = measure(marks, events, differed)
    receipt = {
        "generated": generated,
        "source": {
            "api": NDE_BOUNDS,
            "queries": queries,
            "boxes_from": str(COMPARISON_RECEIPT.relative_to(REPO_ROOT)),
            "client": NDE_CLIENT_NOTE,
            "note": ("NGS Data Explorer records. orthoHt is the published PRVD02 height; vertSource ADJUSTED means it "
                     "comes from the leveling adjustment, not from GNSS through a geoid. Positions are in each mark's "
                     "posDatum (mostly NAD 83(1986)), used as NAD 83(2011): the horizontal difference is under a metre."),
        },
        "selection": {
            "vertical_datum": "PRVD02", "vertical_source": LEVELED_SOURCE,
            "excluded_conditions": sorted(EXCLUDED_CONDITIONS),
            "ground_settings": {str(k): v for k, v in GROUND_SETTINGS.items()},
            "raised_settings": {str(k): v for k, v in RAISED_SETTINGS.items()},
        },
        "geoid_grids": GEOID_GRIDS,
        "dem_sampling": (f"DEM and geoid grids: {DEM_SAMPLING}. Slope is Horn 3x3 around the D24 pixel holding the "
                         "mark. 2018 on GEOID18 = DEM + (GEOID12B - GEOID18)."),
        "tnm_lookups": {"answers_per_lookup": TNM_ANSWERS, "marks_where_answers_differed": sorted(differed)},
        "summary": summary(marks),
        "marks": marks,
    }
    (out / "benchmarks.json").write_text(json.dumps(receipt, indent=2) + "\n")
    s = receipt["summary"]
    print(json.dumps({k: s[k] for k in ("usable_marks", "usable_by_setting_class", "ground", "geoid_check")}, indent=2))
    print(f"receipt -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
