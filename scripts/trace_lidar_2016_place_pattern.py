#!/usr/bin/env python3
"""Whose is the 2016 lidar's place pattern: 2016's, 2018's, or the ground's?

The 2016 Commonwealth lidar sits off the 2018 3DEP lidar by an amount that follows place, not how
2016 was collected (``evidence/dem_sources/lidar_2016_flight_lines_2026-12-13``: place takes 95% of
the variance of 2016 - 2018 on shared 100 m cells; the same cell flown on other days or in the other
campaign agrees to 0.010 m). Three causes are left: errors of the 2016 survey that follow place (a
block adjustment to ground control after collection, say), errors of the 2018 survey that follow
place, or the ground moving between the surveys. A third survey separates them. With e the place
error of each survey and m the ground's vertical motion,

    2016 - 2018 = e16 - e18 - m(2016->2018)
    D24  - 2018 = e24 - e18 + m(2018->D24)

so an error of 2018's makes the two differences rise and fall together, an error of 2016's leaves
D24 - 2018 flat, and ground that keeps sinking or rising moves them in opposite directions. With the
three surveys' differences, each survey's tile-to-tile variance follows (the three-cornered hat):
var(e18) = cov(2016 - 2018, D24 - 2018), and the share of the 2016 - 2018 variance that is 2018's
is that covariance over var(2016 - 2018), the slope of D24 - 2018 on 2016 - 2018.

Method
  Tiles: the 3,137 tiles of the 2016 survey (1.5 km squares, NOAA 8630 names) whose 2016 - 2018
  median counted in the receipt above. That median is of the 2016 point cloud's kept ground points
  minus the 2018 DEM (``kept_median_m``; the point cloud agrees with the 2016 DEM to +0.001 m), so
  it is called lidar 2016 - 2018 here. A tile's name gives its square in EPSG:6566 (NAD83(2011) /
  Puerto Rico and Virgin Is.): y = 200,000 + 10 x the second four digits; x = 10 x the first four
  digits plus the 100 km held by the tile's own points (``tile_footprint``).
  Rasters: the 2018 1 m DEM (TNM projects PR_PRVI_A..H_2018; PRVD02 through GEOID12B) and the D24
  1 m DEM (PR_PuertoRicoUSVI_D24, flown 2023-12-27..2025-03-20; PRVD02 through GEOID18). Both are
  cut in the same 10 km tiles on the same 1 m UTM grid (x68y203 covers E 680-690 km, N 2020-2030
  km, with a 6 px buffer each side), so the two are read in the same windows, pixel for pixel, with
  no resampling. Where a 10 km tile has 2018 data from more than one project, the projects are
  taken in letter order and the first value counts. Each square is read in the UTM zone its name
  carries, and in the other zone if that gives under TILE_MIN pixels. Only each 10 km tile's inner
  10 x 10 km counts, so no pixel counts twice.
  Mask, as for the 2016 - 2018 tile medians: 2018 Horn slope under 2 degrees; ESA WorldCover 2021
  grassland, cropland, bare / sparse (30, 40, 60) or built-up (50), eroded by one 10 m cell; both
  surveys valid. The difference is taken on a GEOID18 basis, D24 - (2018 + N12B - N18), as in the
  site comparison (``scripts/compare_lidar_2016_2018.py``); grid positions and the geoid shift come
  from a lattice every NODE_PX pixels, interpolated.
  Per tile: the median, NMAD and mean of D24 - 2018, the 2018 project of each pixel, and the
  median per 100 m EPSG:6566 cell (the cells of the 2016 - 2018 segments; at least 30 pixels).
  GNSS: daily IGS20 positions of the stations inside the island box from the Nevada Geodetic
  Laboratory (UNR). Each tile's nearest station within GNSS_KM gives the vertical change from the
  tile's 2016 collection day (the day with most of its ground points) to the middle of the 2018
  window, and from there to the middle of the D24 window (medians of the days within
  GNSS_HALF_WINDOW_D of each epoch).
  Checkpoints: the 91 D24 NVA checkpoints (surveyed 2024), with the 2016 and 2018 DEMs already
  sampled at each (``evidence/dem_sources/lidar_2016_vs_2018_2026-12-15``) and D24
  (``evidence/dem_sources/3dep_vertical_realization_2026-12-15``), set against the tile they lie in.

  Tests (reported whatever they show; thresholds in VERDICT_RULE were fixed before the run):
    pairs      -- 2016 - 2018 against D24 - 2018 per tile and on shared 100 m cells: Spearman,
                  R squared, the slope of D24 - 2018 on 2016 - 2018 (2018's share) with bootstrap
                  intervals, and each survey's tile-to-tile spread (three-cornered hat);
    spread     -- tile-to-tile NMAD and separation curves of D24 - 2018 and of 2016 - D24;
    factors    -- omega squared of the 2018 project, the D24 part and 10 km cells; the D24 part 4/6
                  seam; the outer islands; height bands;
    motion     -- GNSS vertical change against the tile medians beside each station;
    checkpoints-- which survey's error at the checkpoints follows the tile medians.

Usage
    python scripts/trace_lidar_2016_place_pattern.py fetch [--workers 6] [--limit N] [--only TILE,...]
    python scripts/trace_lidar_2016_place_pattern.py gnss
    python scripts/trace_lidar_2016_place_pattern.py analyze

``fetch`` and ``gnss`` cache under ``outputs/lidar_2016_place_pattern/`` (git-ignored) and can be
rerun to resume. ``analyze`` writes ``attribution.json``, ``tiles.json``, ``gnss.json`` and
``tiles_provenance.json`` under ``evidence/dem_sources/lidar_2016_place_pattern_<date>/``, reading the
cache, the 2016 - 2018 receipt and the 2016 - 2018 flight-line cache
(``outputs/lidar_2016_flight_lines_noaa/tiles``, for the 100 m cells). No raster is kept.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.attribute_lidar_2016_offsets import (  # noqa: E402
    BOOT,
    CAMPAIGNS,
    KEEP_CLASSES,
    OUTLIER_NMAD,
    PAIR_CELL_MIN,
    PR_BBOX,
    SEED,
    SOURCE_CRS,
    TILE_MIN,
    WC_ERODE_CELLS,
    _q,
    _r3,
    _Rasters,
    _ssl,
    bilinear_many,
    cell_medians,
    cell_of,
    height_band,
    offset_by_distance,
    omega_squared,
    read_order,
    robust_keep,
    segment_stats,
    spearman,
    tile_offset_surfaces,
)
from scripts.check_3dep_vertical_realization import GEOID_GRIDS, _gdal_env  # noqa: E402
from scripts.compare_lidar_2016_2018 import (  # noqa: E402
    CORE_CRS,
    GRID_ZONE,
    MAX_SLOPE_DEG,
    WORLDCOVER,
    erode,
    horn_slope,
    lattice,
    worldcover_tile,
)

WORK_DIR = REPO_ROOT / "outputs" / "lidar_2016_place_pattern"
D_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_flight_lines_2026-12-13"
D_CACHE = REPO_ROOT / "outputs" / "lidar_2016_flight_lines_noaa" / "tiles"
C_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_vs_2018_2026-12-15" / "comparison.json"
CHECKPOINTS_D24 = REPO_ROOT / "evidence" / "dem_sources" / "3dep_vertical_realization_2026-12-15" / "checkpoints.json"
CATALOG_PATH = REPO_ROOT / "data_sources" / "elevation" / "dem_platform_catalog.yml"

TNM_BUCKET = "https://prd-tnm.s3.amazonaws.com"
DEM_1M_PREFIX = "StagedProducts/Elevation/1m/Projects/"
PROJECTS_2018 = tuple(f"PR_PRVI_{p}_2018" for p in "ABCDEFGH")
PROJECT_D24 = "PR_PuertoRicoUSVI_D24"
SOURCE_ID_2016 = "pr_commonwealth_lidar_2016"
SOURCE_ID_2018 = "usgs_3dep_1m_pr_prvi_2018"
SOURCE_ID_D24 = "usgs_3dep_1m_pr_puertoricousvi_d24"
USER_AGENT = "spiderweb-pr-lidar-2016-place-pattern/1.0"

TILE_M = 1500.0             # a 2016 tile is a 1.5 km square
USGS_TILE_M = 10_000.0      # a 1 m DEM tile's inner square
NODE_PX = 100               # positions and the geoid shift are computed every 100 px and interpolated
GRID_ALIGN_M = 0.01         # a D24 and a 2018 tile of one name must share their grid to this
# D24's work units (USGS WUBoundary layers, read 2026-12-15): part 1 is Vieques, 2 Mona, 3 Culebra, 5 the
# US Virgin Islands; the main island is parts 4 (west) and 6 (east), which meet on EPSG:6566 x = 199,000 m.
D24_WU_BOUNDARY = (f"{TNM_BUCKET}/StagedProducts/Elevation/metadata/{PROJECT_D24}/PR_PuertoRicoUSVI_{{part}}_D24/"
                   "spatial_metadata/USGS/USGS_PR_PuertoRicoUSVI_{part}_D24_WUBoundary.gpkg")
D24_SEAM_X = 199_000.0
D24_PART_OF_REGION = {"vieques": 1, "mona": 2, "culebra": 3}
SEAM_KM = 5.0               # tiles this close to the D24 part 4/6 seam are compared across it

UNR_STATIONS = "https://geodesy.unr.edu/NGLStationPages/llh.out"
UNR_TENV3 = "https://geodesy.unr.edu/gps_timeseries/IGS20/tenv3/IGS20/{station}.tenv3"
GNSS_KM = 10.0
GNSS_HALF_WINDOW_D = 15
GNSS_MIN_DAYS = 5
GNSS_STILL_M = 0.01         # a vertical change this small cannot make the 2016 - 2018 spread
# Station rates are taken before the 2019-12-28 M4.7 foreshock of the 2020-01-07 M6.4 Puerto Rico earthquake.
RATE_SPAN = (date(2015, 7, 1), date(2019, 12, 27))
MJD_EPOCH = date(1858, 11, 17)

# Fixed before the run. "share" is the slope of D24 - 2018 on 2016 - 2018 (cov / var of 2016 - 2018), the
# share of the 2016 - 2018 tile variance that recurs in D24 - 2018 (2018's, by the three-cornered hat).
VERDICT_RULE = {
    "2018": {"min_share": 0.5, "min_r2": 0.5, "max_nmad_ratio_2016_minus_d24": 0.5},
    "2016": {"max_abs_spearman": 0.2, "max_nmad_ratio_d24_minus_2018": 0.5},
    "ground motion": {"max_spearman": -0.3},
}

_THREAD = threading.local()


# -- pure helpers (unit-tested) ---------------------------------------------------

def tile_footprint(tile: str, x_hint: float) -> tuple[float, float, float, float]:
    """A 2016 tile's 1.5 km square in EPSG:6566, from its name and one position inside it.

    ``19QGA35504650``: y0 = 200,000 + 10 x 4650; x0 = 10 x 3550 plus the multiple of 100 km that puts
    ``x_hint`` (a point of the tile) inside. The names' letters do not fix that multiple.
    """
    digits = tile[-8:]
    de, dn = int(digits[:4]) * 10, int(digits[4:]) * 10
    k = math.floor((x_hint - de) / 100_000.0)
    x0, y0 = k * 100_000.0 + de, 200_000.0 + dn
    if not (x0 <= x_hint <= x0 + TILE_M):
        raise ValueError(f"{tile}: {x_hint} is not inside {x0}..{x0 + TILE_M}")
    return x0, y0, x0 + TILE_M, y0 + TILE_M


def usgs_index_bounds(ix: int, iy: int) -> tuple[float, float, float, float]:
    """The inner 10 km square (E0, N0, E1, N1) of the 1 m DEM tile ``x<ix>y<iy>`` in its UTM zone."""
    return ix * USGS_TILE_M, iy * USGS_TILE_M - USGS_TILE_M, ix * USGS_TILE_M + USGS_TILE_M, iy * USGS_TILE_M


def usgs_indices(bbox: Sequence[float]) -> list[tuple[int, int]]:
    """1 m DEM tile indices whose inner square overlaps ``bbox`` (E0, N0, E1, N1)."""
    e0, n0, e1, n1 = bbox
    xs = range(int(math.floor(e0 / USGS_TILE_M)), int(math.floor(e1 / USGS_TILE_M)) + 1)
    ys = range(int(math.floor(n0 / USGS_TILE_M)) + 1, int(math.floor(n1 / USGS_TILE_M)) + 2)
    out = []
    for ix in xs:
        for iy in ys:
            b = usgs_index_bounds(ix, iy)
            if b[0] < e1 and e0 < b[2] and b[1] < n1 and n0 < b[3]:
                out.append((ix, iy))
    return out


def parse_usgs_name(key: str) -> tuple[int | None, int, int] | None:
    """(zone, ix, iy) of a 1 m DEM key: ``USGS_1M_19_x68y203_...`` (D24) or ``USGS_1m_x68y203_...`` (2018, no zone)."""
    import re

    m = re.search(r"USGS_1[mM]_(?:(\d\d)_)?x(\d+)y(\d+)_", key)
    if not m:
        return None
    return (int(m.group(1)) if m.group(1) else None), int(m.group(2)), int(m.group(3))


def zone_of_index(ix: int) -> int:
    """UTM zone of a 1 m DEM tile over Puerto Rico from its easting index: zone 19 tiles are x61-x86, zone 20 x13-x33."""
    return 19 if ix >= 50 else 20


def region_of(lon: float, lat: float) -> str:
    """Which island a position is on: the main island, Vieques, Culebra, Mona or Desecheo."""
    if lon < -67.35:
        return "mona" if lat < 18.2 else "desecheo"
    if lon > -65.6 and lat < 18.2:
        return "vieques"
    if lon > -65.45 and lat > 18.25:
        return "culebra"
    return "main"


def d24_part(region: str, x: float) -> int | None:
    """D24 work unit: 1 Vieques, 2 Mona, 3 Culebra; on the main island 4 west and 6 east of x = 199,000 m."""
    if region == "main":
        return 4 if x < D24_SEAM_X else 6
    return D24_PART_OF_REGION.get(region)


def interp_lattice(values: np.ndarray, node_rows: np.ndarray, node_cols: np.ndarray,
                   rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Bilinear values at pixel (row, col) of a field known on a lattice of node rows x node cols."""
    rows, cols = np.asarray(rows, dtype="float64"), np.asarray(cols, dtype="float64")
    ri = np.clip(np.searchsorted(node_rows, rows, side="right") - 1, 0, len(node_rows) - 2)
    ci = np.clip(np.searchsorted(node_cols, cols, side="right") - 1, 0, len(node_cols) - 2)
    r0, r1 = node_rows[ri], node_rows[ri + 1]
    c0, c1 = node_cols[ci], node_cols[ci + 1]
    tr = (rows - r0) / (r1 - r0)
    tc = (cols - c0) / (c1 - c0)
    v = np.asarray(values, dtype="float64")
    top = v[ri, ci] * (1 - tc) + v[ri, ci + 1] * tc
    bottom = v[ri + 1, ci] * (1 - tc) + v[ri + 1, ci + 1] * tc
    return top * (1 - tr) + bottom * tr


def mjd_to_date(mjd: float) -> date:
    return MJD_EPOCH + timedelta(days=int(math.floor(mjd)))


def parse_tenv3(text: str) -> tuple[np.ndarray, np.ndarray]:
    """(day ordinals, vertical position u0 + up in m) of a UNR ``.tenv3`` daily series."""
    days, up = [], []
    for line in text.splitlines():
        f = line.split()
        if len(f) < 13 or f[0] == "site":
            continue
        try:
            days.append(mjd_to_date(float(f[3])).toordinal())
            up.append(float(f[11]) + float(f[12]))
        except ValueError:
            continue
    order = np.argsort(days, kind="stable")
    return np.asarray(days, dtype=np.int64)[order], np.asarray(up, dtype="float64")[order]


def level_at(days: np.ndarray, up: np.ndarray, day: date, half: int = GNSS_HALF_WINDOW_D,
             min_n: int = GNSS_MIN_DAYS) -> float | None:
    """Median vertical position over the days within ``half`` days of ``day``; None under ``min_n`` days."""
    d = day.toordinal()
    sel = (days >= d - half) & (days <= d + half)
    if int(sel.sum()) < min_n:
        return None
    return float(np.median(up[sel]))


def vertical_change(days: np.ndarray, up: np.ndarray, t1: date, t2: date) -> float | None:
    """Vertical change from ``t1`` to ``t2`` (m, up positive), each a windowed median."""
    a, b = level_at(days, up, t1), level_at(days, up, t2)
    return None if a is None or b is None else b - a


def annual_rate(days: np.ndarray, up: np.ndarray, span: tuple[date, date] = RATE_SPAN) -> dict | None:
    """Median of the one-year differences inside ``span`` (m/yr), the rate a step or a season cannot move much."""
    lo, hi = span[0].toordinal(), span[1].toordinal()
    sel = (days >= lo) & (days <= hi)
    d, u = days[sel], up[sel]
    if d.size < 2:
        return None
    pos = {int(k): i for i, k in enumerate(d)}
    diffs = [u[pos[int(k) + 365]] - u[i] for i, k in enumerate(d) if int(k) + 365 in pos]
    if len(diffs) < 30:
        return None
    return {"m_per_yr": round(float(np.median(diffs)), 4), "pairs": len(diffs),
            "span": [mjd_span(int(d.min())), mjd_span(int(d.max()))]}


def mjd_span(ordinal: int) -> str:
    return date.fromordinal(ordinal).isoformat()


def window_midpoint(window: Mapping) -> date:
    a, b = date.fromisoformat(window["start"]), date.fromisoformat(window["end"])
    return a + (b - a) / 2


def dominant_day(point_days: Mapping[str, Sequence[int]] | None) -> str | None:
    """The day with the most ground points of a tile (``{day: [points, ground points]}``)."""
    if not point_days:
        return None
    return max(sorted(point_days), key=lambda d: point_days[d][1])


def joint_keep(a: Sequence[float], b: Sequence[float], k: float = OUTLIER_NMAD) -> np.ndarray:
    """Tiles inside ``k`` NMAD on both differences (land change moves one by metres; see ``robust_keep``)."""
    return robust_keep(a, k) & robust_keep(b, k)


def _nmad(v: np.ndarray) -> float | None:
    if v.size < 2:
        return None
    return float(1.4826 * np.median(np.abs(v - np.median(v))))


def pair_core(v1: np.ndarray, v2: np.ndarray) -> dict:
    """Point statistics of 2016 - 2018 (v1) against D24 - 2018 (v2) on the same tiles or cells."""
    c = float(np.cov(v1, v2, ddof=1)[0, 1])
    var1, var2 = float(np.var(v1, ddof=1)), float(np.var(v2, ddof=1))
    r = c / math.sqrt(var1 * var2) if var1 > 0 and var2 > 0 else None
    rho = spearman(v1, v2)
    v12 = v1 - v2
    # three-cornered hat: each survey's tile-to-tile variance from the three pairwise differences
    var18, var16, var24 = c, var1 - c, var2 - c
    return {
        "n": int(v1.size), "spearman": rho, "pearson": r, "r2": None if r is None else r * r,
        "share_2018": c / var1 if var1 > 0 else None, "slope_2016_minus_2018_on_d24_minus_2018": c / var2 if var2 > 0 else None,
        "std_m": {"2016_minus_2018": math.sqrt(var1), "d24_minus_2018": math.sqrt(var2), "2016_minus_d24": float(np.std(v12, ddof=1))},
        "nmad_m": {"2016_minus_2018": _nmad(v1), "d24_minus_2018": _nmad(v2), "2016_minus_d24": _nmad(v12)},
        "median_m": {"2016_minus_2018": float(np.median(v1)), "d24_minus_2018": float(np.median(v2)), "2016_minus_d24": float(np.median(v12))},
        "survey_std_m": {k: (math.copysign(math.sqrt(abs(v)), v) if v is not None else None)
                         for k, v in (("2016", var16), ("2018", var18), ("d24", var24))},
    }


def pair_stats(v1: Sequence[float], v2: Sequence[float], boot: int = BOOT, seed: int = SEED) -> dict | None:
    """``pair_core`` on the jointly kept values, with percentile bootstrap 95% intervals (resampling the units)."""
    a, b = np.asarray(v1, dtype="float64"), np.asarray(v2, dtype="float64")
    keep = joint_keep(a, b)
    a, b = a[keep], b[keep]
    if a.size < 10:
        return None
    out = pair_core(a, b)
    out["left_out"] = int((~keep).sum())
    if boot:
        rng = np.random.default_rng(seed)
        draws = {"spearman": [], "r2": [], "share_2018": []}
        for _ in range(boot):
            i = rng.integers(0, a.size, a.size)
            s = pair_core(a[i], b[i])
            for k in draws:
                if s[k] is not None:
                    draws[k].append(s[k])
        out["ci95"] = {k: [float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))] for k, v in draws.items() if v}
        out["resamples"], out["seed"] = boot, seed
    return _rounded(out)


def _rounded(x):
    if isinstance(x, float):
        return round(x, 3)
    if isinstance(x, dict):
        return {k: _rounded(v) for k, v in x.items()}
    if isinstance(x, list):
        return [_rounded(v) for v in x]
    return x


def verdict(stats: Mapping | None, rule: Mapping = VERDICT_RULE) -> dict:
    """The rule's label for a ``pair_stats`` result, with each check shown."""
    if not stats:
        return {"label": "not tested", "checks": {}}
    nm = stats["nmad_m"]
    base = nm["2016_minus_2018"] or 0.0
    ratio_12 = nm["2016_minus_d24"] / base if base else None
    ratio_24 = nm["d24_minus_2018"] / base if base else None
    r18, r16, rm = rule["2018"], rule["2016"], rule["ground motion"]
    checks = {
        "2018": {"share_2018": stats["share_2018"], "r2": stats["r2"], "nmad_ratio_2016_minus_d24": _r3(ratio_12)},
        "2016": {"spearman": stats["spearman"], "nmad_ratio_d24_minus_2018": _r3(ratio_24)},
        "ground motion": {"spearman": stats["spearman"]},
    }
    is18 = (stats["share_2018"] is not None and stats["share_2018"] >= r18["min_share"] and stats["r2"] is not None
            and stats["r2"] >= r18["min_r2"] and ratio_12 is not None and ratio_12 <= r18["max_nmad_ratio_2016_minus_d24"])
    is16 = (stats["spearman"] is not None and abs(stats["spearman"]) < r16["max_abs_spearman"] and ratio_24 is not None
            and ratio_24 <= r16["max_nmad_ratio_d24_minus_2018"])
    ism = stats["spearman"] is not None and stats["spearman"] <= rm["max_spearman"]
    label = "2018's" if is18 else "2016's" if is16 else "ground motion" if ism else "mixed"
    return {"label": label, "checks": checks, "rule": rule}


# -- HTTP -------------------------------------------------------------------------

def _get(url: str, timeout: float = 120.0) -> tuple[bytes, dict]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, context=_ssl(), timeout=timeout) as r:
                return r.read(), {"etag": (r.headers.get("ETag") or "").strip('"'), "last_modified": r.headers.get("Last-Modified")}
        except Exception:  # noqa: BLE001 - retried, then raised
            if attempt == 3:
                raise
            time.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


def s3_list(prefix: str, bucket: str = TNM_BUCKET) -> list[dict]:
    """Every object under ``prefix`` of a public S3 bucket: key, size, ETag and Last-Modified."""
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    out, token = [], None
    while True:
        url = f"{bucket}/?list-type=2&prefix={urllib.parse.quote(prefix)}"
        if token:
            url += f"&continuation-token={urllib.parse.quote(token)}"
        body, _ = _get(url)
        root = ET.fromstring(body)
        for c in root.iter(ns + "Contents"):
            out.append({"key": c.find(ns + "Key").text, "size": int(c.find(ns + "Size").text),
                        "etag": c.find(ns + "ETag").text.strip('"'), "last_modified": c.find(ns + "LastModified").text})
        if root.find(ns + "IsTruncated").text != "true":
            return out
        token = root.find(ns + "NextContinuationToken").text


def raster_catalogue() -> dict:
    """The 2018 and D24 1 m DEM tiles on S3, keyed ``<zone>_<ix>_<iy>``."""
    tiles: dict[str, dict] = {}
    listed = []
    for project in (*PROJECTS_2018, PROJECT_D24):
        for o in s3_list(f"{DEM_1M_PREFIX}{project}/TIFF/"):
            if not o["key"].lower().endswith(".tif"):
                continue
            parsed = parse_usgs_name(o["key"])
            if parsed is None:
                continue
            zone, ix, iy = parsed
            zone = zone or zone_of_index(ix)
            url = f"{TNM_BUCKET}/{o['key']}"
            listed.append({"url": url, "size": o["size"], "etag": o["etag"], "last_modified": o["last_modified"]})
            slot = tiles.setdefault(f"{zone}_{ix}_{iy}", {"d24": None, "2018": []})
            if project == PROJECT_D24:
                slot["d24"] = url
            else:
                slot["2018"].append([project[8], url])
    for slot in tiles.values():
        slot["2018"].sort()
    return {"tiles": tiles, "rasters": sorted(listed, key=lambda r: r["url"])}


def add_worldcover(cat: dict, cache: Path) -> int:
    """Add the WorldCover tiles the cached tiles read to the catalogue's rasters, with their S3 ETags."""
    bucket = WORLDCOVER.split("/v200/")[0]
    known = {r["url"] for r in cat["rasters"]}
    used = {u for p in cache.glob("*.json") for u in json.loads(p.read_text())["rasters"]}
    added = 0
    for url in sorted(u for u in used - known if u.startswith(bucket + "/")):
        key = url[len(bucket) + 1:]
        for o in s3_list(key, bucket=bucket):
            if o["key"] == key:
                cat["rasters"].append({"url": url, "size": o["size"], "etag": o["etag"], "last_modified": o["last_modified"]})
                added += 1
    cat["rasters"].sort(key=lambda r: r["url"])
    return added


# -- per-tile work ----------------------------------------------------------------

RASTERS = _Rasters(keep=16)


def _transformer(src: str, dst: str):
    from pyproj import Transformer

    cache = getattr(_THREAD, "tf", None)
    if cache is None:
        cache = _THREAD.tf = {}
    if (src, dst) not in cache:
        cache[(src, dst)] = Transformer.from_crs(src, dst, always_xy=True)
    return cache[(src, dst)]


def load_geoids() -> dict:
    """The GEOID12B and GEOID18 Puerto Rico grids, read whole (each about 0.2 MB)."""
    import rasterio

    out = {}
    for name, url in GEOID_GRIDS.items():
        with rasterio.open("/vsicurl/" + url) as src:
            z = src.read(1).astype("float64")
            if src.nodata is not None:
                z[z == src.nodata] = np.nan
            out[name] = (z, tuple(src.transform)[:6])
    return out


def geoid_at(grid: tuple, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    z, (a, _, c, _, e, f) = grid
    return bilinear_many(z, (np.asarray(lat) - f) / e - 0.5, (np.mod(np.asarray(lon), 360.0) - c) / a - 0.5)


def worldcover_ok(lon: np.ndarray, lat: np.ndarray, used: list) -> np.ndarray:
    """WorldCover 2021 open (30, 40, 60) or built-up (50), eroded by one 10 m cell, at each position."""
    from rasterio.windows import Window

    keep = np.zeros(lon.shape, dtype=bool)
    key = np.floor(lon / 3.0).astype(int) * 1000 + np.floor(lat / 3.0).astype(int)
    for k in np.unique(key):
        sel = key == k
        i = int(np.argmax(sel))
        url = WORLDCOVER.format(tile=worldcover_tile(float(lon[i]), float(lat[i])))
        src = RASTERS.get(url)
        a, _, c, _, e, f = tuple(src.transform)[:6]
        colf, rowf = (lon[sel] - c) / a, (lat[sel] - f) / e
        c0, c1 = int(np.floor(colf.min())) - 2, int(np.ceil(colf.max())) + 3
        r0, r1 = int(np.floor(rowf.min())) - 2, int(np.ceil(rowf.max())) + 3
        cover = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), boundless=True, fill_value=0)
        ok = erode(np.isin(cover, list(KEEP_CLASSES)), WC_ERODE_CELLS)
        keep[sel] = ok[np.floor(rowf - r0).astype(int), np.floor(colf - c0).astype(int)]
        if url not in used:
            used.append(url)
    return keep


def _read(src, window) -> np.ndarray:
    return src.read(1, window=window, masked=True).astype("float64").filled(np.nan)


def measure_index(fp: Sequence[float], zone: int, ix: int, iy: int, slot: Mapping, geoids: Mapping,
                  used: list) -> dict | None:
    """D24 - 2018 on the mask inside one 2016 square ``fp`` (EPSG:6566), over one 1 m DEM tile's inner square."""
    from rasterio.windows import Window

    if not slot.get("d24") or not slot.get("2018"):
        return None
    crs = CORE_CRS[zone]
    fwd = _transformer(SOURCE_CRS, crs)
    xs = np.array([fp[0], fp[2], fp[2], fp[0], (fp[0] + fp[2]) / 2, (fp[0] + fp[2]) / 2, fp[0], fp[2]])
    ys = np.array([fp[1], fp[1], fp[3], fp[3], fp[1], fp[3], (fp[1] + fp[3]) / 2, (fp[1] + fp[3]) / 2])
    ex, ny = fwd.transform(xs, ys)
    inner = usgs_index_bounds(ix, iy)
    e0, n0 = max(float(np.min(ex)) - 2.0, inner[0] - 1.0), max(float(np.min(ny)) - 2.0, inner[1] - 1.0)
    e1, n1 = min(float(np.max(ex)) + 2.0, inner[2] + 1.0), min(float(np.max(ny)) + 2.0, inner[3] + 1.0)
    if e1 - e0 < 3 or n1 - n0 < 3:
        return None
    s24 = RASTERS.get(slot["d24"])
    if GRID_ZONE.get(s24.crs.to_string()) != zone:
        raise ValueError(f"{slot['d24']}: CRS {s24.crs} is not zone {zone}")
    a, _, c, _, e, f = tuple(s24.transform)[:6]
    col0, row0 = int(math.floor((e0 - c) / a)), int(math.floor((n1 - f) / e))
    col1, row1 = int(math.ceil((e1 - c) / a)), int(math.ceil((n0 - f) / e))
    col0, row0 = max(col0, 0), max(row0, 0)
    col1, row1 = min(col1, s24.width), min(row1, s24.height)
    if col1 - col0 < 3 or row1 - row0 < 3:
        return None
    win = Window(col0, row0, col1 - col0, row1 - row0)
    z24 = _read(s24, win)
    used.append(slot["d24"])
    z18 = np.full(z24.shape, np.nan)
    proj = np.full(z24.shape, -1, dtype=np.int8)
    for k, (letter, url) in enumerate(slot["2018"]):
        s18 = RASTERS.get(url)
        if GRID_ZONE.get(s18.crs.to_string()) != zone:
            raise ValueError(f"{url}: CRS {s18.crs} is not zone {zone}")
        t18 = tuple(s18.transform)[:6]
        if abs(t18[2] - c) > GRID_ALIGN_M or abs(t18[5] - f) > GRID_ALIGN_M or t18[0] != a or t18[4] != e:
            raise ValueError(f"{url}: grid {t18} is not the D24 grid {(a, c, e, f)}")
        part = _read(s18, win)
        fill = np.isnan(z18) & np.isfinite(part)
        z18[fill], proj[fill] = part[fill], k
        used.append(url)
    slope = horn_slope(z18, cell_m=abs(a))
    h, w = z24.shape
    rr, cc = np.mgrid[0:h, 0:w]
    east = c + (col0 + cc + 0.5) * a
    north = f + (row0 + rr + 0.5) * e
    cand = (np.isfinite(z18) & np.isfinite(z24) & (slope < MAX_SLOPE_DEG)
            & (east >= inner[0]) & (east < inner[2]) & (north >= inner[1]) & (north < inner[3]))
    valid_px = int((np.isfinite(z18) & np.isfinite(z24)).sum())
    if not cand.any():
        return {"valid_px": valid_px, "flat_px": 0, "d": np.empty(0), "x": np.empty(0), "y": np.empty(0),
                "z18": np.empty(0), "proj": np.empty(0, dtype=np.int8), "letters": [p for p, _ in slot["2018"]]}
    nr, nc = lattice(h, NODE_PX), lattice(w, NODE_PX)
    ne = c + (col0 + nc[None, :] + 0.5) * a + 0 * nr[:, None]
    nn = f + (row0 + nr[:, None] + 0.5) * e + 0 * nc[None, :]
    sx, sy = _transformer(crs, SOURCE_CRS).transform(ne.ravel(), nn.ravel())
    lon, lat = _transformer(crs, "EPSG:6318").transform(ne.ravel(), nn.ravel())
    lon, lat = np.asarray(lon).reshape(ne.shape), np.asarray(lat).reshape(ne.shape)
    shift = geoid_at(geoids["GEOID12B"], lon, lat) - geoid_at(geoids["GEOID18"], lon, lat)
    ri, ci = rr[cand], cc[cand]
    px = interp_lattice(np.asarray(sx).reshape(ne.shape), nr, nc, ri, ci)
    py = interp_lattice(np.asarray(sy).reshape(ne.shape), nr, nc, ri, ci)
    inside = (px >= fp[0]) & (px < fp[2]) & (py >= fp[1]) & (py < fp[3])
    ri, ci, px, py = ri[inside], ci[inside], px[inside], py[inside]
    plon, plat = interp_lattice(lon, nr, nc, ri, ci), interp_lattice(lat, nr, nc, ri, ci)
    ok = worldcover_ok(plon, plat, used)
    ri, ci, px, py = ri[ok], ci[ok], px[ok], py[ok]
    sh = interp_lattice(shift, nr, nc, ri, ci)
    d = z24[ri, ci] - (z18[ri, ci] + sh)
    return {"valid_px": valid_px, "flat_px": int(inside.sum()), "d": d, "x": px, "y": py, "z18": z18[ri, ci],
            "proj": proj[ri, ci], "letters": [p for p, _ in slot["2018"]], "shift": sh}


def measure_tile(entry: Mapping, cat: Mapping, geoids: Mapping) -> dict:
    """D24 - 2018 over one 2016 square, in the zone its name carries (the other zone if that gives too few pixels)."""
    fp = entry["footprint"]
    name_zone = int(entry["tile"][:2])
    rec = {"tile": entry["tile"], "footprint_6566": list(fp), "zone": None, "zone_fallback": False, "indices": [],
           "rasters": [], "valid_px": 0, "flat_px": 0}
    tries = []
    for attempt, zone in enumerate((name_zone, 39 - name_zone)):
        ex, ny = _transformer(SOURCE_CRS, CORE_CRS[zone]).transform([fp[0], fp[2], fp[2], fp[0]], [fp[1], fp[1], fp[3], fp[3]])
        parts, used, indices = [], [], []
        for ix, iy in usgs_indices((min(ex), min(ny), max(ex), max(ny))):
            got = measure_index(fp, zone, ix, iy, cat["tiles"].get(f"{zone}_{ix}_{iy}", {}), geoids, used)
            if got is not None:
                parts.append(got)
                indices.append([ix, iy])
        tries.append((sum(p["d"].size for p in parts), -attempt, zone, parts, used, indices))
        if tries[-1][0] >= TILE_MIN:
            break
    _, neg_attempt, zone, parts, used, indices = max(tries, key=lambda t: (t[0], t[1]))
    rec.update({"zone": zone, "zone_fallback": neg_attempt == -1, "indices": indices,
                "rasters": sorted(set(used)), "valid_px": sum(p["valid_px"] for p in parts),
                "flat_px": sum(p["flat_px"] for p in parts)})
    if parts:
        d = np.concatenate([p["d"] for p in parts])
        x = np.concatenate([p["x"] for p in parts])
        y = np.concatenate([p["y"] for p in parts])
        z18 = np.concatenate([p["z18"] for p in parts])
        letters = np.concatenate([np.array([*p["letters"], ""], dtype="<U1")[p["proj"].astype(np.int64)] for p in parts])
        shift = np.concatenate([p.get("shift", np.empty(0)) for p in parts])
    else:
        d = x = y = z18 = shift = np.empty(0)
        letters = np.empty(0, dtype="<U1")
    rec["d24_minus_2018"] = segment_stats(d)
    rec["z2018_median_m"] = round(float(np.median(z18)), 2) if z18.size else None
    rec["geoid12b_minus_geoid18_m"] = round(float(np.median(shift)), 4) if shift.size else None
    rec["by_project_2018"] = {str(p): [int((letters == p).sum()), round(float(np.median(d[letters == p])), 3)]
                              for p in sorted(set(letters.tolist())) if p}
    rec["cells"] = cell_medians(x, y, d)
    return rec


def _run(todo: Sequence[Mapping], cat: Mapping, geoids: Mapping, cache: Path, workers: int) -> None:
    def timed(entry: Mapping) -> dict:
        t0 = time.monotonic()
        rec = measure_tile(entry, cat, geoids)
        rec["seconds"] = round(time.monotonic() - t0, 1)
        return rec

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(timed, e): e["tile"] for e in todo}
        for fut in as_completed(futs):
            t = futs.pop(fut)
            done += 1
            try:
                rec = fut.result()
                tmp = cache / f"{t}.json.part"
                tmp.write_text(json.dumps(rec))
                tmp.replace(cache / f"{t}.json")
                (cache / f"{t}.error").unlink(missing_ok=True)
                s = rec["d24_minus_2018"]
                print(f"[{done}/{len(todo)}] {t} zone {rec['zone']} n {s['n']} median {s['median_m']} {rec['seconds']} s", flush=True)
            except Exception as exc:  # noqa: BLE001 - one tile's failure is recorded and the run goes on
                (cache / f"{t}.error").write_text(f"{type(exc).__name__}: {exc}")
                print(f"[{done}/{len(todo)}] {t} FAILED {type(exc).__name__}: {exc}", flush=True)


def d_tiles() -> list[dict]:
    """The 2016 - 2018 tile rows of the flight-line receipt (``tiles.json``), as dicts."""
    t = json.loads((D_RECEIPT / "tiles.json").read_text())
    return [dict(zip(t["columns"], r)) for r in t["tiles"]]


def counted(rows: Iterable[Mapping]) -> list[dict]:
    return [r for r in rows if (r["kept_n"] or 0) >= TILE_MIN and r["kept_median_m"] is not None and r["x_m"] is not None]


def fetch(args) -> int:
    _gdal_env()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    cat_path = WORK_DIR / "catalogue.json"
    if cat_path.exists() and not args.relist:
        cat = json.loads(cat_path.read_text())
    else:
        cat = {"listed": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **raster_catalogue()}
        cat_path.write_text(json.dumps(cat, indent=1))
    rows = {r["tile"]: r for r in counted(d_tiles())}
    entries = {t: {"tile": t, "footprint": tile_footprint(t, r["x_m"])} for t, r in rows.items()}
    order = read_order(entries)
    if args.only:
        only = set(args.only.split(","))
        order = [t for t in order if t in only]
    if args.limit:
        order = order[: args.limit]
    cache = WORK_DIR / "tiles"
    cache.mkdir(parents=True, exist_ok=True)
    todo = [entries[t] for t in order if not (cache / f"{t}.json").exists()]
    print(f"{len(cat['tiles'])} 1 m DEM tile slots, {len(cat['rasters'])} rasters; {len(entries)} 2016 tiles, "
          f"{len(order)} selected, {len(todo)} to read", flush=True)
    if todo:
        _run(todo, cat, geoids=load_geoids(), cache=cache, workers=args.workers)
    if add_worldcover(cat, cache):
        cat_path.write_text(json.dumps(cat, indent=1))
    failed = sorted(p.stem for p in cache.glob("*.error"))
    print(f"{len(list(cache.glob('*.json')))} tiles cached, {len(failed)} failed{': ' + ', '.join(failed[:20]) if failed else ''}",
          flush=True)
    return 1 if failed else 0


def gnss(args) -> int:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    body, head = _get(UNR_STATIONS)
    stations = []
    for line in body.decode("utf-8", "replace").splitlines():
        f = line.split()
        if len(f) < 3:
            continue
        try:
            lat, lon = float(f[1]), float(f[2])
        except ValueError:
            continue
        lon = lon - 360.0 if lon > 180.0 else lon
        if PR_BBOX[0] <= lon <= PR_BBOX[2] and PR_BBOX[1] <= lat <= PR_BBOX[3]:
            stations.append({"station": f[0], "lon": lon, "lat": lat})
    out = {"retrieved": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "stations_url": UNR_STATIONS,
           "stations_sha256": hashlib.sha256(body).hexdigest(), "stations_last_modified": head["last_modified"],
           "series_url": UNR_TENV3, "stations": []}
    for s in sorted(stations, key=lambda s: s["station"]):
        url = UNR_TENV3.format(station=s["station"])
        try:
            text, h = _get(url)
        except Exception as exc:  # noqa: BLE001 - a station without a series is recorded, not fatal
            out["stations"].append({**s, "url": url, "error": f"{type(exc).__name__}: {exc}"})
            print(s["station"], "no series", exc, flush=True)
            continue
        days, up = parse_tenv3(text.decode("utf-8", "replace"))
        out["stations"].append({**s, "url": url, "sha256": hashlib.sha256(text).hexdigest(), "last_modified": h["last_modified"],
                                "days": [int(d) for d in days], "up_m": [round(float(u), 5) for u in up]})
        print(s["station"], len(days), "days", flush=True)
    (WORK_DIR / "gnss_series.json").write_text(json.dumps(out))
    return 0


# -- analysis ---------------------------------------------------------------------

def catalog_window(source_id: str) -> dict:
    cat = json.loads(CATALOG_PATH.read_text())
    for p in cat["products"]:
        if p.get("source_id") == source_id:
            return p["acquisition_window"]
    raise KeyError(source_id)


def d_cells(tile: str) -> dict[str, float]:
    """2016 - 2018 per 100 m cell of one tile: the median over its flight-line segments' cell medians."""
    path = D_CACHE / f"{tile}.json"
    if not path.exists():
        return {}
    per: dict[str, list[float]] = {}
    for s in json.loads(path.read_text()).get("segments", []):
        for k, (_, med) in (s.get("cells") or {}).items():
            per.setdefault(k, []).append(med)
    return {k: float(np.median(v)) for k, v in per.items()}


def build_rows(d_rows: Sequence[Mapping], cache: Path) -> tuple[list[dict], dict]:
    """One row per tile with both differences, and the pooled shared 100 m cells."""
    to_ll = _transformer(SOURCE_CRS, "EPSG:6318")
    rows, cells1, cells2 = [], [], []
    missing, short = [], []
    for r in d_rows:
        path = cache / f"{r['tile']}.json"
        if not path.exists():
            missing.append(r["tile"])
            continue
        e = json.loads(path.read_text())
        s = e["d24_minus_2018"]
        if (s["n"] or 0) < TILE_MIN or s["median_m"] is None:
            short.append(r["tile"])
            continue
        lon, lat = to_ll.transform(r["x_m"], r["y_m"])
        region = region_of(lon, lat)
        c1, c2 = d_cells(r["tile"]), {k: v[1] for k, v in (e.get("cells") or {}).items()}
        shared = sorted(set(c1) & set(c2))
        a, b = [c1[k] for k in shared], [c2[k] for k in shared]
        cells1 += a
        cells2 += b
        proj = max(sorted(e["by_project_2018"]), key=lambda p: e["by_project_2018"][p][0]) if e["by_project_2018"] else None
        rows.append({
            "tile": r["tile"], "x_m": r["x_m"], "y_m": r["y_m"], "lon": round(lon, 5), "lat": round(lat, 5), "region": region,
            "d24_part": d24_part(region, r["x_m"]), "project_2018": proj, "zone": e["zone"], "zone_fallback": e["zone_fallback"],
            "dominant_day_2016": dominant_day(r.get("point_days")),
            "lidar2016_minus_2018_m": r["kept_median_m"], "n_2016": r["kept_n"],
            "d24_minus_2018_m": s["median_m"], "d24_minus_2018_nmad_m": s["nmad_m"], "n_d24": s["n"],
            "lidar2016_minus_d24_m": round(r["kept_median_m"] - s["median_m"], 3),
            "z2018_m": e["z2018_median_m"], "geoid18_minus_geoid12b_m": r.get("geoid18_minus_geoid12b_m"),
            "shared_cells": len(shared),
            "shared_2016_minus_2018_m": round(float(np.median(a)), 3) if a else None,
            "shared_d24_minus_2018_m": round(float(np.median(b)), 3) if b else None,
        })
    return rows, {"cells1": np.asarray(cells1), "cells2": np.asarray(cells2), "missing": missing, "short": short}


def _as_tiles(rows: Sequence[Mapping], key: str) -> list[dict]:
    """Rows shaped for the flight-line script's place tests (``kept_median_m`` holds ``key``)."""
    return [{"tile": r["tile"], "x_m": r["x_m"], "y_m": r["y_m"], "kept_n": TILE_MIN, "kept_median_m": r[key],
             "geoid18_minus_geoid12b_m": r["geoid18_minus_geoid12b_m"]} for r in rows if r[key] is not None]


KEYS = ("lidar2016_minus_2018_m", "d24_minus_2018_m", "lidar2016_minus_d24_m")


def _group_table(rows: Sequence[Mapping], field: str) -> list[dict]:
    out = []
    for g in sorted({str(r[field]) for r in rows if r[field] is not None}):
        sel = [r for r in rows if str(r[field]) == g]
        out.append({field: g, "tiles": len(sel), **{k: _q([r[k] for r in sel], 50) for k in KEYS}})
    return out


def factors(rows: Sequence[Mapping]) -> dict:
    """Omega squared of grouping factors on each difference (tiles within 5 NMAD on both differences)."""
    keep = joint_keep([r[KEYS[0]] for r in rows], [r[KEYS[1]] for r in rows])
    use = [r for r, k in zip(rows, keep) if k]
    main = [r for r in use if r["region"] == "main"]
    out = {"tiles": len(use)}
    for name, sub, field in (("project_2018", use, "project_2018"), ("d24_part_main_island", main, "d24_part"),
                             ("cell_10km", use, None)):
        groups = [cell_of(r["x_m"], r["y_m"]) if field is None else r[field] for r in sub]
        out[name] = {k: _r3(omega_squared([r[k] for r in sub], groups)) for k in KEYS}
        out[name]["groups"] = len(set(map(str, groups)))
    return out


def seam(rows: Sequence[Mapping], km: float = SEAM_KM) -> dict:
    """Each difference just west and just east of the D24 part 4/6 seam (main island, within ``km``)."""
    sel = [r for r in rows if r["region"] == "main" and abs(r["x_m"] - D24_SEAM_X) <= km * 1000.0]
    west = [r for r in sel if r["x_m"] < D24_SEAM_X]
    east = [r for r in sel if r["x_m"] >= D24_SEAM_X]
    out = {"seam_x_m": D24_SEAM_X, "within_km": km, "tiles": [len(west), len(east)]}
    for k in KEYS:
        w, e = _q([r[k] for r in west], 50), _q([r[k] for r in east], 50)
        out[k] = {"west_m": w, "east_m": e, "east_minus_west_m": None if w is None or e is None else round(e - w, 3)}
    return out


def gnss_test(rows: Sequence[Mapping], series: Mapping, t18: date, t24: date) -> dict:
    """Station vertical changes and rates, and the tiles beside each station against them."""
    to_xy = _transformer("EPSG:6318", SOURCE_CRS)
    sta = []
    c1 = CAMPAIGNS[1]
    t16 = c1[0] + (c1[1] - c1[0]) / 2
    for s in series.get("stations", []):
        if "days" not in s:
            sta.append({"station": s["station"], "error": s.get("error")})
            continue
        days, up = np.asarray(s["days"], dtype=np.int64), np.asarray(s["up_m"], dtype="float64")
        x, y = to_xy.transform(s["lon"], s["lat"])
        rate = annual_rate(days, up)
        sta.append({"station": s["station"], "lon": round(s["lon"], 5), "lat": round(s["lat"], 5), "x_m": round(x), "y_m": round(y),
                    "first": mjd_span(int(days.min())) if days.size else None, "last": mjd_span(int(days.max())) if days.size else None,
                    "days": int(days.size), "rate_2015_2019_m_per_yr": rate["m_per_yr"] if rate else None,
                    "change_2016_to_2018_m": _r4(vertical_change(days, up, t16, t18)),
                    "change_2018_to_d24_m": _r4(vertical_change(days, up, t18, t24)),
                    "_days": days, "_up": up})
    live = [s for s in sta if "_days" in s and s["days"]]
    pairs = []
    if live:
        xy = np.array([[s["x_m"], s["y_m"]] for s in live], dtype="float64")
        for r in rows:
            dist = np.hypot(xy[:, 0] - r["x_m"], xy[:, 1] - r["y_m"]) / 1000.0
            j = int(np.argmin(dist))
            if dist[j] > GNSS_KM or not r["dominant_day_2016"]:
                continue
            s = live[j]
            m12 = vertical_change(s["_days"], s["_up"], date.fromisoformat(r["dominant_day_2016"]), t18)
            m24 = vertical_change(s["_days"], s["_up"], t18, t24)
            pairs.append({"tile": r["tile"], "station": s["station"], "km": round(float(dist[j]), 1),
                          "v1": r[KEYS[0]], "v2": r[KEYS[1]], "m12": m12, "m24": m24})
    p12 = [p for p in pairs if p["m12"] is not None]
    p24 = [p for p in pairs if p["m24"] is not None]
    rho12 = spearman([p["v1"] for p in p12], [-p["m12"] for p in p12]) if len(p12) >= 3 else None
    rho24 = spearman([p["v2"] for p in p24], [p["m24"] for p in p24]) if len(p24) >= 3 else None
    by_station = []
    for s in live:
        mine = [p for p in pairs if p["station"] == s["station"]]
        by_station.append({k: v for k, v in s.items() if not k.startswith("_")}
                          | {"tiles_within_km": len(mine), "tiles_2016_minus_2018_m": _q([p["v1"] for p in mine], 50),
                             "tiles_d24_minus_2018_m": _q([p["v2"] for p in mine], 50)})
    return {
        "epochs": {"2016_station_table": t16.isoformat(), "2016_tiles": "each tile's day with most ground points",
                   "2018": t18.isoformat(), "d24": t24.isoformat(), "half_window_days": GNSS_HALF_WINDOW_D,
                   "min_days": GNSS_MIN_DAYS, "rate_span": [RATE_SPAN[0].isoformat(), RATE_SPAN[1].isoformat()]},
        "stations": by_station + [s for s in sta if "error" in s],
        "tiles_beside_a_station": {"within_km": GNSS_KM, "tiles": len(pairs), "stations": len({p["station"] for p in pairs})},
        "motion_2016_to_2018": {"tiles": len(p12), "spearman_2016_minus_2018_vs_minus_change": _r3(rho12),
                                "median_abs_change_m": _q([abs(p["m12"]) for p in p12], 50),
                                "p90_abs_change_m": _q([abs(p["m12"]) for p in p12], 90),
                                "share_still": _r3(sum(abs(p["m12"]) <= GNSS_STILL_M for p in p12) / len(p12)) if p12 else None,
                                "still_m": GNSS_STILL_M},
        "motion_2018_to_d24": {"tiles": len(p24), "spearman_d24_minus_2018_vs_change": _r3(rho24),
                               "median_abs_change_m": _q([abs(p["m24"]) for p in p24], 50),
                               "p90_abs_change_m": _q([abs(p["m24"]) for p in p24], 90)},
    }


def _r4(x: float | None) -> float | None:
    return None if x is None else round(x, 4)


def checkpoint_test(rows: Sequence[Mapping]) -> dict | None:
    """At the D24 checkpoints, which survey's error follows the tile medians of the tile each lies in."""
    if not C_RECEIPT.exists():
        return None
    pts = json.loads(C_RECEIPT.read_text())["checkpoints"]["points"]
    d24 = {}
    if CHECKPOINTS_D24.exists():
        raw = json.loads(CHECKPOINTS_D24.read_text())
        for p in raw.get("points", raw if isinstance(raw, list) else []):
            if p.get("dem_d24_m") is not None and p.get("checkpoint_prvd02_m") is not None:
                d24[p["id"]] = p["dem_d24_m"] - p["checkpoint_prvd02_m"]
    to_xy = _transformer("EPSG:6318", SOURCE_CRS)
    boxes = [(tile_footprint(r["tile"], r["x_m"]), r) for r in rows]
    hits = []
    for p in pts:
        x, y = to_xy.transform(p["lon"], p["lat"])
        r = next((r for (x0, y0, x1, y1), r in boxes if x0 <= x < x1 and y0 <= y < y1), None)
        a16, a18 = p.get("dem_2016_minus_checkpoint_on_geoid18_m"), p.get("dem_2018_minus_checkpoint_on_geoid18_m")
        if r is None or a16 is None or a18 is None:
            continue
        hits.append({"id": p["id"], "tile": r["tile"], "v1": r[KEYS[0]], "v2": r[KEYS[1]], "a16": a16, "a18": a18,
                     "a24": d24.get(p["id"])})
    if len(hits) < 3:
        return {"checkpoints": len(pts), "in_counted_tiles": len(hits)}
    h24 = [h for h in hits if h["a24"] is not None]

    def rho(a, b):
        v = spearman(a, b)
        return None if v is None else round(v, 3)

    return {
        "checkpoints": len(pts), "in_counted_tiles": len(hits), "tiles": len({h["tile"] for h in hits}),
        "median_m": {"2016_minus_checkpoint": _q([h["a16"] for h in hits], 50), "2018_minus_checkpoint": _q([h["a18"] for h in hits], 50),
                     "d24_minus_checkpoint": _q([h["a24"] for h in h24], 50)},
        "spearman": {
            "tile_2016_minus_2018_vs_2016_minus_checkpoint": rho([h["v1"] for h in hits], [h["a16"] for h in hits]),
            "tile_2016_minus_2018_vs_checkpoint_minus_2018": rho([h["v1"] for h in hits], [-h["a18"] for h in hits]),
            "tile_d24_minus_2018_vs_checkpoint_minus_2018": rho([h["v2"] for h in hits], [-h["a18"] for h in hits]),
            "tile_d24_minus_2018_vs_d24_minus_checkpoint": rho([h["v2"] for h in h24], [h["a24"] for h in h24]),
        },
        "rows": [{k: (round(v, 3) if isinstance(v, float) else v) for k, v in h.items()} for h in hits],
    }


TILE_COLUMNS = ("tile", "x_m", "y_m", "lon", "lat", "region", "d24_part", "project_2018", "zone", "zone_fallback",
                "dominant_day_2016", "lidar2016_minus_2018_m", "n_2016", "d24_minus_2018_m", "d24_minus_2018_nmad_m", "n_d24",
                "lidar2016_minus_d24_m", "z2018_m", "geoid18_minus_geoid12b_m", "shared_cells", "shared_2016_minus_2018_m",
                "shared_d24_minus_2018_m")


def analyze(args) -> int:
    cache = WORK_DIR / "tiles"
    cat = json.loads((WORK_DIR / "catalogue.json").read_text())
    d_all = counted(d_tiles())
    rows, pooled = build_rows(d_all, cache)
    rows.sort(key=lambda r: r["tile"])
    w18, w24, w16 = catalog_window(SOURCE_ID_2018), catalog_window(SOURCE_ID_D24), catalog_window(SOURCE_ID_2016)
    t18, t24 = window_midpoint(w18), window_midpoint(w24)
    tiles_main = pair_stats([r[KEYS[0]] for r in rows], [r[KEYS[1]] for r in rows])
    shared = [r for r in rows if r["shared_cells"] >= 3]
    tiles_shared = pair_stats([r["shared_2016_minus_2018_m"] for r in shared], [r["shared_d24_minus_2018_m"] for r in shared])
    cells = pair_stats(pooled["cells1"], pooled["cells2"], boot=0) if pooled["cells1"].size else None
    by_region = {}
    for reg in sorted({r["region"] for r in rows}):
        sub = [r for r in rows if r["region"] == reg]
        by_region[reg] = {"tiles": len(sub), **{k: _q([r[k] for r in sub], 50) for k in KEYS},
                          "pairs": pair_stats([r[KEYS[0]] for r in sub], [r[KEYS[1]] for r in sub], boot=0) if len(sub) >= 10 else None}
    bands = []
    for r in rows:
        r["_band"] = height_band(r["z2018_m"])
    for b in sorted({r["_band"] for r in rows if r["_band"]}, key=lambda s: float(s.split("-")[0]) if not s.startswith("-") else -1e9):
        sub = [r for r in rows if r["_band"] == b]
        bands.append({"band_m": b, "tiles": len(sub), **{k: _q([r[k] for r in sub], 50) for k in KEYS}})
    for r in rows:
        r.pop("_band")
    series_path = WORK_DIR / "gnss_series.json"
    series = json.loads(series_path.read_text()) if series_path.exists() else {}
    gn = gnss_test(rows, series, t18, t24) if series else None
    surfaces = {k: tile_offset_surfaces(_as_tiles(rows, k)) for k in KEYS}
    attribution = {
        "generated": cat["listed"][:10],
        "question": "Whose is the place pattern of the 2016 - 2018 lidar offset: 2016's, 2018's, or the ground's?",
        "inputs": {
            "lidar2016_minus_2018": (f"{D_RECEIPT.relative_to(REPO_ROOT)}/tiles.json kept_median_m: 2016 ground points minus "
                                     f"the 2018 DEM, tiles with at least {TILE_MIN} kept points"),
            "cells_2016_minus_2018": f"{D_CACHE.relative_to(REPO_ROOT)} (100 m cell medians of each flight-line segment)",
            "dem_2018": [f"{TNM_BUCKET}/{DEM_1M_PREFIX}{p}/TIFF/" for p in PROJECTS_2018],
            "dem_d24": f"{TNM_BUCKET}/{DEM_1M_PREFIX}{PROJECT_D24}/TIFF/",
            "d24_parts": D24_WU_BOUNDARY, "gnss": [UNR_STATIONS, UNR_TENV3],
            "checkpoints": [str(C_RECEIPT.relative_to(REPO_ROOT)), str(CHECKPOINTS_D24.relative_to(REPO_ROOT))],
            "acquisition_windows": {"2016": w16, "2018": w18, "d24": w24},
        },
        "method": {
            "mask": ("2018 Horn slope under 2 degrees; ESA WorldCover 2021 open (30, 40, 60) or built-up (50), eroded by one "
                     "10 m cell; 2018 and D24 valid"),
            "difference": "D24 - (2018 + GEOID12B - GEOID18): both on a GEOID18 basis",
            "grids": "2018 and D24 read in the same windows of their shared 1 m UTM grid; no resampling",
            "zone": "each 2016 square in the zone its name carries; the other zone when that gives under "
                    f"{TILE_MIN} pixels",
            "tiles": f"2016 squares with at least {TILE_MIN} pixels; cells are 100 m EPSG:6566 cells with at least "
                     f"{PAIR_CELL_MIN} pixels (and the 2016 - 2018 cell at least {PAIR_CELL_MIN} points per segment)",
            "outliers": f"pair statistics use tiles (cells) within {OUTLIER_NMAD:g} NMAD of the median on both differences",
            "three_cornered_hat": ("survey_std_m from the three pairwise differences: var(2018) = cov(2016 - 2018, D24 - 2018), "
                                   "var(2016) = var(2016 - 2018) - cov, var(D24) = var(D24 - 2018) - cov; a negative variance "
                                   "is shown with a minus sign"),
            "share_2018": "cov / var(2016 - 2018): the share of the 2016 - 2018 tile variance that recurs in D24 - 2018",
        },
        "coverage": {"tiles_2016": len(d_all), "read": len(d_all) - len(pooled["missing"]), "missing": pooled["missing"],
                     "under_min_pixels": pooled["short"], "paired": len(rows),
                     "zone_fallback": sum(1 for r in rows if r["zone_fallback"]), "shared_cells": int(pooled["cells1"].size)},
        "pairs": {"tiles": tiles_main, "tiles_on_shared_cells": tiles_shared, "cells": cells},
        "verdict": verdict(tiles_main),
        "verdict_on_shared_cells": verdict(tiles_shared),
        "spread": {k: {"nmad_m": summarize_nmad([r[k] for r in rows]), "offset_by_distance": offset_by_distance(_as_tiles(rows, k))}
                   for k in KEYS},
        "surfaces": surfaces,
        "factors": factors(rows),
        "d24_seam": seam(rows),
        "by_region": by_region,
        "by_project_2018": _group_table(rows, "project_2018"),
        "height_bands": bands,
        "gnss": {k: v for k, v in (gn or {}).items() if k != "stations"} if gn else None,
        "checkpoints": checkpoint_test(rows),
    }
    out = REPO_ROOT / "evidence" / "dem_sources" / f"lidar_2016_place_pattern_{attribution['generated']}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "attribution.json").write_text(json.dumps(attribution, indent=1) + "\n")
    (out / "tiles.json").write_text(json.dumps({"columns": list(TILE_COLUMNS),
                                                "tiles": [[r[c] for c in TILE_COLUMNS] for r in rows]}) + "\n")
    if gn:
        (out / "gnss.json").write_text(json.dumps({"retrieved": series.get("retrieved"), "stations_url": series.get("stations_url"),
                                                   "stations_sha256": series.get("stations_sha256"),
                                                   "series_url": series.get("series_url"),
                                                   "series": [{k: s.get(k) for k in ("station", "url", "sha256", "last_modified")}
                                                              for s in series.get("stations", [])],
                                                   "epochs": gn["epochs"], "stations": gn["stations"]}, indent=1) + "\n")
    used = sorted({u for r in rows for u in json.loads((cache / f"{r['tile']}.json").read_text())["rasters"]})
    meta = {r["url"]: r for r in cat["rasters"]}
    index = {u: i for i, u in enumerate(used)}
    (out / "tiles_provenance.json").write_text(json.dumps({
        "listed": cat["listed"], "rasters": [{"url": u, **{k: (meta.get(u) or {}).get(k) for k in ("etag", "size", "last_modified")}}
                                             for u in used],
        "tiles": {r["tile"]: sorted(index[u] for u in json.loads((cache / f"{r['tile']}.json").read_text())["rasters"]) for r in rows},
    }) + "\n")
    v = attribution["verdict"]
    print(f"{len(rows)} tiles paired; verdict {v['label']}; checks {json.dumps(v['checks'])}")
    print(f"receipt: {out.relative_to(REPO_ROOT)}")
    return 0


def summarize_nmad(v: Sequence[float]) -> float | None:
    a = np.asarray([x for x in v if x is not None], dtype="float64")
    n = _nmad(a)
    return None if n is None else round(n, 3)


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="read 2018 and D24 over every counted 2016 tile")
    f.add_argument("--workers", type=int, default=6)
    f.add_argument("--limit", type=int)
    f.add_argument("--only")
    f.add_argument("--relist", action="store_true", help="list the S3 rasters again")
    sub.add_parser("gnss", help="download the UNR GNSS series inside the island box")
    sub.add_parser("analyze", help="write the receipt")
    args = p.parse_args(argv)
    return {"fetch": fetch, "gnss": gnss, "analyze": analyze}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
