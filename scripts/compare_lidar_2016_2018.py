#!/usr/bin/env python3
"""Compare the 2016 and 2018 3DEP lidar DEMs on flat, open, stable ground.

The 2016 Commonwealth of Puerto Rico lidar (TNM project PR_PuertoRico_2015, flown
2015-09-19 to 2017-03-16) and the 2018 Hurricane Maria lidar (PR_PRVI_A..H_2018) are
both PRVD02 heights through GEOID12B, so their difference needs no geoid shift.
They bracket Hurricane Maria. On ground that neither vegetation nor the storm should
have changed, the difference is the offset between the surveys; under canopy it also
holds ground-classification and real change.

Two samples:

- **Checkpoints.** USGS's 91 D24 NVA checkpoints (surveyed 2024 on PRVD02 through
  GEOID18), already sampled in the 2018 and D24 DEMs
  (``evidence/dem_sources/3dep_vertical_realization_2026-12-15/checkpoints.json``).
  The 2016 OPR DEM is sampled at each (bilinear), and both older surveys are also put
  on a GEOID18 basis (+ GEOID12B - GEOID18) to compare with the checkpoint height.
- **Site cores.** A 3 x 3 km core at each comparison site's centre, on the 2018 tile's
  own 1 m UTM grid. The 2016 OPR DEM (EPSG:6566) is warped onto it bilinearly; the
  D24 DEM is read on it as a control. Pixels count as open, flat ground when:

  - Horn slope is under 2 degrees in both 2016 and 2018;
  - ESA WorldCover 2021 (v200, 10 m) is grassland, cropland or bare / sparse
    vegetation, and every pixel within 10 m is too (the class mask is eroded with a
    21 x 21 pixel square);
  - all three surveys have a value.

  Flat tree cover and flat built-up land are reported as contrast rows. Flat land (all
  three classes) is also split by the 2016 OPR tile each pixel's 2016 value came from:
  a level that moves from tile to tile in 2016 - 2018 but not in D24 - 2018 belongs to
  the 2016 survey.

    python scripts/compare_lidar_2016_2018.py select   # record each core's 2016 OPR tiles in the tile config
    python scripts/compare_lidar_2016_2018.py run      # receipt under evidence/dem_sources/lidar_2016_vs_2018_<date>/

2016 tiles are downloaded to ``outputs/lidar_2016_vs_2018/`` (git-ignored), hashed,
used and deleted. The 2018, D24 and WorldCover rasters are read as windows over HTTP.
No raster is committed.
"""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.check_3dep_vertical_realization import (  # noqa: E402
    DEM_SAMPLING,
    GEOID_GRIDS,
    TNM_ANSWERS,
    TNM_API,
    _dem_value,
    _gdal_env,
    _request,
    sample_raster,
    tnm_items,
)
from scripts.run_dem_vs_3dep_lidar import download, summarize  # noqa: E402

CONFIG_PATH = REPO_ROOT / "data_sources" / "elevation" / "lidar_comparison_tiles.json"
CATALOG_PATH = REPO_ROOT / "data_sources" / "elevation" / "dem_platform_catalog.yml"
CHECKPOINTS = REPO_ROOT / "evidence" / "dem_sources" / "3dep_vertical_realization_2026-12-15" / "checkpoints.json"
STATEMENTS_2016 = REPO_ROOT / "evidence" / "dem_sources" / "3dep_vertical_realization_2026-11-30" / "geoid_statements_2016.json"
WORK_DIR = REPO_ROOT / "outputs" / "lidar_2016_vs_2018"

OPR_DATASET = "Original Product Resolution (OPR) Digital Elevation Model (DEM)"
PROJECT_2016 = "PR_PuertoRico_2015"
PRODUCT_2016 = "usgs_3dep_opr_pr_puertorico_2015"
PRODUCT_2018 = "usgs_3dep_1m_pr_prvi_2018"
DEM_XML_2016 = "best_use_xml/USGS_Puerto_Rico_DEM.xml"
WORLDCOVER = "https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif"

CORE_PX = 3000          # 3 x 3 km at 1 m
MAX_SLOPE_DEG = 2.0
EROSION_PX = 10         # 10 m at 1 m
GEOID_STEP_PX = 100     # geoid grids sampled every 100 m, then interpolated
BEYOND_M = 0.5
TILE_MIN_PX = 10_000    # a 2016 tile counts toward the per-tile spread with at least 1 ha of open or built-up flat ground
CLASS_MIN_PX = 2_000    # a class needs 0.2 ha in a tile for the tile's open vs built-up gap
NEAR_KM = 15.0          # checkpoints this close to a site centre are reported with the site
CLASSES = ("open_flat", "tree_cover_flat", "built_up_flat")
DIFFERENCES = ("dem_2016_minus_2018", "d24_minus_2018_on_geoid18", "dem_2016_minus_d24_on_geoid18")
# The 2018 and D24 tiles label their grid EPSG:26919 or 26920 (NAD83 / UTM 19N or 20N) but
# hold NAD83(2011) positions. The core uses the NAD83(2011) UTM CRS of the same zone, with the
# same coordinates, so warping the 2016 tiles (EPSG:6566, NAD83(2011)) onto it is a change of
# projection only, with no step between the two NAD83 labels. EPSG has no NAD83(2011) / UTM
# zone 20N; ESRI:102045 is that CRS.
CORE_CRS = {19: "EPSG:6348", 20: "ESRI:102045"}
GRID_ZONE = {"EPSG:26919": 19, "EPSG:6348": 19, "EPSG:26920": 20, "ESRI:102045": 20}
OPEN_CLASSES = {30: "grassland", 40: "cropland", 60: "bare / sparse vegetation"}
CONTRAST_CLASSES = {10: "tree cover", 50: "built-up"}


# -- pure helpers (unit-tested) ---------------------------------------------------

def core_window(transform: Sequence[float], width: int, height: int, cx: float, cy: float,
                size_px: int = CORE_PX) -> dict:
    """A size_px square of a north-up grid centred on (cx, cy), moved inside the grid if needed.

    ``transform`` is an affine 6-tuple (a, b, c, d, e, f). Returns the window offsets,
    the window's own transform and its bounds (left, bottom, right, top).
    """
    a, _, c, _, e, f = transform[:6]
    if size_px > min(width, height):
        raise ValueError("core larger than the grid")
    col = int(round((cx - c) / a - size_px / 2))
    row = int(round((cy - f) / e - size_px / 2))
    col_c, row_c = min(max(col, 0), width - size_px), min(max(row, 0), height - size_px)
    left, top = c + col_c * a, f + row_c * e
    return {"col_off": col_c, "row_off": row_c, "size_px": size_px, "moved_px": [col_c - col, row_c - row],
            "transform": [a, 0.0, left, 0.0, e, top],
            "bounds": [left, top + e * size_px, left + a * size_px, top]}


def worldcover_tile(lon: float, lat: float) -> str:
    """ESA WorldCover 3 x 3 degree tile name, by its south-west corner (N18W069 covers 18-21 N, 66-69 W)."""
    la, lo = int(math.floor(lat / 3.0) * 3), int(math.floor(lon / 3.0) * 3)
    return f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"


def horn_slope(z: np.ndarray, cell_m: float = 1.0) -> np.ndarray:
    """Horn slope in degrees; NaN on the outer ring and wherever one of the eight neighbours is a gap."""
    z = np.asarray(z, dtype="float64")
    out = np.full(z.shape, np.nan)
    if min(z.shape) < 3:
        return out
    a, b, c = z[:-2, :-2], z[:-2, 1:-1], z[:-2, 2:]
    d, f = z[1:-1, :-2], z[1:-1, 2:]
    g, h, i = z[2:, :-2], z[2:, 1:-1], z[2:, 2:]
    dzdx = ((c + 2 * f + i) - (a + 2 * d + g)) / (8 * cell_m)
    dzdy = ((g + 2 * h + i) - (a + 2 * b + c)) / (8 * cell_m)
    out[1:-1, 1:-1] = np.degrees(np.arctan(np.hypot(dzdx, dzdy)))
    return out


def erode(mask: np.ndarray, radius: int) -> np.ndarray:
    """True where every pixel of the (2r+1) square around it is True; outside the array counts as False."""
    m = np.asarray(mask, dtype=bool)
    if radius <= 0:
        return m.copy()
    k = 2 * radius + 1
    pad = np.pad(m, radius, constant_values=False)
    s = np.zeros((pad.shape[0] + 1, pad.shape[1] + 1), dtype=np.int64)
    s[1:, 1:] = pad.cumsum(0, dtype=np.int64).cumsum(1)
    return (s[k:, k:] - s[:-k, k:] - s[k:, :-k] + s[:-k, :-k]) == k * k


def class_mask(cover: np.ndarray, classes: Sequence[int], radius: int = EROSION_PX) -> np.ndarray:
    return erode(np.isin(cover, list(classes)), radius)


def lattice(n: int, step: int) -> np.ndarray:
    """Pixel indices 0, step, 2*step, ... and always the last one."""
    idx = list(range(0, n, step))
    if idx[-1] != n - 1:
        idx.append(n - 1)
    return np.asarray(idx)


def interp_lattice(coarse: np.ndarray, rows: np.ndarray, cols: np.ndarray, height: int, width: int) -> np.ndarray:
    """Bilinear interpolation of values given at lattice (rows x cols) onto every pixel."""
    fy = np.interp(np.arange(height), rows, np.arange(len(rows)))
    fx = np.interp(np.arange(width), cols, np.arange(len(cols)))
    y0 = np.clip(np.floor(fy).astype(int), 0, len(rows) - 2)
    x0 = np.clip(np.floor(fx).astype(int), 0, len(cols) - 2)
    ty, tx = (fy - y0)[:, None], (fx - x0)[None, :]
    v00, v01 = coarse[np.ix_(y0, x0)], coarse[np.ix_(y0, x0 + 1)]
    v10, v11 = coarse[np.ix_(y0 + 1, x0)], coarse[np.ix_(y0 + 1, x0 + 1)]
    return (v00 * (1 - tx) + v01 * tx) * (1 - ty) + (v10 * (1 - tx) + v11 * tx) * ty


def stats(diff) -> dict:
    d = np.asarray(diff, dtype="float64")
    d = d[np.isfinite(d)]
    out = summarize(d)
    if d.size:
        out[f"beyond_{BEYOND_M:g}m_percent"] = round(100.0 * float((np.abs(d) > BEYOND_M).mean()), 2)
    return out


def first_owner(arrays: list[np.ndarray]) -> np.ndarray:
    """Index of the first array with a value at each pixel (-1 where none): the 2016 tile each core pixel comes from."""
    owner = np.full(arrays[0].shape, -1, dtype="int16")
    for i, a in enumerate(arrays):
        owner[(owner < 0) & np.isfinite(a)] = i
    return owner


def _median(values: np.ndarray) -> float | None:
    v = values[np.isfinite(values)]
    return round(float(np.median(v)), 3) if v.size else None


def tile_breakdown(owner: np.ndarray, mask: np.ndarray, diffs: Mapping[str, np.ndarray], names: Sequence[str],
                   pair: Mapping[str, np.ndarray] | None = None, min_px: int = TILE_MIN_PX,
                   class_min_px: int = CLASS_MIN_PX) -> dict:
    """Medians of each difference on ``mask`` per 2016 tile, and their range over tiles with at least ``min_px`` pixels.

    A shift that one survey carries across a whole site moves every tile alike; a shift
    that varies from tile to tile in 2016 - 2018 but not in D24 - 2018 belongs to 2016.

    ``pair`` holds two class masks (first, second). Each tile then also gets the first
    difference's median on each class and, where both classes have ``class_min_px``
    pixels, the gap second - first. A gap near zero inside tiles, while the site-wide
    classes differ, means the classes differ by where they lie, not by what covers them.
    """
    first_diff = next(iter(diffs.values()))
    tiles = []
    for i, name in enumerate(names):
        m = mask & (owner == i)
        t = {"tile": name, "pixels": int(m.sum()), **{f"{k}_median_m": _median(d[m]) for k, d in diffs.items()}}
        if pair:
            meds = []
            for cls, cm in pair.items():
                cm = cm & (owner == i)
                t[f"{cls}_px"] = int(cm.sum())
                t[f"{cls}_median_m"] = _median(first_diff[cm])
                meds.append(t[f"{cls}_median_m"] if t[f"{cls}_px"] >= class_min_px else None)
            t["class_gap_m"] = None if None in meds else round(meds[1] - meds[0], 3)
        tiles.append(t)
    counted = [t for t in tiles if t["pixels"] >= min_px]

    def span(key: str) -> list[float] | None:
        v = [t[key] for t in counted if t[key] is not None]
        return [min(v), max(v)] if v else None

    out = {"min_px": min_px, "tiles_counted": len(counted), **{f"{k}_range_m": span(f"{k}_median_m") for k in diffs}}
    if pair:
        gaps = [t["class_gap_m"] for t in tiles if t["class_gap_m"] is not None]
        out["class_gap"] = {"classes": list(pair), "of": next(iter(diffs)), "class_min_px": class_min_px,
                            "tiles": len(gaps), "median_m": round(float(np.median(gaps)), 3) if gaps else None}
    out["tiles"] = tiles
    return out


def nearby_checkpoints(points: Sequence[Mapping], lon: float, lat: float, radius_km: float = NEAR_KM) -> dict:
    """The checkpoints with a 2016 value within ``radius_km`` of a site centre, and their medians."""
    def km(p: Mapping) -> float:
        return math.hypot((p["lon"] - lon) * 111.32 * math.cos(math.radians((p["lat"] + lat) / 2)), (p["lat"] - lat) * 110.57)

    near = [p for p in points if p.get("dem_2016_m") is not None and km(p) <= radius_km]
    keys = ("dem_2016_minus_2018_m", "dem_2016_minus_checkpoint_on_geoid18_m", "dem_2018_minus_checkpoint_on_geoid18_m")
    return {"radius_km": radius_km, "points": len(near), "ids": [p["id"] for p in near],
            **{k[:-2] + "_median_m": (round(float(np.median([p[k] for p in near])), 3) if near else None) for k in keys}}


def pooled_tiles(sites: list[Mapping]) -> dict:
    """The spread of per-tile medians over every site: how far the level moves from one 2016 tile to the next."""
    counted = [t for s in sites for t in s["by_2016_tile"]["tiles"] if t["pixels"] >= s["by_2016_tile"]["min_px"]]
    return {"tiles": len(counted), **{f"{k}_tile_medians": stats([t[f"{k}_median_m"] for t in counted]) for k in DIFFERENCES}}


def checkpoint_differences(point: Mapping, dem_2016: float | None) -> dict:
    """2016 against 2018 (both GEOID12B) and against the checkpoint (GEOID18 basis).

    The 2016 height is rounded to the millimetre first, so each difference follows from
    the values the receipt records.
    """
    d18, dn, cp = point.get("dem_2018_m"), point.get("geoid12b_minus_geoid18_m"), point["checkpoint_prvd02_m"]
    dem_2016 = None if dem_2016 is None else round(dem_2016, 3)
    return {
        "dem_2016_m": dem_2016,
        "dem_2016_minus_2018_m": None if None in (dem_2016, d18) else round(dem_2016 - d18, 3),
        "dem_2016_minus_checkpoint_on_geoid18_m": None if None in (dem_2016, dn) else round(dem_2016 + dn - cp, 3),
        "dem_2018_minus_checkpoint_on_geoid18_m": None if None in (d18, dn) else round(d18 + dn - cp, 3),
    }


def checkpoint_summary(points: list[Mapping]) -> dict:
    both = [p for p in points if p.get("dem_2016_minus_2018_m") is not None
            and p.get("dem_2016_minus_checkpoint_on_geoid18_m") is not None]
    return {
        "points": len(points),
        "points_with_2016_and_2018": len(both),
        "dem_2016_minus_2018": stats([p["dem_2016_minus_2018_m"] for p in both]),
        "dem_2016_minus_checkpoint_on_geoid18": stats([p["dem_2016_minus_checkpoint_on_geoid18_m"] for p in both]),
        "dem_2018_minus_checkpoint_on_geoid18": stats([p["dem_2018_minus_checkpoint_on_geoid18_m"] for p in both]),
    }


# -- tile selection ----------------------------------------------------------------

def _head(url: str) -> dict:
    with _request(url, method="HEAD") as r:
        return {"etag": (r.headers.get("ETag") or "").strip('"') or None,
                "last_modified": r.headers.get("Last-Modified"),
                "content_length": int(r.headers.get("Content-Length") or 0) or None}


def _opr_2016(w: float, s: float, e: float, n: float) -> list[dict]:
    items = tnm_items({"datasets": OPR_DATASET, "prodFormats": "GeoTIFF", "max": "200", "bbox": f"{w},{s},{e},{n}"})
    return sorted((it for it in items if f"/{PROJECT_2016}/" in str(it.get("downloadURL", ""))
                   and str(it["downloadURL"]).endswith(".tif")), key=lambda it: it["downloadURL"])


def _datum_2016() -> dict:
    files = json.loads(STATEMENTS_2016.read_text())["usgs_deliverables"]["files"]
    dem = next(f for f in files if f["url"].endswith(DEM_XML_2016))
    if "Vertical Datum of 2002" not in dem["altdatum"] or "Geoid12B" not in dem["altdatum"].replace(" ", ""):
        raise RuntimeError(f"2016 DEM metadata no longer states PRVD02 / GEOID12B: {dem['altdatum']}")
    return dem


def select(config: dict) -> dict:
    import rasterio
    from pyproj import Transformer

    _gdal_env()
    dem = _datum_2016()
    for site in config["sites"]:
        ref = site["lidar_2018"][0]["url"]
        with rasterio.open("/vsicurl/" + ref) as src:
            label, t, width, height = f"EPSG:{src.crs.to_epsg()}", src.transform, src.width, src.height
        if GRID_ZONE.get(label) != site["utm_zone"]:
            raise RuntimeError(f"{site['site_id']}: 2018 grid is {label}, expected UTM zone {site['utm_zone']}N")
        epsg = CORE_CRS[site["utm_zone"]]
        lon, lat = site["centre_lon_lat"]
        cx, cy = Transformer.from_crs("EPSG:6318", epsg, always_xy=True).transform(lon, lat)
        core = core_window(tuple(t)[:6], width, height, cx, cy)
        left, bottom, right, top = core["bounds"]
        lons, lats = Transformer.from_crs(epsg, "EPSG:6318", always_xy=True).transform(
            [left, right, right, left], [bottom, bottom, top, top])
        box = [round(min(lons), 6), round(min(lats), 6), round(max(lons), 6), round(max(lats), 6)]
        parts = []
        for it in _opr_2016(*box):
            url = it["downloadURL"]
            parts.append({
                "project": PROJECT_2016,
                "title": it.get("title"),
                "url": url,
                "metadata_url": it.get("metaUrl"),
                "size_bytes": it.get("sizeInBytes"),
                "publication_date": it.get("publicationDate"),
                "head": _head(url),
                "stated_vertical_datum": "PRVD02",
                "stated_vertical_datum_text": dem["altdatum"],
                "project_vertical_datum": "PRVD02",
                "stated_geoid": "GEOID12B",
                "project_datum_text": dem["altdatum"],
                "project_metadata_url": dem["url"],
            })
        site["core_2016_vs_2018"] = {"crs": epsg, "utm_zone": site["utm_zone"], "grid_of": ref, "grid_crs_label": label,
                                     **core, "box_nad83": box}
        site["lidar_2016"] = parts
        print(f"{site['site_id']}: {len(parts)} OPR tiles, core moved {core['moved_px']} px", flush=True)
    config["lidar_2016_survey"] = (f"{PROJECT_2016} (2016 Commonwealth of Puerto Rico Project Lidar, collected "
                                   f"{dem['begdate'][:4]}-{dem['begdate'][4:6]}-{dem['begdate'][6:]} to "
                                   f"{dem['enddate'][:4]}-{dem['enddate'][4:6]}-{dem['enddate'][6:]}): "
                                   "Original Product Resolution DEM tiles over each site's 3 x 3 km core")
    config["lidar_2016_selection_query"] = (f"{TNM_API}?datasets={OPR_DATASET}&prodFormats=GeoTIFF&bbox=<core_2016_vs_2018.box_nad83>, "
                                            f"kept where downloadURL is under /{PROJECT_2016}/")
    config["lidar_2016_selected"] = time.strftime("%Y-%m-%d")
    config["lidar_2016_datum_source"] = (f"{dem['url']} (ETag {dem['etag']}), altdatum '{dem['altdatum']}', read "
                                         f"{json.loads(STATEMENTS_2016.read_text())['generated']} "
                                         "(evidence/dem_sources/3dep_vertical_realization_2026-11-30/geoid_statements_2016.json); "
                                         "the tiles' ScienceBase items state no vertical datum")
    return config


# -- comparison ----------------------------------------------------------------------

def _on_core(url: str, core: Mapping, crs: str, resampling: str, local: Path | None = None) -> np.ndarray:
    """A raster resampled onto the core grid, NaN where it has no value."""
    import rasterio
    from affine import Affine
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    with rasterio.open(str(local) if local else "/vsicurl/" + url) as src:
        with WarpedVRT(src, crs=crs, transform=Affine(*core["transform"]), width=core["size_px"],
                       height=core["size_px"], resampling=getattr(Resampling, resampling),
                       src_nodata=src.nodata, nodata=np.nan, dtype="float32") as vrt:
            return vrt.read(1)


def _window(url: str, core: Mapping) -> np.ndarray:
    """The core read straight from a raster on the same UTM grid (2018, D24): no resampling."""
    import rasterio
    from rasterio.windows import Window

    a, _, left, _, e, top = core["transform"]
    with rasterio.open("/vsicurl/" + url) as src:
        if GRID_ZONE.get(f"EPSG:{src.crs.to_epsg()}") != core["utm_zone"] or (src.transform.a, src.transform.e) != (a, e):
            raise RuntimeError(f"{url}: not on the core's 1 m UTM zone {core['utm_zone']}N grid")
        col, row = (left - src.transform.c) / a, (top - src.transform.f) / e
        if abs(col - round(col)) > 0.01 or abs(row - round(row)) > 0.01:
            raise RuntimeError(f"{url}: grid offset from the core by more than 0.01 px")
        n = core["size_px"]
        z = src.read(1, window=Window(round(col), round(row), n, n), boundless=True, fill_value=np.nan).astype("float32")
        if src.nodata is not None:
            z[z == np.float32(src.nodata)] = np.nan
        z[z < -1e30] = np.nan
    return z


def _first_valid(arrays: list[np.ndarray]) -> np.ndarray:
    out = np.full(arrays[0].shape, np.nan, dtype="float32")
    for a in arrays:
        fill = np.isnan(out) & np.isfinite(a)
        out[fill] = a[fill]
    return out


def _geoid_shift(core: Mapping, crs: str) -> np.ndarray:
    """GEOID12B - GEOID18 on every core pixel, from a 100 m lattice."""
    import rasterio
    from pyproj import Transformer

    n = core["size_px"]
    a, _, left, _, e, top = core["transform"]
    idx = lattice(n, GEOID_STEP_PX)
    xs, ys = left + a * (idx + 0.5), top + e * (idx + 0.5)
    gx, gy = np.meshgrid(xs, ys)
    lons, lats = Transformer.from_crs(crs, "EPSG:6318", always_xy=True).transform(gx.ravel(), gy.ravel())
    with rasterio.open("/vsicurl/" + GEOID_GRIDS["GEOID12B"]) as g12, rasterio.open("/vsicurl/" + GEOID_GRIDS["GEOID18"]) as g18:
        vals = [sample_raster(g12, lo % 360, la) - sample_raster(g18, lo % 360, la) for lo, la in zip(lons, lats)]
    return interp_lattice(np.asarray(vals).reshape(len(idx), len(idx)), idx, idx, n, n)


def process_site(site: dict) -> tuple[dict, dict[str, np.ndarray], list[dict]]:
    from pyproj import Transformer

    core, sid = site["core_2016_vs_2018"], site["site_id"]
    crs = core["crs"]
    provenance: list[dict] = []
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=f"{sid}_", dir=WORK_DIR))
    try:
        z16_parts = []
        for part in site["lidar_2016"]:
            dest = tmp / part["url"].rsplit("/", 1)[-1]
            got = download(part["url"], dest)
            provenance.append({"survey": "2016", "project": PROJECT_2016, "read": "downloaded", **got,
                               "etag_matches_config": got["etag"] == part["head"]["etag"]})
            z16_parts.append(_on_core(part["url"], core, crs, "bilinear", local=dest))
            dest.unlink()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    z16, owner = _first_valid(z16_parts), first_owner(z16_parts)
    del z16_parts

    z18_parts = []
    for part in site["lidar_2018"]:
        head = _head(part["url"])
        provenance.append({"survey": "2018", "project": part["project"], "read": "core window over HTTP", "url": part["url"],
                           **head, "etag_matches_config": head["etag"] == part["head"]["etag"]})
        z18_parts.append(_window(part["url"], core))
    z18 = np.nanmean(np.stack(z18_parts), axis=0) if len(z18_parts) > 1 else z18_parts[0]
    del z18_parts
    d24 = site["lidar_d24"]
    head = _head(d24["url"])
    provenance.append({"survey": "d24", "project": d24["project"], "read": "core window over HTTP", "url": d24["url"],
                       **head, "etag_matches_config": head["etag"] == d24["head"]["etag"]})
    z24 = _window(d24["url"], core)

    lon0, lat0, lon1, lat1 = core["box_nad83"]
    tiles = sorted({worldcover_tile(lo, la) for lo in (lon0, lon1) for la in (lat0, lat1)})
    covers = []
    for tile in tiles:
        url = WORLDCOVER.format(tile=tile)
        provenance.append({"survey": "worldcover_2021_v200", "read": "core window over HTTP, nearest", "url": url, **_head(url)})
        covers.append(_on_core(url, core, crs, "nearest"))
    cover = np.nan_to_num(_first_valid(covers), nan=0).astype("uint8")
    del covers

    shift = _geoid_shift(core, crs)
    slope16, slope18 = horn_slope(z16), horn_slope(z18)
    flat = (slope16 < MAX_SLOPE_DEG) & (slope18 < MAX_SLOPE_DEG)
    valid = np.isfinite(z16) & np.isfinite(z18) & np.isfinite(z24)
    d1618 = (z16 - z18).astype("float32")
    d24c = (z24 - (z18 + shift)).astype("float32")
    d1624 = ((z16 + shift) - z24).astype("float32")
    masks = {
        "open_flat": flat & valid & class_mask(cover, OPEN_CLASSES),
        "tree_cover_flat": flat & valid & class_mask(cover, [10]),
        "built_up_flat": flat & valid & class_mask(cover, [50]),
    }
    diffs = dict(zip(DIFFERENCES, (d1618, d24c, d1624)))
    results, arrays = {}, {}
    for name, m in masks.items():
        results[name] = {"pixels": int(m.sum()), **{k: stats(d[m]) for k, d in diffs.items()}}
        arrays.update({f"{name}/{k}": d[m] for k, d in diffs.items()})
    results["open_flat"]["geoid12b_minus_geoid18"] = stats(shift[masks["open_flat"]])
    present = np.isfinite(z16) & np.isfinite(z18)
    classes, counts = np.unique(cover[present], return_counts=True)
    cx, cy = Transformer.from_crs("EPSG:6318", crs, always_xy=True).transform(*site["centre_lon_lat"])
    out = {
        "site_id": sid,
        "name": site.get("name"),
        "core_bounds": core["bounds"],
        "core_box_nad83": core["box_nad83"],
        "pixels_with_2016_and_2018": int(present.sum()),
        "worldcover_share_percent": {str(int(c)): round(100.0 * float(n) / float(present.sum()), 2)
                                     for c, n in zip(classes, counts)} if present.any() else {},
        "flat_share_percent": round(100.0 * float((flat & present).sum()) / max(int(present.sum()), 1), 2),
        "centre_utm": [round(cx, 1), round(cy, 1)],
        "results": results,
        "by_2016_tile": tile_breakdown(owner, masks["open_flat"] | masks["built_up_flat"], diffs,
                                       [p["url"].rsplit("/", 1)[-1] for p in site["lidar_2016"]],
                                       pair={"open_flat": masks["open_flat"], "built_up_flat": masks["built_up_flat"]}),
    }
    return out, arrays, provenance


def checkpoints() -> dict:
    import rasterio  # noqa: F401  (GDAL environment for /vsicurl/)

    _gdal_env()
    cp = json.loads(CHECKPOINTS.read_text())
    differed = []

    def one(p: dict) -> dict:
        lon, lat = p["lon"], p["lat"]
        # The TNM API at times answers with fewer items than it holds: take the union of several answers.
        answers = [[it["downloadURL"] for it in _opr_2016(lon - 0.0003, lat - 0.0003, lon + 0.0003, lat + 0.0003)]
                   for _ in range(TNM_ANSWERS)]
        if len({len(a) for a in answers}) > 1:
            differed.append(p["id"])
        urls = sorted({u for a in answers for u in a})
        h16, k16 = _dem_value(urls, lon, lat)
        return {"id": p["id"], "collected": p["collected"], "lon": lon, "lat": lat,
                "checkpoint_prvd02_m": p["checkpoint_prvd02_m"], "dem_2018_m": p["dem_2018_m"],
                "geoid12b_minus_geoid18_m": p["geoid12b_minus_geoid18_m"], "tiles_2016": k16,
                **checkpoint_differences(p, h16)}

    with ThreadPoolExecutor(6) as pool:
        points = list(pool.map(one, cp["points"]))
    return {"source": str(CHECKPOINTS.relative_to(REPO_ROOT)), "dem_sampling": DEM_SAMPLING,
            "tnm_lookups": {"answers_per_lookup": TNM_ANSWERS, "points_where_answers_differed": sorted(differed)},
            "summary": checkpoint_summary(points), "points": points}


def merge_policy() -> dict:
    from source_adapters.dem_platform.policy import evaluate_platform_mix

    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    by_id = {p["source_id"]: p for p in catalog["products"]}
    return evaluate_platform_mix([by_id[PRODUCT_2016], by_id[PRODUCT_2018]], catalog.get("events", [])).as_dict()


def run(config: dict, out: Path, only: set[str] | None = None) -> dict:
    _gdal_env()
    sites, pooled, provenance = [], {}, {}
    for site in config["sites"]:
        if only and site["site_id"] not in only:
            continue
        t0 = time.time()
        result, arrays, prov = process_site(site)
        sites.append(result)
        provenance[site["site_id"]] = prov
        for k, v in arrays.items():
            pooled.setdefault(k, []).append(v)
        r = result["results"]["open_flat"]
        print(f"{site['site_id']}: open flat {r['pixels']} px, 2016-2018 median "
              f"{r['dem_2016_minus_2018'].get('median_m')} m ({time.time() - t0:.0f} s)", flush=True)
    joined = {k: np.concatenate(v) if v else np.array([]) for k, v in pooled.items()}

    def site_medians(name: str, key: str = "dem_2016_minus_2018") -> list[float]:
        return [s["results"][name][key]["median_m"] for s in sites if s["results"][name]["pixels"]]

    pooled_out: dict = {name: {"pixels": int(joined[f"{name}/{DIFFERENCES[0]}"].size)} for name in CLASSES}
    for name in CLASSES:
        for k in DIFFERENCES:
            pooled_out[name][k] = stats(joined[f"{name}/{k}"])
            pooled_out[name][f"{k}_site_medians"] = site_medians(name, k)
    pooled_out["by_2016_tile"] = pooled_tiles(sites)
    cp = checkpoints()
    centres = {s["site_id"]: s["centre_lon_lat"] for s in config["sites"]}
    for s in sites:
        s["checkpoints_nearby"] = nearby_checkpoints(cp["points"], *centres[s["site_id"]])
    receipt = {
        "generated": time.strftime("%Y-%m-%d"),
        "surveys": {
            "2016": config["lidar_2016_survey"], "2016_datum": config["lidar_2016_datum_source"],
            "2018": config["reference_survey"], "d24": config["comparison_survey"],
        },
        "method": {
            "core": f"{CORE_PX} x {CORE_PX} pixels of the 2018 tile's 1 m grid at each site centre (tile config core_2016_vs_2018)",
            "resampling": ("2018 and D24 read on their own 1 m grid (the core is a window of it); 2016 OPR (EPSG:6566) "
                           "warped bilinearly onto it in NAD83(2011) UTM (EPSG:6348, or ESRI:102045 in zone 20); WorldCover 2021 nearest"),
            "open_flat": (f"Horn slope < {MAX_SLOPE_DEG:g} deg in 2016 and 2018; WorldCover 2021 v200 class in "
                          f"{sorted(OPEN_CLASSES)} ({', '.join(OPEN_CLASSES.values())}) over the whole "
                          f"{2 * EROSION_PX + 1} x {2 * EROSION_PX + 1} m square around the pixel; 2016, 2018 and D24 valid"),
            "contrast": ("same slope and erosion rules for WorldCover 10 (tree cover) and 50 (built-up); every class "
                         "also gets the D24 - 2018 control and 2016 - D24"),
            "by_2016_tile": (f"open and built-up flat ground (no water; tree cover left out because ground "
                             f"classification under canopy differs between the surveys) split by the 2016 OPR tile each "
                             f"pixel's 2016 value came from; ranges and the pooled spread count tiles with at least "
                             f"{TILE_MIN_PX} px. Each tile also has open and built-up medians of 2016 - 2018 and, "
                             f"where both have {CLASS_MIN_PX} px, the gap built-up - open"),
            "checkpoints_nearby": (f"the checkpoints with a 2016 value within {NEAR_KM:g} km of each site centre "
                                   "(equirectangular distance), with medians"),
            "datums": ("2016 and 2018 are both PRVD02 through GEOID12B and are differenced directly. D24 (GEOID18) is "
                       "compared with 2018 on a GEOID18 basis, D24 - (2018 + GEOID12B - GEOID18), and 2016 with D24 "
                       "the same way, (2016 + GEOID12B - GEOID18) - D24; the geoid grids "
                       f"sampled every {GEOID_STEP_PX} m and interpolated."),
            "geoid_grids": GEOID_GRIDS,
        },
        "merge_policy": merge_policy(),
        "pooled": pooled_out,
        "sites": sites,
        "checkpoints": cp,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "comparison.json").write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n")
    (out / "tiles_provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    return receipt


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("select", help="record each site core's 2016 OPR tiles in the tile config")
    r = sub.add_parser("run", help="compare and write the receipt")
    r.add_argument("--receipt-dir", default=None)
    r.add_argument("--sites", default="", help="comma-separated site ids (default: all; the receipt then covers only these)")
    args = p.parse_args(argv)
    config = json.loads(CONFIG_PATH.read_text())
    if args.command == "select":
        CONFIG_PATH.write_text(json.dumps(select(config), indent=2, ensure_ascii=False) + "\n")
        return 0
    out = Path(args.receipt_dir) if args.receipt_dir else (
        REPO_ROOT / "evidence" / "dem_sources" / f"lidar_2016_vs_2018_{time.strftime('%Y-%m-%d')}")
    receipt = run(config, out, {s for s in args.sites.split(",") if s} or None)
    print(json.dumps({"pooled": receipt["pooled"], "checkpoints": receipt["checkpoints"]["summary"]}, indent=2))
    print(f"receipt -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
