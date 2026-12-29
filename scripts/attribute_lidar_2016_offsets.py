#!/usr/bin/env python3
"""Do the 2016 lidar's offsets from 2018 follow how 2016 was collected?

The 2016 Commonwealth lidar (PR_PuertoRico_2015) sits from +0.06 to -0.40 m off the 2018
3DEP lidar on flat open ground, and the offset changes between 1.5 km tiles of one site
(``evidence/dem_sources/lidar_2016_vs_2018_2026-12-15``). The project report names two
campaigns (2016-01-26..05-15 and 2016-12-08..2017-03-16), three aircraft and three
height-based areas, but no tile carries a date. Only the point cloud does: every point has
its GPS time and the number of its flight line (PointSourceId).

Method
  Source: NOAA Digital Coast dataset 8630, the same point cloud as USGS
  ``USGS_LPC_PR_PuertoRico_2015_LAS_2018`` (same points, GPS times and PointSourceIds) as
  cloud-optimized LAZ (COPC) on public S3, one file per 1.5 km tile, named
  ``<YYYYMMDD>_<tile>.copc.laz``. Its horizontal grid is NAD83(2011) UTM 19N or 20N and its
  heights are PRVD02 through GEOID18; the USGS copy and both DEMs are PRVD02 through GEOID12B.
  Every tile is read, in a fixed order (the comparison's core tiles, then every third tile
  in each direction, then the other eight interleaved lattices) so a run cut short is still
  island-wide. Per tile, COPC octree levels 0..COPC_LEVELS (a spatially even subsample with
  every flight line) are read over HTTP byte ranges; nothing else is downloaded. Ground
  points (class 2), not withheld and not flagged overlap, are kept.
  Each point goes to EPSG:6566 (a change of projection only) and to GEOID12B heights:
  z12b = z18 + N(GEOID18) - N(GEOID12B), both grids sampled bilinearly. It is then put on the
  2018 1 m DEM's grid and the 2018 DEM is sampled bilinearly. Points count where the 2018 Horn
  slope is under 2 degrees and ESA WorldCover 2021 is open (30, 40, 60) or built-up (50),
  eroded by one 10 m cell -- the open + built-up mask of the 2016-vs-2018 per-tile breakdown.
  The same points are also compared with the 2016 DEM itself (OPR tile of the same name), and, on
  the comparison's core tiles, the points inside its 3 km core box with its per-tile medians.

  A segment is one flight line (PointSourceId) inside one tile; its offset is the median of
  2016 ground minus 2018 DEM over its kept points, and it also keeps the median of each 100 m
  cell it covers. Days are local (AST, UTC-4). A lift is a run of sampled GPS times with no
  gap over LIFT_GAP_H hours (simultaneous aircraft fall in one lift). Collection periods are
  the report's two campaigns plus campaign 0: points dated before the report's first day,
  from 2015-09-19 (the start NOAA InPort and the elevation inventory give).

  Tests (reported whatever they show):
    campaign   -- segment offsets by campaign (0 and 2 against 1), with bootstrap CIs;
    factors    -- the share of segment-offset variance between campaigns, PointSourceId blocks,
                  height bands, days, lifts, flight lines, 10 km cells and tiles, as eta squared
                  and as omega squared (corrected for the number of groups, which eta squared
                  rewards: about 0 for a factor that explains no more than chance); and between
                  days, campaigns and PointSourceId blocks inside 10 km cells (place removed);
    same place -- two segments compared only on the 100 m cells they share, by whether they
                  are the same line, the same day, another day or another campaign; signed
                  gaps between campaigns; the share of cell-median variance that is place;
                  how far one line moves along its path;
    scan angle -- each line's offset by signed scan-angle bin, against its nadir bin and right
                  against left (a roll or smile in the line geometry, which strip adjustment
                  can hide where lines overlap, would show here with one sign);
    place      -- tile offsets against separation (how far apart tiles must be to differ), an
                  island-wide plane, the GEOID18 - GEOID12B change at each tile, and distance
                  from the 2016 GNSS base stations;
    agreement  -- point cloud against the 2016 DEM at the same points; core-box points against
                  the DEM-based tile medians; the NOAA copy against the USGS copy on the tiles
                  read from USGS earlier (``fetch --source usgs``); NOAA's file-name date
                  against the tile's earliest point day; every date against the campaigns.

Usage
    python scripts/attribute_lidar_2016_offsets.py fetch [--workers 6] [--limit N] [--only TILE,...]
    python scripts/attribute_lidar_2016_offsets.py fetch --source usgs [--workers 3] ...
    python scripts/attribute_lidar_2016_offsets.py depth [--only TILE,...]
    python scripts/attribute_lidar_2016_offsets.py analyze
    python scripts/attribute_lidar_2016_offsets.py lists

``fetch`` caches one JSON per tile under ``outputs/lidar_2016_flight_lines_noaa/`` (git-ignored)
and can be rerun to resume. ``--source usgs`` reads four LAZ chunks per tile of the USGS copy
(rockyweb, rate-limited) into ``outputs/lidar_2016_flight_lines/`` instead; ``analyze`` uses
those tiles only to check the two copies agree. ``depth`` reads deeper COPC levels of the tiles whose
sampled points start after NOAA's file-name day, until that day shows (``file_day_depth.json`` in the
cache, which ``analyze`` adds to the receipt). ``analyze`` writes ``attribution.json``,
``segments.json``, ``pairs.json``, ``scan.json``, ``tiles.json`` and ``tiles_provenance.json`` under
``evidence/dem_sources/lidar_2016_flight_lines_<date>/``. No point cloud or raster is kept.
``lists`` checks the two tile lists ``fetch`` takes from the TNM API (2018 1 m DEM tiles; USGS copies of
the 2016 tiles) against the USGS S3 staged listings, the rockyweb index and NOAA 8630, accounts for each
listed 2018 tile D never read, and reads the header of any tile only the USGS copy has; it writes
``evidence/dem_sources/lidar_2016_tile_lists_<date>/tile_lists.json``.
Needs ``laspy`` with the ``lazrs`` backend (the ``lidar`` extra) for ``fetch`` and ``lists``.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import io
import json
import math
import re
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.check_3dep_vertical_realization import (  # noqa: E402
    BUCKET,
    CA_BUNDLE,
    GEOID_GRIDS,
    TNM_ANSWERS,
    TNM_API,
    _gdal_env,
    etag,
    get,
    list_keys,
    tnm_listing,
)
from scripts.compare_lidar_2016_2018 import (  # noqa: E402
    CONFIG_PATH,
    CORE_CRS,
    GRID_ZONE,
    MAX_SLOPE_DEG,
    OPEN_CLASSES,
    WORLDCOVER,
    erode,
    horn_slope,
    worldcover_tile,
)
from scripts.run_dem_vs_3dep_lidar import summarize  # noqa: E402

WORK_DIR = REPO_ROOT / "outputs" / "lidar_2016_flight_lines_noaa"     # NOAA COPC tiles (the analysis)
USGS_DIR = REPO_ROOT / "outputs" / "lidar_2016_flight_lines"          # USGS LAZ chunk tiles (copies check)
COMPARISON_C = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_vs_2018_2026-12-15" / "comparison.json"

LPC_DATASET = "Lidar Point Cloud (LPC)"
LPC_TITLE = "USGS Lidar Point Cloud PR PuertoRico 2015"
DEM_2018_DATASET = "Digital Elevation Model (DEM) 1 meter"
PR_BBOX = (-67.95, 17.85, -65.20, 18.55)
SOURCE_CRS = "EPSG:6566"   # NAD83(2011) / Puerto Rico and Virgin Is., metres; heights PRVD02 (GEOID12B)
USER_AGENT = "spiderweb-pr-lidar-2016-flight-lines/1.0"
REQUEST_GAP_S = 0.5         # minimum gap between USGS rockyweb requests, across all threads
NOAA_BUCKET = "https://noaa-nos-coastal-lidar-pds.s3.amazonaws.com"
NOAA_PREFIX = "laz/geoid18/8630/"
NOAA_INPORT = "https://www.fisheries.noaa.gov/inport/item/54852"
NOAA_METADATA = f"{NOAA_BUCKET}/{NOAA_PREFIX}metadata_2015_usgs_puerto_rico.xml"
COPC_LEVELS = 2             # octree levels 0..2 of each COPC tile
DEPTH_MAX_LEVEL = 10        # ``depth`` reads levels COPC_LEVELS + 1 up to this, until a tile's file-name day shows
NOAA_BLOCK = 1 << 20        # 1 MiB range reads from S3
OPR_2016 = ("https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/OPR/Projects/PR_PuertoRico_2015/PR_PuertoRico_2015/"
            "TIFF/USGS_OPR_PR_PuertoRico_2015_{tile}.tif")
# The ten CORS base stations the 2016 acquisition flew from (project report, Table 2; T2), in EPSG:6566 metres.
# "Distances from base station to aircraft were kept to a maximum of 40 km." Which station each mission used is
# not published, so a tile's nearest station is only where its nearest base was.
CORS_2016 = {"PRAR": (177385.0822, 268319.5488), "PRGY": (159651.0549, 224127.6493), "PRHL": (229565.292, 260531.3419),
             "PRJC": (140157.4015, 256417.8022), "PRLP": (259777.1193, 240110.3683), "PRFJ": (282657.2547, 254740.455),
             "PRLT": (119984.3796, 225234.2837), "PRN4": (206801.2228, 227146.0813), "VITH": (354752.3682, 257065.5267),
             "CRO1": (396088.4633, 192529.7392)}
CORS_BINS_KM = (0, 10, 20, 30, 80)
REPORT_2016_ETAG = "8ccde8d0ff55fca0a37b6793f667f791"     # read 2026-12-13 (Last-Modified 2022-12-08)
REPORT_2016 = ("https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/metadata/PR_PuertoRico_2015/PR_PuertoRico_2015/"
               "reports/USGS_PuertoRico_QL2_Lidar_Project_Report_Final_Delivery_20171228_rev1.pdf")
# ``lists``: the tile lists D used, checked against listings that do not come from the TNM API
D_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_flight_lines_2026-12-13"
DEM_STAGED_PREFIX = "StagedProducts/Elevation/1m/Projects/PR_PRVI_"
LPC_PROJECT = "USGS_LPC_PR_PuertoRico_2015_LAS_2018"
LPC_STAGED_PREFIX = f"StagedProducts/Elevation/LPC/Projects/{LPC_PROJECT}/"
LPC_ROCKYWEB = f"https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/{LPC_PROJECT}/laz/"
LPC_LAZ = LPC_ROCKYWEB + "USGS_LPC_PR_PuertoRico_2015_{tile}_LAS_2018.laz"
LPC_TILE_META = f"{BUCKET}/{LPC_STAGED_PREFIX}metadata/USGS_LPC_PR_PuertoRico_2015_{{tile}}_LAS_2018_meta.xml"
_STAGED_DEM = re.compile(r"/Projects/(PR_PRVI_[A-Z0-9_]+?_2018)/TIFF/(USGS_1m_x\d+y\d+_PR_PRVI_[A-Z0-9_]+_2018\.tif)$")
_LPC_NAME = re.compile(r"USGS_LPC_PR_PuertoRico_2015_(\d{2}Q[A-Z]{2}\d{8})_LAS_2018")

# 1 and 2: the project report's campaigns. 0: points dated before the report's first day; it starts on
# 2015-09-19, the begin date NOAA InPort 54852 and the elevation inventory give for this survey.
CAMPAIGNS = {0: (date(2015, 9, 19), date(2016, 1, 25)), 1: (date(2016, 1, 26), date(2016, 5, 15)),
             2: (date(2016, 12, 8), date(2017, 3, 16))}
PROJECT_WINDOW = (date(2016, 1, 26), date(2017, 3, 16))
GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)
LEAP_2017 = datetime(2017, 1, 1, tzinfo=timezone.utc)   # GPS - UTC: 17 s before, 18 s from here
CHUNK_FRACTIONS = (0.0, 1 / 3, 2 / 3, 1.0)
TILE_STEP = 150             # tile names count in 10 m units; tiles are 1.5 km apart
EVERY = 3
# the nine interleaved every-third lattices, by (easting // TILE_STEP % 3, northing // TILE_STEP % 3), in read order
LATTICE_ORDER = ((0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0), (0, 2), (1, 0), (2, 1))
KEEP_CLASSES = (*OPEN_CLASSES, 50)
WC_ERODE_CELLS = 1          # one 10 m WorldCover cell, the 10 m erosion of the per-tile breakdown
LIFT_GAP_H = 3.0
SEGMENT_MIN = 200           # kept points for a segment to count
SEGMENT_COLUMNS = ("tile", "source_id", "ground", "kept", "gps_min", "gps_max", "gps_median", "x_median", "y_median",
                   "z_median", "median_m", "nmad_m", "along_p10_p90_m")
TILE_MIN = 500              # kept points for a tile median to count
CELL_M = 10_000.0           # place cells for the variance split
PAIR_CELL_M = 100.0         # cells on which two flight lines are compared at the same place
PAIR_CELL_MIN = 30          # kept points of one segment in a cell for the cell to count
AST = timezone(timedelta(hours=-4))   # Atlantic Standard Time; Puerto Rico keeps no daylight saving
AGREE_M = 0.03
COPIES_M = 0.01             # the NOAA and USGS copies must agree to this (signed median over shared cells)
BOOT = 2000
HEIGHT_BANDS_M = (-50, 50, 150, 300, 600, 1400)   # terrain height of a segment, PRVD02
RASTERS_KEEP = 12           # open rasters per thread (a tile touches at most a few 2018 tiles, one WorldCover, two geoids)
SCAN_UNIT_DEG = 0.006       # LAS 1.4 point formats 6-10 store the scan angle in 0.006 degree steps
SCAN_BINS_DEG = (-90.0, -15.0, -5.0, 5.0, 15.0, 90.0)   # signed, negative to the left of the aircraft (LAS 1.4)
SCAN_LABELS = ("left_over_15", "left_5_15", "nadir_5", "right_5_15", "right_over_15")
SCAN_MIN = 50               # kept points for a scan-angle bin's median to count
SEED = 20161
_TILE = re.compile(r"(\d{2}Q[A-Z]{2})(\d{4})(\d{4})")
_NOAA_KEY = re.compile(r"(?:^|/)(\d{4})(\d{2})(\d{2})_(\d{2}Q[A-Z]{2}\d{8})\.copc\.laz$")


# -- pure helpers (unit-tested) ---------------------------------------------------

def gps_to_utc(adjusted_gps_seconds: float) -> datetime:
    """Adjusted standard GPS time (GPS seconds - 1e9, LAS global-encoding bit 0) to UTC."""
    t = GPS_EPOCH + timedelta(seconds=float(adjusted_gps_seconds) + 1e9)
    leap = 18 if t - timedelta(seconds=18) >= LEAP_2017 else 17
    return t - timedelta(seconds=leap)


def ast_day_numbers(adjusted_gps_seconds) -> np.ndarray:
    """AST (UTC-4) day of each adjusted GPS time as days since 1970-01-01: ``ast_day`` for many times at once."""
    unix = np.asarray(adjusted_gps_seconds, dtype="float64") + 1e9 + GPS_EPOCH.timestamp()
    unix = unix - np.where(unix - 18.0 >= LEAP_2017.timestamp(), 18.0, 17.0)
    return np.floor((unix - 4 * 3600.0) / 86400.0).astype(np.int64)


def day_counts(adjusted_gps_seconds, mask=None) -> dict[str, list[int]]:
    """{AST day: [points, points where ``mask``]} for a batch of GPS times."""
    d = ast_day_numbers(adjusted_gps_seconds)
    m = np.ones(d.shape, dtype=bool) if mask is None else np.asarray(mask, dtype=bool)
    out = {}
    for k in np.unique(d):
        sel = d == k
        out[(date(1970, 1, 1) + timedelta(days=int(k))).isoformat()] = [int(sel.sum()), int((sel & m).sum())]
    return out


def campaign_of(day: date) -> int | None:
    for k, (a, b) in CAMPAIGNS.items():
        if a <= day <= b:
            return k
    return None


def tile_id(text: str) -> str | None:
    m = _TILE.search(text)
    return "".join(m.groups()) if m else None


def every_third(tile: str, every: int = EVERY) -> bool:
    """True for every ``every``-th tile in each direction, by the tile name's easting and northing."""
    m = _TILE.fullmatch(tile)
    if not m:
        return False
    e, n = int(m.group(2)), int(m.group(3))
    return (e // TILE_STEP) % every == 0 and (n // TILE_STEP) % every == 0


def lattice_class(tile: str) -> tuple[int, int] | None:
    """Which of the nine interleaved every-third lattices a tile is on: (easting, northing) // TILE_STEP % 3."""
    m = _TILE.fullmatch(tile)
    if not m:
        return None
    return (int(m.group(2)) // TILE_STEP) % EVERY, (int(m.group(3)) // TILE_STEP) % EVERY


def read_order(tiles: Iterable[str], first: Iterable[str] = ()) -> list[str]:
    """Tiles in read order: ``first`` (the core tiles), then each lattice of LATTICE_ORDER, each by name.

    The first lattice is ``every_third``; each later one fills between those before it, so a run cut
    short still covers the whole island evenly.
    """
    first, rank = set(first), {c: i for i, c in enumerate(LATTICE_ORDER)}
    return sorted(set(tiles), key=lambda t: (t not in first, rank.get(lattice_class(t), len(rank)), t))


def noaa_key(key: str) -> tuple[date, str] | None:
    """(file-name date, tile) of a NOAA 8630 COPC key, e.g. ``laz/geoid18/8630/20160203_19QGV49001500.copc.laz``."""
    m = _NOAA_KEY.search(key)
    if not m:
        return None
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), m.group(4)


def to_geoid12b(z18, n18, n12b) -> np.ndarray:
    """PRVD02 heights through GEOID18 to PRVD02 through GEOID12B at the same points (h = H18 + N18 = H12B + N12B)."""
    return np.asarray(z18, dtype="float64") + np.asarray(n18, dtype="float64") - np.asarray(n12b, dtype="float64")


def lifts(times: Sequence[float], gap_h: float = LIFT_GAP_H) -> list[int]:
    """Lift index per time: a time more than ``gap_h`` hours after the previous sampled time starts a new lift."""
    order = np.argsort(np.asarray(times, dtype="float64"))
    out = [0] * len(order)
    k, prev = 0, None
    for i in order:
        t = float(times[i])
        if prev is not None and t - prev > gap_h * 3600.0:
            k += 1
        out[i] = k
        prev = t
    return out


OUTLIER_NMAD = 5.0   # variance-based statistics leave out values this many NMAD from the median


def robust_keep(values: Sequence[float], k: float = OUTLIER_NMAD) -> np.ndarray:
    """True where a value lies within ``k`` NMAD of the median; all True under 3 values or at NMAD 0.

    Shares of variance and least-squares fits are moved by a few values: a quarry or an earthwork
    on flat bare ground changes by metres between the surveys, which is land change, not survey
    offset, and one such segment outweighs hundreds of others. Medians need no such rule.
    """
    v = np.asarray(values, dtype="float64")
    if v.size < 3:
        return np.ones(v.size, dtype=bool)
    med = float(np.median(v))
    nmad = 1.4826 * float(np.median(np.abs(v - med)))
    if nmad == 0.0:
        return np.ones(v.size, dtype=bool)
    return np.abs(v - med) <= k * nmad


def _anova(values: Sequence[float], groups: Sequence) -> tuple[int, int, float, float]:
    """(n, groups, total sum of squares, between-group sum of squares) of a one-way layout."""
    v = np.asarray(values, dtype="float64")
    if v.size == 0:
        return 0, 0, 0.0, 0.0
    _, idx = np.unique(np.asarray([str(x) for x in groups]), return_inverse=True)   # one pass, not one per group
    counts, sums = np.bincount(idx), np.bincount(idx, weights=v)
    mean = v.mean()
    total = float(((v - mean) ** 2).sum())
    between = float((counts * (sums / counts - mean) ** 2).sum())
    return int(v.size), int(counts.size), total, between


def eta_squared(values: Sequence[float], groups: Sequence) -> float | None:
    """Share of the variance of ``values`` between the means of ``groups`` (one-way ANOVA eta squared)."""
    n, _, total, between = _anova(values, groups)
    if n < 2 or total == 0.0:
        return None
    return between / total


def _r3(x: float | None) -> float | None:
    return round(x, 3) if x is not None else None


def omega_squared(values: Sequence[float], groups: Sequence, df_removed: int = 0) -> float | None:
    """eta squared corrected for the number of groups (one-way ANOVA omega squared).

    (SS_between - df_between * MS_within) / (SS_total + MS_within). eta squared grows with the
    number of groups even when they explain nothing (by (k-1)/(n-1) on average), so factors with
    3 levels and with 500 cannot be compared on it; omega squared is about 0 for a factor that
    explains no more than chance, whatever its levels, and below 0 when it explains less.
    ``df_removed`` is the degrees of freedom already spent on ``values`` (block means removed
    before the call); they come out of the between-group term.
    """
    n, k, total, between = _anova(values, groups)
    df_between, df_within = k - 1 - df_removed, n - k
    if n < 2 or total == 0.0 or df_between < 1 or df_within < 1:
        return None
    ms_within = (total - between) / df_within
    return (between - df_between * ms_within) / (total + ms_within)


def _resampled_medians(rng, v: np.ndarray, n: int, block: int = 100) -> np.ndarray:
    """Medians of ``n`` resamples (with replacement) of ``v``, drawn ``block`` at a time to bound memory."""
    return np.concatenate([np.median(rng.choice(v, (min(block, n - i), v.size)), axis=1) for i in range(0, n, block)])


def bootstrap_median_diff(a: Sequence[float], b: Sequence[float], n: int = BOOT, seed: int = SEED) -> dict | None:
    """Median(b) - median(a) with a percentile bootstrap 95% interval."""
    a, b = np.asarray(a, dtype="float64"), np.asarray(b, dtype="float64")
    if a.size < 2 or b.size < 2:
        return None
    rng = np.random.default_rng(seed)
    diffs = _resampled_medians(rng, b, n) - _resampled_medians(rng, a, n)
    return {"difference_m": round(float(np.median(b) - np.median(a)), 3),
            "ci95_m": [round(float(np.percentile(diffs, 2.5)), 3), round(float(np.percentile(diffs, 97.5)), 3)],
            "n": [int(a.size), int(b.size)], "resamples": n, "seed": seed}


def bootstrap_median(v: Sequence[float], n: int = BOOT, seed: int = SEED) -> dict | None:
    """Median of ``v`` with a percentile bootstrap 95% interval."""
    v = np.asarray(v, dtype="float64")
    if v.size < 2:
        return None
    meds = _resampled_medians(np.random.default_rng(seed), v, n)
    return {"median_m": round(float(np.median(v)), 3),
            "ci95_m": [round(float(np.percentile(meds, 2.5)), 3), round(float(np.percentile(meds, 97.5)), 3)],
            "n": int(v.size), "resamples": n, "seed": seed}


def bilinear_many(z: np.ndarray, rows: np.ndarray, cols: np.ndarray) -> np.ndarray:
    """Bilinear values of a grid at fractional (row, col) pixel-centre positions; NaN outside or next to a gap."""
    z = np.asarray(z, dtype="float64")
    r0, c0 = np.floor(rows).astype(int), np.floor(cols).astype(int)
    ok = (r0 >= 0) & (c0 >= 0) & (r0 + 1 < z.shape[0]) & (c0 + 1 < z.shape[1])
    out = np.full(rows.shape, np.nan)
    r0, c0, tr, tc = r0[ok], c0[ok], (rows - np.floor(rows))[ok], (cols - np.floor(cols))[ok]
    v = (z[r0, c0] * (1 - tc) + z[r0, c0 + 1] * tc) * (1 - tr) + (z[r0 + 1, c0] * (1 - tc) + z[r0 + 1, c0 + 1] * tc) * tr
    out[ok] = v
    return out


def cell_of(x: float, y: float, size: float = CELL_M) -> str:
    return f"{int(math.floor(x / size))}_{int(math.floor(y / size))}"


def segment_stats(diff: np.ndarray) -> dict:
    d = np.asarray(diff, dtype="float64")
    d = d[np.isfinite(d)]
    s = summarize(d)
    return {"n": int(d.size), "median_m": s.get("median_m"), "nmad_m": s.get("nmad_m"), "mean_m": s.get("mean_m")}


# -- HTTP range reads -------------------------------------------------------------

def _ssl() -> ssl.SSLContext:
    return ssl.create_default_context(cafile=CA_BUNDLE)


class _Throttle:
    """One pace for every thread: a minimum gap between requests, and a shared pause after a 429."""

    def __init__(self, gap_s: float):
        self.gap_s, self.lock, self.next_ok, self.pause_until = gap_s, threading.Lock(), 0.0, 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            start = max(now, self.next_ok, self.pause_until)
            self.next_ok = start + self.gap_s
        time.sleep(max(0.0, start - time.monotonic()))

    def pause(self, seconds: float) -> None:
        with self.lock:
            self.pause_until = max(self.pause_until, time.monotonic() + seconds)


THROTTLE = _Throttle(REQUEST_GAP_S)      # USGS rockyweb: rate-limited, so paced
S3_THROTTLE = _Throttle(0.0)             # NOAA on S3: no gap, but the same shared pause after a 429 or 503


class RangeFile(io.RawIOBase):
    """A read-only, seekable view of a remote file that fetches fixed blocks by HTTP Range and counts bytes."""

    user_agent = USER_AGENT

    def __init__(self, url: str, block: int = 1 << 18, throttle: _Throttle | None = None):
        super().__init__()
        self.url, self.block, self.pos, self.cache = url, block, 0, {}
        self.throttle = THROTTLE if throttle is None else throttle
        # The first block's response also gives the file's size, ETag and date: no separate HEAD request.
        for k in range(5):                      # a body cut off part-way is read again
            resp = self._open((0, block - 1))
            h = resp.headers
            try:
                data = resp.read()
                break
            except (http.client.IncompleteRead, ConnectionError, TimeoutError):
                if k == 4:
                    raise
                time.sleep(2.0 ** (k + 1))
        self.bytes_read, self.requests = len(data), 1
        rng = h.get("Content-Range") or ""
        if resp.status == 206 and "/" in rng:
            self.size = int(rng.rsplit("/", 1)[1])
        elif resp.status == 200:
            self.size = len(data)              # the server ignored the range and sent the whole file
        else:
            raise IOError(f"unexpected response {resp.status} {rng!r} from {url}")
        for i in range(0, len(data), block):
            self.cache[i // block] = data[i:i + block]
        self.head = {"etag": (h.get("ETag") or "").strip('"') or None, "last_modified": h.get("Last-Modified"),
                     "content_length": self.size}

    def _open(self, rng, attempts: int = 12):
        headers = {"User-Agent": self.user_agent}
        if rng is not None:
            headers["Range"] = f"bytes={rng[0]}-{rng[1]}"
        for k in range(attempts):
            req = urllib.request.Request(self.url, headers=headers)
            self.throttle.wait()
            try:
                return urllib.request.urlopen(req, context=_ssl(), timeout=180)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or k == attempts - 1:
                    raise
                wait = e.headers.get("Retry-After")
                pause = min(float(wait) if wait and wait.isdigit() else 2.0 ** (k + 2), 300.0)
                if e.code in (429, 503):
                    self.throttle.pause(pause)
                else:
                    time.sleep(pause)
            except (urllib.error.URLError, TimeoutError, ConnectionError):
                if k == attempts - 1:
                    raise
                time.sleep(2.0 ** (k + 1))
        raise RuntimeError(f"no response from {self.url}")

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = off if whence == 0 else (self.pos + off if whence == 1 else self.size + off)
        return self.pos

    def _read_range(self, lo: int, hi: int, attempts: int = 5) -> bytes:
        """Bytes lo..hi, read again when the connection drops part-way through the body."""
        for k in range(attempts):
            try:
                data = self._open((lo, hi)).read()
            except (http.client.IncompleteRead, urllib.error.URLError, TimeoutError, ConnectionError):
                data = b""
            if len(data) == hi - lo + 1:
                return data
            if k < attempts - 1:
                time.sleep(2.0 ** (k + 1))
        raise IOError(f"short range read from {self.url} ({lo}-{hi}) after {attempts} attempts")

    def _blk(self, i: int) -> bytes:
        if i not in self.cache:
            lo = i * self.block
            hi = min(self.size, lo + self.block) - 1
            data = self._read_range(lo, hi)
            self.bytes_read += len(data)
            self.requests += 1
            self.cache[i] = data
        return self.cache[i]

    def readinto(self, b) -> int:
        n = min(len(b), self.size - self.pos)
        if n <= 0:
            return 0
        out = bytearray()
        while len(out) < n:
            i, o = divmod(self.pos + len(out), self.block)
            out += self._blk(i)[o:o + n - len(out)]
        b[:n] = out
        self.pos += n
        return n


def _chunk_size(header) -> int:
    for v in header.vlrs:
        if getattr(v, "user_id", "") == "laszip encoded":
            data = getattr(v, "record_data", None)
            if data is None and hasattr(v, "record_data_bytes"):
                data = v.record_data_bytes()
            if data and len(data) >= 16:
                return int.from_bytes(bytes(data[12:16]), "little")
    return 50_000


# -- catalogues -------------------------------------------------------------------

def tnm_params(dataset: str, bbox: Sequence[float] = PR_BBOX) -> dict:
    """The TNM API query of one dataset over ``bbox`` (paging is added by ``tnm_listing``)."""
    return {"datasets": dataset, "bbox": ",".join(f"{v}" for v in bbox)}


def lpc_tiles() -> tuple[dict[str, dict], dict]:
    """USGS LPC tiles of the 2016 survey over PR_BBOX, by tile, and the lookup's answers (``tnm_listing``).

    The listing is paged strictly: a page that is incomplete is asked again rather than read as the end
    (an earlier pager stopped at the first empty page). A tile listed twice with one URL counts once;
    with two different URLs it raises.
    """
    items, info = tnm_listing(tnm_params(LPC_DATASET))
    out: dict[str, dict] = {}
    for it in items:
        if not str(it.get("title", "")).startswith(LPC_TITLE):
            continue
        url = it.get("downloadLazURL") or it.get("downloadURL")
        t = tile_id(url or "")
        if not (t and url and url.endswith(".laz")):
            continue
        if t in out:
            if out[t]["url"] != url:
                raise ValueError(f"tile {t} listed with two URLs: {out[t]['url']} and {url}")
            continue
        out[t] = {"tile": t, "url": url, "size_bytes": it.get("sizeInBytes"), "bbox": it.get("boundingBox"),
                  "metadata_url": it.get("metaUrl")}
    return out, {**info, "kept": len(out)}


def noaa_tiles() -> dict[str, dict]:
    """NOAA 8630 COPC tiles from an anonymous S3 listing: {tile: {tile, key, url, size_bytes, file_day}}."""
    import xml.etree.ElementTree as ET

    out, token = {}, None
    while True:
        q = {"list-type": "2", "prefix": NOAA_PREFIX, "max-keys": "1000"}
        if token:
            q["continuation-token"] = token
        root = ET.fromstring(get(f"{NOAA_BUCKET}/?{urllib.parse.urlencode(q)}"))
        ns = {"s3": root.tag[1:].split("}")[0]} if root.tag.startswith("{") else {}
        pre = "s3:" if ns else ""
        for c in root.findall(f"{pre}Contents", ns):
            key = c.findtext(f"{pre}Key", default="", namespaces=ns)
            parsed = noaa_key(key)
            if parsed is None:
                continue
            day, tile = parsed
            if tile in out:
                raise ValueError(f"tile {tile} listed twice: {out[tile]['key']} and {key}")
            out[tile] = {"tile": tile, "key": key, "url": f"{NOAA_BUCKET}/{key}", "file_day": day.isoformat(),
                         "size_bytes": int(c.findtext(f"{pre}Size", default="0", namespaces=ns)),
                         "etag_listed": (c.findtext(f"{pre}ETag", default="", namespaces=ns) or "").strip('"') or None}
        if (root.findtext(f"{pre}IsTruncated", default="false", namespaces=ns) or "").lower() != "true":
            return out
        token = root.findtext(f"{pre}NextContinuationToken", default="", namespaces=ns)
        if not token:
            raise ValueError("truncated S3 listing without a continuation token")


def dem_2018_tiles() -> tuple[list[dict], dict]:
    """2018 1 m DEM tiles (``_PR_PRVI_*_2018.tif``) over PR_BBOX, once each by URL, and the lookup's answers.

    The API repeats an item at a later offset and counts it in ``total`` (D's runs listed one tile
    twice); ``tnm_listing`` drops the repeat and this keeps one row per URL in any case.
    """
    items, info = tnm_listing(tnm_params(DEM_2018_DATASET))
    out: dict[str, dict] = {}
    for it in items:
        url = str(it.get("downloadURL", ""))
        if "_PR_PRVI_" in url and url.endswith("_2018.tif") and url not in out:
            out[url] = {"url": url, "bbox": it.get("boundingBox"), "title": it.get("title")}
    return [out[u] for u in sorted(out)], {**info, "kept": len(out)}


def core_tiles(config: Mapping) -> dict[str, str]:
    out = {}
    for site in config.get("sites", []):
        for part in site.get("lidar_2016", []):
            t = tile_id(part.get("url", ""))
            if t:
                out[t] = site["site_id"]
    return out


# -- per-tile work ----------------------------------------------------------------

class _Rasters:
    """Per-thread open rasters (2018 DEM, WorldCover, geoid grids); the least recently used are closed past ``keep``."""

    def __init__(self, keep: int = RASTERS_KEEP, opener=None):
        self.local, self.keep, self.opener = threading.local(), keep, opener

    def get(self, url: str):
        cache = getattr(self.local, "cache", None)
        if cache is None:
            cache = self.local.cache = OrderedDict()
        if url in cache:
            cache.move_to_end(url)
            return cache[url]
        if self.opener is None:
            import rasterio

            src = rasterio.open("/vsicurl/" + url)
        else:
            src = self.opener(url)
        cache[url] = src
        while len(cache) > self.keep:
            cache.popitem(last=False)[1].close()
        return src


RASTERS = _Rasters()


def dem_tiles_over(lon: np.ndarray, lat: np.ndarray, dem_tiles: Sequence[Mapping]) -> list[str]:
    """2018 DEM tiles whose lon/lat box overlaps the points' lon/lat box."""
    x0, x1, y0, y1 = float(np.min(lon)), float(np.max(lon)), float(np.min(lat)), float(np.max(lat))
    hits = []
    for d in dem_tiles:
        b = d.get("bbox") or {}
        if b and b["minX"] <= x1 and x0 <= b["maxX"] and b["minY"] <= y1 and y0 <= b["maxY"]:
            hits.append(d["url"])
    return hits


def _reference(x: np.ndarray, y: np.ndarray, dem_tiles: Sequence[Mapping]) -> tuple[np.ndarray, np.ndarray, np.ndarray, list[str]]:
    """2018 DEM height, 2018 slope and the eroded open/built-up mask at EPSG:6566 points (one chunk's points)."""
    from pyproj import Transformer
    from rasterio.windows import Window

    lon, lat = Transformer.from_crs(SOURCE_CRS, "EPSG:4326", always_xy=True).transform(x, y)
    z18 = np.full(x.shape, np.nan)
    slope = np.full(x.shape, np.nan)
    used = []
    for url in dem_tiles_over(lon, lat, dem_tiles):
        src = RASTERS.get(url)
        zone = GRID_ZONE.get(src.crs.to_string()) if src.crs else None
        if zone is None:
            continue
        ux, uy = Transformer.from_crs(SOURCE_CRS, CORE_CRS[zone], always_xy=True).transform(x, y)
        a, _, c, _, e, f = tuple(src.transform)[:6]
        colf, rowf = (np.asarray(ux) - c) / a - 0.5, (np.asarray(uy) - f) / e - 0.5
        need = np.isnan(z18) & np.isfinite(colf)
        if not need.any():
            break
        c0, c1 = int(np.floor(colf[need].min())) - 2, int(np.ceil(colf[need].max())) + 3
        r0, r1 = int(np.floor(rowf[need].min())) - 2, int(np.ceil(rowf[need].max())) + 3
        c0, r0 = max(c0, 0), max(r0, 0)
        c1, r1 = min(c1, src.width), min(r1, src.height)
        if c1 - c0 < 3 or r1 - r0 < 3:
            continue
        win = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), masked=True).astype("float64").filled(np.nan)
        zs = bilinear_many(win, rowf - r0, colf - c0)
        sl = horn_slope(win, cell_m=abs(a))
        ri, ci = np.rint(rowf - r0).astype(int), np.rint(colf - c0).astype(int)
        inside = (ri >= 0) & (ci >= 0) & (ri < sl.shape[0]) & (ci < sl.shape[1])
        sv = np.full(x.shape, np.nan)
        sv[inside] = sl[ri[inside], ci[inside]]
        fill = need & np.isfinite(zs)
        z18[fill], slope[fill] = zs[fill], sv[fill]
        used.append(url)
    # WorldCover 2021, eroded by one cell; points are grouped by 3-degree WorldCover tile
    keep = np.zeros(x.shape, dtype=bool)
    lon, lat = np.asarray(lon), np.asarray(lat)
    key = np.floor(lon / 3.0).astype(int) * 1000 + np.floor(lat / 3.0).astype(int)   # one key per WorldCover tile
    for k in np.unique(key):
        sel = key == k
        i = int(np.argmax(sel))
        name = worldcover_tile(float(lon[i]), float(lat[i]))
        wc_url = WORLDCOVER.format(tile=name)
        src = RASTERS.get(wc_url)
        a, _, c, _, e, f = tuple(src.transform)[:6]
        colf, rowf = (np.asarray(lon)[sel] - c) / a, (np.asarray(lat)[sel] - f) / e
        c0, c1 = int(np.floor(colf.min())) - 2, int(np.ceil(colf.max())) + 3
        r0, r1 = int(np.floor(rowf.min())) - 2, int(np.ceil(rowf.max())) + 3
        cover = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), boundless=True, fill_value=0)
        ok = erode(np.isin(cover, list(KEEP_CLASSES)), WC_ERODE_CELLS)
        keep[sel] = ok[np.floor(rowf - r0).astype(int), np.floor(colf - c0).astype(int)]
        used.append(wc_url)
    return z18, slope, keep, used


def _sample_native(src, x: np.ndarray, y: np.ndarray) -> np.ndarray:
    """Bilinear values of an open raster at points already in its CRS; NaN outside it or next to nodata."""
    from rasterio.windows import Window

    a, _, c, _, e, f = tuple(src.transform)[:6]
    colf, rowf = (np.asarray(x) - c) / a - 0.5, (np.asarray(y) - f) / e - 0.5
    c0, c1 = max(int(np.floor(colf.min())) - 1, 0), min(int(np.ceil(colf.max())) + 2, src.width)
    r0, r1 = max(int(np.floor(rowf.min())) - 1, 0), min(int(np.ceil(rowf.max())) + 2, src.height)
    if c1 - c0 < 2 or r1 - r0 < 2:
        return np.full(np.shape(x), np.nan)
    win = src.read(1, window=Window(c0, r0, c1 - c0, r1 - r0), masked=True).astype("float64").filled(np.nan)
    return bilinear_many(win, rowf - r0, colf - c0)


def cell_medians(x: np.ndarray, y: np.ndarray, d: np.ndarray, size: float = PAIR_CELL_M, min_n: int = PAIR_CELL_MIN) -> dict:
    """Median of ``d`` per ``size`` m cell of (x, y), for cells with at least ``min_n`` values: {"i_j": [n, median]}."""
    if d.size == 0:
        return {}
    ci, cj = np.floor(np.asarray(x) / size).astype(np.int64), np.floor(np.asarray(y) / size).astype(np.int64)
    key = ci * 1_000_000 + cj
    order = np.argsort(key, kind="stable")
    ks, ds = key[order], np.asarray(d)[order]
    cuts = np.flatnonzero(np.diff(ks)) + 1
    out = {}
    for lo, hi in zip(np.r_[0, cuts], np.r_[cuts, ks.size]):
        if hi - lo >= min_n:
            k = int(ks[lo])
            out[f"{k // 1_000_000}_{k % 1_000_000}"] = [int(hi - lo), round(float(np.median(ds[lo:hi])), 3)]
    return out


def _measure(rec: dict, pooled: dict, x: np.ndarray, y: np.ndarray, z: np.ndarray, gt: np.ndarray, src: np.ndarray,
             dem_tiles: Sequence[Mapping], dem16, core: Mapping | None, tag: Mapping, scan: np.ndarray | None = None) -> None:
    """Compare one batch of 2016 ground points (EPSG:6566, PRVD02 through GEOID12B) with the 2018 DEM and the 2016 DEM.

    Adds the batch's points to ``pooled`` and one segment per PointSourceId (flight line) to ``rec``; ``tag`` says
    which part of the tile the batch is (a LAZ chunk, or the COPC levels read).
    """
    from pyproj import Transformer

    z18, slope, cover_ok, used = _reference(x, y, dem_tiles)
    rec["rasters"].extend(u for u in used if u not in rec["rasters"])
    keep = np.isfinite(z18) & (slope < MAX_SLOPE_DEG) & cover_ok
    diff = z - z18
    z16 = _sample_native(dem16, x, y) if dem16 is not None else np.full(x.shape, np.nan)
    z16[z16 < -1.0e4] = np.nan                    # the 2016 DEM's nodata is -999999
    both = keep & np.isfinite(z16)
    pooled["point_minus_2018"].append(diff[keep])
    pooled["dem2016_minus_2018"].append((z16 - z18)[both])
    pooled["point_minus_dem2016"].append((z - z16)[both])
    if core:
        ux, uy = Transformer.from_crs(SOURCE_CRS, core["crs"], always_xy=True).transform(x[keep], y[keep])
        bx0, by0, bx1, by1 = core["bounds"]
        inside = (ux >= bx0) & (ux < bx1) & (uy > by0) & (uy <= by1)
        pooled["in_core"].append(diff[keep][inside])
    for sid in np.unique(src):
        sel = src == sid
        k = sel & keep
        st = segment_stats(diff[k])
        rec["segments"].append({
            **tag, "source_id": int(sid), "ground": int(sel.sum()), "kept": int(k.sum()),
            "gps_min": round(float(gt[sel].min()), 3), "gps_max": round(float(gt[sel].max()), 3),
            "gps_median": round(float(np.median(gt[sel])), 3),
            "x_median": round(float(np.median(x[sel])), 1), "y_median": round(float(np.median(y[sel])), 1),
            "z_median": round(float(np.median(z[sel])), 2),
            "median_m": st["median_m"], "nmad_m": st["nmad_m"], "mean_m": st["mean_m"],
            "cells": cell_medians(x[k], y[k], diff[k]),
            **({"scan": scan_bins(scan[k], diff[k])} if scan is not None else {})})


def scan_bins(angle_deg: np.ndarray, diff: np.ndarray) -> list[list]:
    """[points, median offset or None] of one line's kept points in each signed scan-angle bin (SCAN_BINS_DEG)."""
    a, d = np.asarray(angle_deg, dtype="float64"), np.asarray(diff, dtype="float64")
    ok = np.isfinite(a) & np.isfinite(d)
    idx = np.digitize(a[ok], SCAN_BINS_DEG[1:-1])
    out = []
    for b in range(len(SCAN_BINS_DEG) - 1):
        v = d[ok][idx == b]
        out.append([int(v.size), round(float(np.median(v)), 4) if v.size >= SCAN_MIN else None])
    return out


def _scan_deg(p, ok: np.ndarray) -> np.ndarray | None:
    """Signed scan angle in degrees of the points ``ok`` (LAS 1.4 scan_angle, or the older whole-degree rank)."""
    names = set(p.point_format.dimension_names)
    if "scan_angle" in names:
        return np.asarray(p.scan_angle, dtype="float64")[ok] * SCAN_UNIT_DEG
    if "scan_angle_rank" in names:
        return np.asarray(p.scan_angle_rank, dtype="float64")[ok]
    return None


def _new_record(entry: Mapping, f: RangeFile) -> tuple[dict, dict]:
    rec = {"tile": entry["tile"], "url": entry["url"], "head": f.head, "segments": [], "rasters": [],
           "scan_bins_deg": list(SCAN_BINS_DEG)}
    pooled = {"point_minus_2018": [], "dem2016_minus_2018": [], "point_minus_dem2016": [], "in_core": []}
    return rec, pooled


def _open_dem16(tile: str):
    """The 2016 OPR DEM tile of the same name, open over HTTP, or None where the project published none."""
    import rasterio

    url = OPR_2016.format(tile=tile)
    try:
        return url, rasterio.open("/vsicurl/" + url)
    except rasterio.errors.RasterioIOError:
        return None, None


def _finish(rec: dict, pooled: Mapping, core: Mapping | None, f: RangeFile) -> dict:
    cat = {k: (np.concatenate(v) if v else np.array([])) for k, v in pooled.items()}
    rec["kept"] = segment_stats(cat["point_minus_2018"])
    rec["same_points"] = {k: segment_stats(cat[k]) for k in ("dem2016_minus_2018", "point_minus_dem2016")}
    if core:
        rec["in_core_box"] = segment_stats(cat["in_core"])
    rec["bytes_read"], rec["requests"] = f.bytes_read, f.requests
    return rec


def _ground(p) -> np.ndarray:
    """Ground points (class 2), not withheld and not flagged overlap."""
    return ((np.asarray(p.classification) == 2) & ~np.asarray(p.withheld, dtype=bool)
            & ~np.asarray(p.overlap, dtype=bool))


def fetch_tile_laz(entry: Mapping, dem_tiles: Sequence[Mapping]) -> dict:
    """USGS copy: read four LAZ chunks of one 2016 tile from rockyweb and measure their ground points."""
    import laspy

    f = RangeFile(entry["url"])
    rec, pooled = _new_record(entry, f)
    core = entry.get("core")
    rec["dem_2016_url"], dem16 = _open_dem16(entry["tile"])
    try:
        with laspy.open(io.BufferedReader(f, buffer_size=1 << 16)) as r:
            h = r.header
            crs = h.parse_crs()
            rec.update({"las_version": str(h.version), "point_format": h.point_format.id,
                        "point_count": int(h.point_count), "gps_time_type": int(h.global_encoding.gps_time_type),
                        "crs": crs.name if crs is not None else None})
            size = _chunk_size(h)
            n_chunks = max(1, math.ceil(h.point_count / size))
            chunks = sorted({min(n_chunks - 1, int(round(fr * (n_chunks - 1)))) for fr in CHUNK_FRACTIONS})
            rec["chunk_size"], rec["chunks_read"], rec["chunk_count"] = size, chunks, n_chunks
            for ch in chunks:
                r.seek(ch * size)
                p = r.read_points(size)
                ok = _ground(p)
                if ok.any():
                    _measure(rec, pooled, np.asarray(p.x)[ok], np.asarray(p.y)[ok], np.asarray(p.z)[ok],
                             np.asarray(p.gps_time)[ok], np.asarray(p.point_source_id)[ok], dem_tiles, dem16, core,
                             {"chunk": int(ch)}, scan=_scan_deg(p, ok))
    finally:
        if dem16 is not None:
            dem16.close()
    return _finish(rec, pooled, core, f)


def fetch_tile_copc(entry: Mapping, dem_tiles: Sequence[Mapping]) -> dict:
    """NOAA copy: read COPC levels 0..COPC_LEVELS of one tile from S3, move heights to GEOID12B and measure them."""
    import laspy
    from pyproj import Transformer

    f = RangeFile(entry["url"], block=NOAA_BLOCK, throttle=S3_THROTTLE)
    rec, pooled = _new_record(entry, f)
    rec.update({"key": entry["key"], "file_day": entry["file_day"], "levels_read": f"0-{COPC_LEVELS}"})
    core = entry.get("core")
    rec["dem_2016_url"], dem16 = _open_dem16(entry["tile"])
    try:
        r = laspy.CopcReader(f)
        h = r.header
        crs = h.parse_crs()
        if crs is None:
            raise ValueError(f"{entry['key']}: no CRS in the header")
        horiz = crs.sub_crs_list[0] if crs.is_compound else crs
        rec.update({"las_version": str(h.version), "point_format": h.point_format.id,
                    "point_count": int(h.point_count), "gps_time_type": int(h.global_encoding.gps_time_type),
                    "crs": crs.name, "horizontal_epsg": horiz.to_epsg()})
        p = r.query(level=range(0, COPC_LEVELS + 1))
        rec["points_read"] = int(len(p))
        ok = _ground(p)
        rec["ground_read"] = int(ok.sum())
        gt_all = np.asarray(p.gps_time)
        if gt_all.size:
            rec["gps_all_min"], rec["gps_all_max"] = round(float(gt_all.min()), 3), round(float(gt_all.max()), 3)
            rec["point_days"] = day_counts(gt_all, ok)        # every point read, and its ground points, by AST day
        if ok.any():
            ux, uy = np.asarray(p.x)[ok], np.asarray(p.y)[ok]
            x, y = Transformer.from_crs(horiz, SOURCE_CRS, always_xy=True).transform(ux, uy)
            lon, lat = Transformer.from_crs(horiz, "EPSG:6318", always_xy=True).transform(ux, uy)
            lon, lat = np.asarray(lon) % 360.0, np.asarray(lat)      # the PROJ geoid grids run 0..360 east
            n18 = _sample_native(RASTERS.get(GEOID_GRIDS["GEOID18"]), lon, lat)
            n12 = _sample_native(RASTERS.get(GEOID_GRIDS["GEOID12B"]), lon, lat)
            if not (np.isfinite(n18).all() and np.isfinite(n12).all()):
                raise ValueError(f"{entry['key']}: points outside the geoid grids")
            rec["geoid18_minus_geoid12b_m"] = {"median": round(float(np.median(n18 - n12)), 4),
                                               "min": round(float(np.min(n18 - n12)), 4),
                                               "max": round(float(np.max(n18 - n12)), 4)}
            _measure(rec, pooled, np.asarray(x), np.asarray(y), to_geoid12b(np.asarray(p.z)[ok], n18, n12),
                     np.asarray(p.gps_time)[ok], np.asarray(p.point_source_id)[ok], dem_tiles, dem16, core,
                     {"levels": f"0-{COPC_LEVELS}"}, scan=_scan_deg(p, ok))
    finally:
        if dem16 is not None:
            dem16.close()
    return _finish(rec, pooled, core, f)


def core_boxes(config: Mapping) -> dict[str, dict]:
    """Per 2016 core tile: its site, and the site's core box (CRS and bounds) from the 2016-vs-2018 comparison."""
    out = {}
    for site in config.get("sites", []):
        box = site.get("core_2016_vs_2018") or {}
        for part in site.get("lidar_2016", []):
            t = tile_id(part.get("url", ""))
            if t and box.get("bounds"):
                out[t] = {"site": site["site_id"], "crs": box["crs"], "bounds": box["bounds"]}
    return out


def _run(todo: Sequence[str], entries: Mapping[str, Mapping], reader, dem: Sequence[Mapping], cores: Mapping,
         cache: Path, workers: int) -> None:
    """Read ``todo`` tiles with ``reader`` on ``workers`` threads; one JSON (or .error) per tile in ``cache``."""
    def timed(entry: Mapping) -> dict:
        t0 = time.monotonic()
        rec = reader(entry, dem)
        rec["seconds"] = round(time.monotonic() - t0, 1)
        return rec

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = {pool.submit(timed, {**entries[t], "core": cores.get(t)}): t for t in todo}
        for fut in as_completed(futs):
            t = futs.pop(fut)                               # a finished tile's record is not held to the end
            done += 1
            try:
                rec = fut.result()
                rec["core_site"] = (cores.get(t) or {}).get("site")
                tmp = cache / f"{t}.json.part"
                tmp.write_text(json.dumps(rec))
                tmp.replace(cache / f"{t}.json")          # a tile file is whole or absent
                (cache / f"{t}.error").unlink(missing_ok=True)
                print(f"[{done}/{len(todo)}] {t} kept {rec['kept']['n']} median {rec['kept']['median_m']} "
                      f"{rec['bytes_read'] / 1e6:.1f} MB {rec['requests']} req {rec['seconds']} s", flush=True)
            except Exception as exc:  # noqa: BLE001 - one tile's failure is recorded and the run goes on
                (cache / f"{t}.error").write_text(f"{type(exc).__name__}: {exc}")
                print(f"[{done}/{len(todo)}] {t} FAILED {type(exc).__name__}: {exc}", flush=True)


def cached(path: Path, needs: str | None = None) -> bool:
    """A tile file is done when it exists and, if ``needs`` is given, its record holds that key
    (tiles read before a measurement was added are read again)."""
    if not path.exists():
        return False
    return needs is None or needs in json.loads(path.read_text())


def fetch(args) -> int:
    _gdal_env()
    config = json.loads(CONFIG_PATH.read_text())
    cores = core_boxes(config)
    dem, dem_lookup = dem_2018_tiles()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    dem_query = f"{TNM_API}?datasets={DEM_2018_DATASET}&bbox={','.join(map(str, PR_BBOX))} (_PR_PRVI_*_2018.tif)"
    if args.source == "usgs":
        entries, lpc_lookup = lpc_tiles()
        work, reader = USGS_DIR, fetch_tile_laz
        chosen = sorted(t for t in entries if t in cores or every_third(t))
        meta = {"lpc_query": f"{TNM_API}?datasets={LPC_DATASET}&bbox={','.join(map(str, PR_BBOX))} (title {LPC_TITLE!r})",
                "lpc_tiles": len(entries), "lpc_lookup": lpc_lookup}
    else:
        work, entries, reader = WORK_DIR, noaa_tiles(), fetch_tile_copc
        chosen = read_order(entries, first=cores)
        meta = {"noaa_query": f"{NOAA_BUCKET}/?list-type=2&prefix={NOAA_PREFIX} (keys <YYYYMMDD>_<tile>.copc.laz)",
                "noaa_inport": NOAA_INPORT, "noaa_metadata": NOAA_METADATA, "noaa_metadata_etag": etag(NOAA_METADATA),
                "copc_levels_read": f"0-{COPC_LEVELS}",
                "noaa_tiles": len(entries),
                "file_day": {t: e["file_day"] for t, e in sorted(entries.items())}}
    full = list(chosen)
    if args.only:
        only = set(args.only.split(","))
        chosen = [t for t in chosen if t in only]
    if args.limit:
        chosen = chosen[: args.limit]
    cache = work / "tiles"
    cache.mkdir(parents=True, exist_ok=True)
    (work / "catalogue.json").write_text(json.dumps({
        "fetched": now, "source": args.source, **meta, "dem_2018_query": dem_query, "dem_2018_lookup": dem_lookup,
        "dem_2018_tiles": dem,
        "core_tiles": cores, "chosen": full}, indent=1))
    needs = "scan_bins_deg" if args.source == "noaa" else None
    todo = ([t for t in chosen if not (cache / f"{t}.json").exists()]          # tiles never read come first,
            + [t for t in chosen if (cache / f"{t}.json").exists() and not cached(cache / f"{t}.json", needs)])  # re-reads last
    print(f"{args.source}: {len(entries)} tiles, {len(dem)} 2018 DEM tiles; {len(full)} in order, "
          f"{len(chosen)} selected, {len(todo)} to fetch", flush=True)
    _run(todo, entries, reader, dem, cores, cache, args.workers or (6 if args.source == "noaa" else 3))
    return 0


def file_day_level(levels: Sequence[tuple[int, Mapping]], file_day: str) -> list | None:
    """The first octree level whose points include ``file_day``: [level, points, ground points], or None.

    ``levels`` is [(level, day_counts)] in the order read, day_counts as ``day_counts`` gives them.
    """
    for level, days in levels:
        n = days.get(file_day)
        if n and n[0] > 0:
            return [level, n[0], n[1]]
    return None


def first_day_after_file_day(tiles: Iterable[Mapping]) -> list[str]:
    """Tiles whose earliest sampled point day is later than NOAA's file-name day."""
    return sorted(t["tile"] for t in tiles if t.get("file_day") and t.get("point_days")
                  and min(t["point_days"]) > t["file_day"])


def depth(args) -> int:
    """Read deeper COPC levels of the tiles whose sampled points start after their file-name day, until it shows."""
    import laspy

    cache = WORK_DIR / "tiles"
    tiles = [json.loads(q.read_text()) for q in sorted(cache.glob("*.json"))]
    todo = args.only.split(",") if args.only else first_day_after_file_day(tiles)
    by_id = {t["tile"]: t for t in tiles}
    rows = []
    for tid in todo:
        rec = by_id[tid]
        f = RangeFile(rec["url"], block=NOAA_BLOCK, throttle=S3_THROTTLE)
        r = laspy.CopcReader(f)
        levels = []
        for level in range(COPC_LEVELS + 1, DEPTH_MAX_LEVEL + 1):
            pts = r.query(level=level)
            if len(pts) == 0:
                break
            levels.append((level, day_counts(np.asarray(pts.gps_time), _ground(pts))))
            if file_day_level(levels[-1:], rec["file_day"]):
                break
        hit = file_day_level(levels, rec["file_day"])
        rows.append({"tile": tid, "key": rec.get("key"), "etag": f.head["etag"], "file_day": rec["file_day"],
                     "sampled_first_day": min(rec["point_days"]), "levels_read": [lv for lv, _ in levels],
                     "file_day_level": hit[0] if hit else None, "file_day_points": hit[1] if hit else 0,
                     "file_day_ground_points": hit[2] if hit else 0, "bytes_read": f.bytes_read})
        print(json.dumps(rows[-1]), flush=True)
    out = WORK_DIR / "file_day_depth.json"
    out.write_text(json.dumps({"checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                               "rule": (f"COPC levels {COPC_LEVELS + 1}..{DEPTH_MAX_LEVEL} read in turn until the "
                                        "tile's file-name day appears among all points"),
                               "tiles": rows}, indent=1))
    print("wrote", out)
    return 0


def file_day_depth_summary(after: Sequence[str], path: Path) -> dict | None:
    """The ``depth`` results for the tiles whose sampled points start after the file-name day (None if not run)."""
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    rows = [r for r in data["tiles"] if r["tile"] in set(after)]
    return {"checked": data["checked"], "rule": data["rule"], "tiles": rows,
            "file_day_found": sum(r["file_day_level"] is not None for r in rows),
            "not_checked": sorted(set(after) - {r["tile"] for r in rows}),
            "not_found": sorted(r["tile"] for r in rows if r["file_day_level"] is None)}


# -- analysis ---------------------------------------------------------------------

def ast_day(adjusted_gps_seconds: float) -> date:
    """Local (AST, UTC-4) date of a GPS time: an evening flight stays on its own day."""
    return gps_to_utc(adjusted_gps_seconds).astimezone(AST).date()


def annotate(segs: list[dict]) -> list[dict]:
    """Attach local day, campaign, lift and 10 km cell to each segment (and its along-line spread, from its cells)."""
    lift = lifts([s["gps_median"] for s in segs])
    for s, m in zip(segs, lift):
        day = ast_day(s["gps_median"])
        s.update({"day": day.isoformat(), "campaign": campaign_of(day), "lift": m, "cell": cell_of(s["x_median"], s["y_median"])})
        if "cells" in s:
            meds = [v[1] for v in (s.get("cells") or {}).values()]
            s["along_p10_p90_m"] = (round(float(np.percentile(meds, 90) - np.percentile(meds, 10)), 3)
                                    if len(meds) >= 3 else None)
    return segs


def flatten_segments(tiles: Iterable[Mapping]) -> list[dict]:
    """Segments with enough kept points, with local day, campaign, lift and 10 km cell attached."""
    return annotate([{**s, "tile": t["tile"]} for t in tiles for s in t.get("segments", [])
                     if s["kept"] >= SEGMENT_MIN and s["median_m"] is not None])


def shared_cells_only(segs: Sequence[Mapping]) -> list[dict]:
    """Segments with only the 100 m cells that another segment also covers (all the same-place test reads)."""
    count: dict[str, int] = {}
    for s in segs:
        for c in s.get("cells") or {}:
            count[c] = count.get(c, 0) + 1
    return [{**s, "cells": {c: v for c, v in (s.get("cells") or {}).items() if count[c] >= 2}} for s in segs]


def within_group_eta2(values: Sequence[float], groups: Sequence, within: Sequence) -> dict:
    """eta and omega squared of ``groups`` after removing the mean of each ``within`` block, over blocks holding 2+ groups."""
    v, g, w = np.asarray(values, dtype="float64"), np.asarray([str(x) for x in groups]), np.asarray([str(x) for x in within])
    keep = np.zeros(v.size, dtype=bool)
    resid = np.zeros(v.size)
    blocks = 0
    for key in np.unique(w):
        sel = w == key
        if np.unique(g[sel]).size >= 2:
            keep |= sel
            resid[sel] = v[sel] - v[sel].mean()
            blocks += 1
    if blocks == 0:
        return {"blocks": 0, "segments": 0, "eta2": None, "omega2": None}
    pooled = [f"{a}|{b}" for a, b in zip(w[keep], g[keep])]
    eta, omega = eta_squared(resid[keep], pooled), omega_squared(resid[keep], pooled, df_removed=blocks - 1)
    return {"blocks": blocks, "segments": int(keep.sum()),
            "eta2": round(eta, 3) if eta is not None else None, "omega2": round(omega, 3) if omega is not None else None}


def relation(a: Mapping, b: Mapping) -> str:
    if a["campaign"] != b["campaign"]:
        return "other_campaign"
    if a["day"] != b["day"]:
        return "other_day_same_campaign"
    if a["source_id"] != b["source_id"]:
        return "same_day_other_line"
    return "same_line"


def cell_pairs(segs: Sequence[Mapping]) -> tuple[list[list], dict]:
    """Segments compared only on the 100 m cells they share.

    Returns the pairs, ``[i, j, cells, gap_m]`` with i < j and the gap the median of (cell median of i - of j), and
    the split of the variance of all cell medians on shared cells into place (between cells) and the rest.
    """
    index: dict[str, list[tuple[int, float]]] = {}
    for i, s in enumerate(segs):
        for cell, (_, med) in (s.get("cells") or {}).items():
            index.setdefault(cell, []).append((i, med))
    diffs: dict[tuple[int, int], list[float]] = {}
    shared_vals, shared_cells = [], []
    for cell, rows in index.items():
        if len(rows) < 2:
            continue
        for _, med in rows:
            shared_vals.append(med)
            shared_cells.append(cell)
        for x in range(len(rows)):
            for y in range(x + 1, len(rows)):
                (i, mi), (j, mj) = sorted((rows[x], rows[y]))
                diffs.setdefault((i, j), []).append(mi - mj)
    pairs = [[i, j, len(d), round(float(np.median(d)), 4)] for (i, j), d in sorted(diffs.items())]
    keep = robust_keep(shared_vals)
    vals = [v for v, k in zip(shared_vals, keep) if k]
    cells = [c for c, k in zip(shared_cells, keep) if k]
    return pairs, {"shared_cells": len(set(shared_cells)),
                   "place_share_on_shared_cells": {"cell_medians": len(shared_vals), "left_out": int((~keep).sum()),
                                                   "rule": f"cell medians within {OUTLIER_NMAD:g} NMAD of their median",
                                                   "eta2": _r3(eta_squared(vals, cells)), "omega2": _r3(omega_squared(vals, cells))}}


def pair_summary(segs: Sequence[Mapping], pairs: Sequence[Sequence]) -> dict:
    """Pair gaps by whether the two segments are the same line, the same day, another day or another campaign.

    Pairs from two campaigns also give a signed gap, the later campaign minus the earlier, per campaign pair; and
    each segment's own cells give how much one line's offset moves along its path inside a tile.
    """
    cats: dict[str, list[float]] = {"same_line": [], "same_day_other_line": [], "other_day_same_campaign": [],
                                    "other_campaign": []}
    signed: dict[str, list[float]] = {}
    for i, j, _, gap in pairs:
        rel = relation(segs[i], segs[j])
        cats[rel].append(abs(gap))
        ci, cj = segs[i]["campaign"], segs[j]["campaign"]
        if rel == "other_campaign" and ci is not None and cj is not None:
            signed.setdefault(f"c{max(ci, cj)}_minus_c{min(ci, cj)}", []).append(gap if ci > cj else -gap)
    along = [s["along_p10_p90_m"] for s in segs if s.get("along_p10_p90_m") is not None]
    return {"cell_m": PAIR_CELL_M, "cell_min_points": PAIR_CELL_MIN,
            "pairs": {k: {"pairs": len(v), "median_abs_gap_m": _q(v, 50), "p90_abs_gap_m": _q(v, 90)} for k, v in cats.items()},
            "other_campaign_signed_m": {k: {"pairs": len(signed[k]), "median_m": _q(signed[k], 50),
                                            **(bootstrap_median(signed[k]) or {"ci95_m": None})} for k in sorted(signed)},
            "along_line_p10_p90_spread_m": {"segments_with_3_cells": len(along), "median_m": _q(along, 50)}}


def same_place_pairs(segs: Sequence[Mapping]) -> dict:
    """``pair_summary`` and the cell-level place split, straight from segments that carry their cells."""
    pairs, cells = cell_pairs(segs)
    return {**pair_summary(segs, pairs), **cells}


def source_id_block(source_id: int) -> str:
    """PointSourceIds come in series (272-372, 1275-1294, 4004, 9000-9004 ...): the thousand they fall in."""
    return f"{int(source_id) // 1000 * 1000}-{int(source_id) // 1000 * 1000 + 999}"


def height_band(z: float | None, edges: Sequence[float] = HEIGHT_BANDS_M) -> str | None:
    """The terrain-height band of a segment (its median ground height, PRVD02), for the report's height-based areas."""
    if z is None:
        return None
    for lo, hi in zip(edges[:-1], edges[1:]):
        if lo <= z < hi:
            return f"{lo:g}-{hi:g}"
    return None


def _groups(segs: Sequence[Mapping], keys: Sequence) -> list[dict]:
    """Segment offsets per group: count, days, tiles, median and 10-90% range."""
    out = []
    for k in sorted({k for k in keys if k is not None}, key=lambda k: float(str(k).split("-")[0] or 0)):
        g = [s for s, kk in zip(segs, keys) if kk == k]
        v = [s["median_m"] for s in g]
        out.append({"group": k, "segments": len(g), "days": len({s["day"] for s in g}), "tiles": len({s["tile"] for s in g}),
                    "median_m": _q(v, 50), "p10_p90_m": [_q(v, 10), _q(v, 90)]})
    return out


def _q(v: Sequence[float], p: float) -> float | None:
    return round(float(np.percentile(v, p)), 3) if len(v) else None


def segment_summary(segs: Sequence[Mapping], pairs: Sequence[Sequence]) -> dict:
    """Everything the receipt says about segments, from the segments and their same-place pairs alone
    (as ``segments.json`` and ``pairs.json`` hold them)."""
    vals = [s["median_m"] for s in segs]
    by_campaign = {k: [s["median_m"] for s in segs if s["campaign"] == k] for k in CAMPAIGNS}
    day_rows = []
    for d in sorted({s["day"] for s in segs}):
        ds = [s for s in segs if s["day"] == d]
        dv = [s["median_m"] for s in ds]
        day_rows.append({"day": d, "campaign": ds[0]["campaign"], "segments": len(ds), "tiles": len({s["tile"] for s in ds}),
                         "lines": len({s["source_id"] for s in ds}),
                         "source_id_range": [min(s["source_id"] for s in ds), max(s["source_id"] for s in ds)],
                         "median_m": _q(dv, 50), "p10_p90_m": [_q(dv, 10), _q(dv, 90)]})
    line_days: dict[int, set] = {}
    for s in segs:
        line_days.setdefault(s["source_id"], set()).add(s["day"])
    blocks = [source_id_block(s["source_id"]) for s in segs]
    bands = [height_band(s.get("z_median")) for s in segs]
    keep = robust_keep(vals)
    core = [s for s, k in zip(segs, keep) if k]
    cvals = [s["median_m"] for s in core]
    ccells = [s["cell"] for s in core]
    cblocks = [source_id_block(s["source_id"]) for s in core]
    factors = {"campaign": [s["campaign"] for s in core], "source_id_block": cblocks,
               "height_band": [height_band(s.get("z_median")) for s in core],
               "day": [s["day"] for s in core], "lift": [s["lift"] for s in core],
               "flight_line": [f"{s['day']}|{s['source_id']}" for s in core],
               "cell_10km": ccells, "tile": [s["tile"] for s in core]}
    left_out = sorted((s for s, k in zip(segs, keep) if not k), key=lambda s: (-abs(s["median_m"]), s["tile"], s["source_id"]))
    return {
        "segments": len(segs), "tiles_with_segments": len({s["tile"] for s in segs}),
        "segment_offsets": {"median_m": _q(vals, 50), "p10_m": _q(vals, 10), "p90_m": _q(vals, 90)},
        "campaign": {"segments": {str(k): len(v) for k, v in by_campaign.items()},
                     "tiles": {str(k): len({s["tile"] for s in segs if s["campaign"] == k}) for k in CAMPAIGNS},
                     "median_m": {str(k): _q(v, 50) for k, v in by_campaign.items()},
                     "nmad_m": {str(k): (summarize(np.asarray(v)).get("nmad_m") if v else None) for k, v in by_campaign.items()},
                     "campaign0_minus_campaign1": bootstrap_median_diff(by_campaign[1], by_campaign[0]),
                     "campaign2_minus_campaign1": bootstrap_median_diff(by_campaign[1], by_campaign[2])},
        "variance_basis": {"rule": f"segments within {OUTLIER_NMAD:g} NMAD of the median segment offset",
                           "segments": len(core), "left_out": len(left_out),
                           "left_out_segments": {"columns": ["tile", "source_id", "day", "kept", "median_m", "nmad_m"],
                                                 "rows": [[s["tile"], s["source_id"], s["day"], s["kept"], s["median_m"], s["nmad_m"]]
                                                          for s in left_out]}},
        "factors": {k: {"groups": len(set(map(str, g))), "eta2": _r3(eta_squared(cvals, g)), "omega2": _r3(omega_squared(cvals, g))}
                    for k, g in factors.items()},
        "within_10km_cell": {"day": within_group_eta2(cvals, factors["day"], ccells),
                             "campaign": within_group_eta2(cvals, factors["campaign"], ccells),
                             "source_id_block": within_group_eta2(cvals, cblocks, ccells)},
        "by_source_id_block": _groups(segs, blocks),
        "by_height_band_m": _groups(segs, bands),
        "same_place": pair_summary(segs, pairs),
        "scan_angle": scan_angle_test(segs),
        "days": day_rows,
        "flight_lines": {"count": len(line_days), "ids_on_more_than_one_day": sorted(k for k, v in line_days.items() if len(v) > 1)},
        "segment_days_outside_campaigns": sorted({s["day"] for s in segs if s["campaign"] is None}),
    }


def scan_angle_test(segs: Sequence[Mapping]) -> dict:
    """Does a line's offset move with scan angle (a roll or a smile in its geometry) rather than with the ground?

    Per line, each scan-angle bin's median minus its nadir bin's; and right minus left in the same angle band
    (a roll bias flips sign across nadir, a smile does not). The bins of one line lie a few hundred metres apart
    across track, so place differences enter as scatter with no sign; a geometry error has one sign everywhere.
    """
    use = [s for s in segs if s.get("scan")]
    nadir = SCAN_LABELS.index("nadir_5")

    def stats(d: list[float]) -> dict:
        b = bootstrap_median(d) or {"median_m": _q(d, 50), "ci95_m": None, "n": len(d)}
        return {**b, "p10_p90_m": [_q(d, 10), _q(d, 90)]}

    minus_nadir = {}
    for b, lab in enumerate(SCAN_LABELS):
        if b != nadir:
            minus_nadir[lab] = stats([s["scan"][b][1] - s["scan"][nadir][1] for s in use
                                      if s["scan"][b][1] is not None and s["scan"][nadir][1] is not None])
    right_minus_left = {}
    for lo, hi, lab in ((1, 3, "5_15"), (0, 4, "over_15")):
        right_minus_left[lab] = stats([s["scan"][hi][1] - s["scan"][lo][1] for s in use
                                       if s["scan"][hi][1] is not None and s["scan"][lo][1] is not None])
    return {"bins_deg": list(SCAN_BINS_DEG), "labels": list(SCAN_LABELS), "bin_min_points": SCAN_MIN,
            "segments_with_scan": len(use), "points_by_bin": [sum(s["scan"][b][0] for s in use) for b in range(len(SCAN_LABELS))],
            "minus_nadir_m": minus_nadir, "right_minus_left_m": right_minus_left}


def tile_summary(tiles: Sequence[Mapping], c_tiles: Mapping[str, float]) -> dict:
    """Tile offsets, the agreement tests and the collection days, from the receipt's tile rows (``tile_row``)."""
    counted = [t for t in tiles if (t["kept_n"] or 0) >= TILE_MIN and t["kept_median_m"] is not None]
    tile_vals = [t["kept_median_m"] for t in counted]
    same = [t for t in tiles if (t["same_n"] or 0) >= TILE_MIN and t["point_minus_dem2016_m"] is not None]
    pm = [t["point_minus_dem2016_m"] for t in same]
    gap_dem = [round(t["kept_median_m"] - t["dem2016_minus_2018_m"], 3) for t in same
               if t["dem2016_minus_2018_m"] is not None and t["kept_median_m"] is not None]
    core_rows = []
    for t in tiles:
        tid = t["tile"]
        if tid in c_tiles and (t["core_n"] or 0) >= TILE_MIN:
            core_rows.append({"tile": tid, "site": t.get("core_site"), "point_cloud_in_core_median_m": t["core_median_m"],
                              "point_cloud_whole_sample_median_m": t["kept_median_m"], "points_in_core": t["core_n"],
                              "dem_median_m": c_tiles[tid], "gap_m": round(t["core_median_m"] - c_tiles[tid], 3)})
    core_gaps = [abs(r["gap_m"]) for r in core_rows]
    read = {t["tile"] for t in tiles}
    core_short = sorted(t for t in c_tiles if t in read and t not in {r["tile"] for r in core_rows})
    return {
        "tile_offsets": {"tiles": len(tile_vals), "median_m": _q(tile_vals, 50), "p10_m": _q(tile_vals, 10),
                         "p90_m": _q(tile_vals, 90), "std_m": round(float(np.std(tile_vals)), 3) if tile_vals else None,
                         "nmad_m": summarize(np.asarray(tile_vals)).get("nmad_m") if tile_vals else None},
        "offset_by_distance": offset_by_distance(tiles),
        "tile_offset_surfaces": tile_offset_surfaces(tiles),
        **collection_days(tiles),
        "agreement": {
            "point_cloud_vs_2016_dem_same_points": {
                "tiles": len(same), "point_minus_dem2016_tile_median_m": {"median": _q(pm, 50), "p10": _q(pm, 10), "p90": _q(pm, 90),
                                                                          "within": sum(abs(v) <= COPIES_M for v in pm),
                                                                          "within_m": COPIES_M},
                "tile_gap_point_vs_dem_offset_from_2018_m": {"median_abs": _q([abs(g) for g in gap_dem], 50),
                                                             "p90_abs": _q([abs(g) for g in gap_dem], 90),
                                                             "within": sum(abs(g) <= AGREE_M for g in gap_dem),
                                                             "of": len(gap_dem), "within_m": AGREE_M}},
            "core_tiles_vs_dem_comparison": {"dem_tiles_with_1ha": len(c_tiles), "tiles": len(core_rows),
                                             "read_but_under_min_points_in_core_box": core_short, "within_m": AGREE_M,
                                             "within": sum(g <= AGREE_M for g in core_gaps),
                                             "median_abs_gap_m": _q(core_gaps, 50), "rows": core_rows}},
    }


def _ranks(a: Sequence[float]) -> np.ndarray:
    """Ranks from 0, ties given their mean rank."""
    a = np.asarray(a, dtype="float64")
    r = np.empty(a.size)
    r[np.argsort(a, kind="mergesort")] = np.arange(a.size)
    _, inv, counts = np.unique(a, return_inverse=True, return_counts=True)
    return (np.bincount(inv, weights=r) / counts)[inv]


def spearman(a: Sequence[float], b: Sequence[float]) -> float | None:
    """Spearman rank correlation (ties at mean rank); None when either side is constant or under 3 values."""
    if len(a) < 3:
        return None
    ra, rb = _ranks(a), _ranks(b)
    if ra.std() == 0 or rb.std() == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def tile_offset_surfaces(tiles: Sequence[Mapping]) -> dict:
    """Three processing surfaces the place pattern could be, tested on the tile offsets.

    An island-wide tilt (a plane in x and y, least squares; how much of the variance it takes); the
    GEOID18 - GEOID12B change at each tile (rank correlation), which a heights conversion slip would
    follow; and distance from the 2016 GNSS base stations (``nearest_cors_test``).
    """
    use = [t for t in tiles if (t["kept_n"] or 0) >= TILE_MIN and t["kept_median_m"] is not None and t["x_m"] is not None]
    keep = robust_keep([t["kept_median_m"] for t in use])
    left_out = sorted(([t["tile"], t["kept_median_m"]] for t, k in zip(use, keep) if not k), key=lambda r: (-abs(r[1]), r[0]))
    use = [t for t, k in zip(use, keep) if k]
    out: dict = {"rule": f"tile offsets within {OUTLIER_NMAD:g} NMAD of their median", "tiles": len(use),
                 "left_out": left_out, "plane": None, "geoid18_minus_geoid12b": None}
    if len(use) >= 4:
        x = np.array([t["x_m"] for t in use], dtype="float64")
        y = np.array([t["y_m"] for t in use], dtype="float64")
        v = np.array([t["kept_median_m"] for t in use], dtype="float64")
        a = np.c_[np.ones_like(x), (x - x.mean()) / 1e5, (y - y.mean()) / 1e5]
        coef = np.linalg.lstsq(a, v, rcond=None)[0]
        resid = v - a @ coef
        out["plane"] = {"east_m_per_100km": round(float(coef[1]), 3), "north_m_per_100km": round(float(coef[2]), 3),
                        "std_m": round(float(v.std()), 3), "std_after_plane_m": round(float(resid.std()), 3),
                        "share_of_variance": round(1.0 - float(resid.var() / v.var()), 3) if v.var() > 0 else None}
    geo = [(t["geoid18_minus_geoid12b_m"], t["kept_median_m"]) for t in use if t.get("geoid18_minus_geoid12b_m") is not None]
    if len(geo) >= 3:
        g = [a for a, _ in geo]
        rho = spearman(g, [b for _, b in geo])
        out["geoid18_minus_geoid12b"] = {"tiles": len(geo), "range_m": [round(min(g), 3), round(max(g), 3)],
                                         "spearman": round(rho, 3) if rho is not None else None}
    out["nearest_cors"] = nearest_cors_test(use)
    return out


def nearest_cors_test(tiles: Sequence[Mapping]) -> dict | None:
    """Do tile offsets stray further from the island median with distance from the 2016 GNSS base stations?

    A kinematic GNSS height error grows with the baseline, so a place pattern that came from the base
    stations would grow with distance from them. Rank correlations of distance with the offset and with
    its absolute departure from the median, and both by distance band.
    """
    if len(tiles) < 3:
        return None
    xy = np.array([[t["x_m"], t["y_m"]] for t in tiles], dtype="float64")
    v = np.array([t["kept_median_m"] for t in tiles], dtype="float64")
    sta = np.array(list(CORS_2016.values()), dtype="float64")
    km = np.sqrt(((xy[:, None, :] - sta[None, :, :]) ** 2).sum(-1)).min(axis=1) / 1000.0
    dev = np.abs(v - np.median(v))
    rows = []
    for lo, hi in zip(CORS_BINS_KM[:-1], CORS_BINS_KM[1:]):
        sel = (km >= lo) & (km < hi)
        rows.append({"km": [lo, hi], "tiles": int(sel.sum()), "median_m": _q(v[sel], 50), "median_abs_departure_m": _q(dev[sel], 50)})
    rho_v, rho_d = spearman(km, v), spearman(km, dev)
    return {"stations": list(CORS_2016), "km_range": [round(float(km.min()), 1), round(float(km.max()), 1)],
            "spearman_offset": round(rho_v, 3) if rho_v is not None else None,
            "spearman_abs_departure": round(rho_d, 3) if rho_d is not None else None, "by_km": rows}


DISTANCE_BINS_KM = (0, 2, 4, 8, 16, 32, 64, 250)


def offset_by_distance(tiles: Sequence[Mapping], bins_km: Sequence[float] = DISTANCE_BINS_KM) -> list[dict]:
    """How far apart two tiles must be for their offsets to differ: |tile median a - b| by separation, every pair."""
    use = [t for t in tiles if (t["kept_n"] or 0) >= TILE_MIN and t["kept_median_m"] is not None and t["x_m"] is not None]
    if len(use) < 2:
        return []
    xy = np.array([[t["x_m"], t["y_m"]] for t in use], dtype="float64")
    v = np.array([t["kept_median_m"] for t in use], dtype="float64")
    i, j = np.triu_indices(len(use), k=1)
    dist = np.hypot(xy[i, 0] - xy[j, 0], xy[i, 1] - xy[j, 1]) / 1000.0
    gap = np.abs(v[i] - v[j])
    out = []
    for lo, hi in zip(bins_km[:-1], bins_km[1:]):
        sel = (dist >= lo) & (dist < hi)
        g = gap[sel]
        out.append({"km": [lo, hi], "pairs": int(sel.sum()), "median_abs_diff_m": _q(g, 50), "p90_abs_diff_m": _q(g, 90)})
    return out


def collection_days(tiles: Sequence[Mapping]) -> dict:
    """Every AST day in the points read, island-wide and per tile, and NOAA's file-name date against each tile's first day.

    Reads each tile row's ``point_days`` ({day: [points, ground points]}, over every point read) and ``file_day``.
    """
    per_day: dict[str, list[int]] = {}
    first_days = {}
    for t in tiles:
        days = t.get("point_days") or {}
        for d, (n_all, n_ground) in days.items():
            row = per_day.setdefault(d, [0, 0, 0])
            row[0], row[1], row[2] = row[0] + 1, row[1] + n_all, row[2] + n_ground
        if days:
            first_days[t["tile"]] = min(days)
    day_rows = [{"day": d, "campaign": campaign_of(date.fromisoformat(d)), "tiles": v[0], "points": v[1],
                 "ground_points": v[2]} for d, v in sorted(per_day.items())]
    dated = [t for t in tiles if t.get("file_day") and t["tile"] in first_days]
    before = sorted(t["tile"] for t in dated if first_days[t["tile"]] < t["file_day"])
    after = sorted(t["tile"] for t in dated if first_days[t["tile"]] > t["file_day"])
    window_start = CAMPAIGNS[1][0].isoformat()
    early = sorted(t for t, d in first_days.items() if d < window_start)
    by_file_day: dict[str, int] = {}
    for t in tiles:
        if t["tile"] in early:
            by_file_day[t.get("file_day") or "none"] = by_file_day.get(t.get("file_day") or "none", 0) + 1
    all_days = sorted(per_day)
    return {
        "point_days": {"first": all_days[0] if all_days else None, "last": all_days[-1] if all_days else None,
                       "days": len(all_days),
                       "outside_project_window": [d for d in all_days
                                                  if not (PROJECT_WINDOW[0].isoformat() <= d <= PROJECT_WINDOW[1].isoformat())],
                       "outside_campaigns": [d for d in all_days if campaign_of(date.fromisoformat(d)) is None]},
        "collection_days": day_rows,
        "before_report_window": {"report_first_day": window_start, "tiles": len(early),
                                 "points": sum(r["points"] for r in day_rows if r["day"] < window_start),
                                 "ground_points": sum(r["ground_points"] for r in day_rows if r["day"] < window_start),
                                 "tiles_by_file_day": dict(sorted(by_file_day.items())), "tile_ids": early},
        "file_day_check": {"tiles": len(dated), "first_point_day_equals_file_day": len(dated) - len(before) - len(after),
                           "first_point_day_before_file_day": before, "first_point_day_after_file_day": after},
    }


TILE_COLUMNS = ("tile", "core_site", "file_day", "horizontal_epsg", "x_m", "y_m", "points_read", "ground_read", "kept_n", "kept_median_m",
                "kept_nmad_m", "same_n", "dem2016_minus_2018_m", "point_minus_dem2016_m", "core_n", "core_median_m",
                "geoid18_minus_geoid12b_m", "gps_first", "gps_last", "point_days", "bytes_read", "requests", "seconds")
TILE_COMMON = ("crs", "las_version", "point_format", "gps_time_type", "levels_read")


def tile_row(t: Mapping) -> dict:
    """The receipt's record of one tile (``TILE_COLUMNS``): what was read, its pooled offsets, the days of its points."""
    segs = t.get("segments", [])
    same = t.get("same_points") or {}
    core = t.get("in_core_box") or {}
    return {"tile": t["tile"], "core_site": t.get("core_site"), "file_day": t.get("file_day"),
            "horizontal_epsg": t.get("horizontal_epsg"),
            "x_m": round(float(np.median([s["x_median"] for s in segs]))) if segs else None,     # EPSG:6566, from its segments
            "y_m": round(float(np.median([s["y_median"] for s in segs]))) if segs else None,
            "points_read": t.get("points_read"), "ground_read": t.get("ground_read"),
            "kept_n": t["kept"]["n"], "kept_median_m": t["kept"]["median_m"], "kept_nmad_m": t["kept"]["nmad_m"],
            "same_n": (same.get("point_minus_dem2016") or {}).get("n"),
            "dem2016_minus_2018_m": (same.get("dem2016_minus_2018") or {}).get("median_m"),
            "point_minus_dem2016_m": (same.get("point_minus_dem2016") or {}).get("median_m"),
            "core_n": core.get("n"), "core_median_m": core.get("median_m"),
            "geoid18_minus_geoid12b_m": (t.get("geoid18_minus_geoid12b_m") or {}).get("median"),
            "gps_first": min((s["gps_min"] for s in segs), default=None),
            "gps_last": max((s["gps_max"] for s in segs), default=None),
            "point_days": t.get("point_days"), "bytes_read": t.get("bytes_read"), "requests": t.get("requests"),
            "seconds": t.get("seconds")}


def copies_crosscheck(noaa: Mapping[str, Mapping], usgs_dir: Path = USGS_DIR) -> dict:
    """NOAA copy minus USGS copy of the same 2016 survey, per (tile, flight line, 100 m cell) median offset.

    Uses the tiles read earlier from USGS rockyweb (``fetch --source usgs``); both medians are of 2016 ground
    minus the same 2018 DEM, from different subsets of the same points (COPC levels against LAZ chunks).
    """
    tile_dir = usgs_dir / "tiles"
    paths = sorted(tile_dir.glob("*.json")) if tile_dir.is_dir() else []
    if not paths:
        shown = usgs_dir.relative_to(REPO_ROOT) if usgs_dir.is_relative_to(REPO_ROOT) else usgs_dir
        return {"run": False, "reason": f"no USGS tiles under {shown}/tiles"}

    def pm(r: Mapping):
        return ((r.get("same_points") or {}).get("point_minus_dem2016") or {}).get("median_m")

    rows, alld = [], []
    for path in paths:
        u = json.loads(path.read_text())
        n = noaa.get(u["tile"])
        if n is None:
            continue
        ncell = {(sg["source_id"], c): v[1] for sg in n.get("segments", []) for c, v in (sg.get("cells") or {}).items()}
        d = [ncell[(sg["source_id"], c)] - v[1] for sg in u.get("segments", []) for c, v in (sg.get("cells") or {}).items()
             if (sg["source_id"], c) in ncell]
        alld += d
        rows.append({"tile": u["tile"], "usgs_url": u["url"], "usgs_etag": (u.get("head") or {}).get("etag"),
                     "usgs_last_modified": (u.get("head") or {}).get("last_modified"),
                     "noaa_key": n.get("key"), "noaa_etag": (n.get("head") or {}).get("etag"),
                     "cells": len(d), "signed_median_m": _q(d, 50), "median_abs_m": _q([abs(v) for v in d], 50),
                     "point_minus_dem2016_median_m": {"noaa": pm(n), "usgs": pm(u)}})
    signed = bootstrap_median(alld)
    return {"run": True, "usgs_tiles": len(paths), "tiles_in_both": len(rows),
            "tiles_with_shared_cells": sum(r["cells"] > 0 for r in rows), "cells": len(alld),
            "signed_noaa_minus_usgs_m": signed, "median_abs_m": _q([abs(v) for v in alld], 50),
            "p90_abs_m": _q([abs(v) for v in alld], 90), "within_m": COPIES_M,
            "agree": bool(signed and abs(signed["median_m"]) <= COPIES_M), "rows": rows}


def c_tile_medians(path: Path = COMPARISON_C) -> dict[str, float]:
    out = {}
    for site in json.loads(path.read_text()).get("sites", []):
        for t in (site.get("by_2016_tile") or {}).get("tiles", []):
            tid = tile_id(t["tile"])
            if tid and t.get("dem_2016_minus_2018_median_m") is not None and t.get("pixels", 0) >= 10_000:
                out[tid] = t["dem_2016_minus_2018_median_m"]
    return out


def _dump(obj: Mapping, compact: Sequence[str]) -> str:
    """JSON with one space of indent, except the lists named in ``compact``, which get one item per line."""
    marks = {k: f"@@{k}@@" for k in compact if k in obj}
    text = json.dumps({k: (marks[k] if k in marks else v) for k, v in obj.items()}, indent=1)
    for k, m in marks.items():
        items = ",\n  ".join(json.dumps(v, separators=(",", ":")) for v in obj[k])
        text = text.replace(json.dumps(m), "[\n  " + items + "\n ]" if obj[k] else "[]")
    return text + "\n"


def analyze(args) -> int:
    cat = json.loads((WORK_DIR / "catalogue.json").read_text())
    tiles = []
    for t in cat["chosen"]:
        p = WORK_DIR / "tiles" / f"{t}.json"
        if p.exists():
            tiles.append(json.loads(p.read_text()))
    failed = sorted(p.stem for p in (WORK_DIR / "tiles").glob("*.error") if not p.with_suffix(".json").exists())
    segs = flatten_segments(tiles)
    pairs, cell_split = cell_pairs(segs)
    rows = [tile_row(t) for t in tiles]
    result = {**segment_summary(segs, pairs), "same_place_cells": cell_split, **tile_summary(rows, c_tile_medians())}
    copies = copies_crosscheck({t["tile"]: t for t in tiles})
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = Path(args.out) if args.out else REPO_ROOT / "evidence" / "dem_sources" / f"lidar_2016_flight_lines_{day}"
    out.mkdir(parents=True, exist_ok=True)
    crs_read = sorted({t["crs"] for t in tiles if t.get("crs")})
    receipt = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "question": "Do the 2016 lidar's offsets from the 2018 lidar on flat open and built-up ground follow its campaigns, collection days or flight lines?",
        "surveys": {"2016": {"point_cloud": "NOAA Digital Coast dataset 8630 (COPC on public S3), the same survey and points as USGS_LPC_PR_PuertoRico_2015_LAS_2018",
                             "noaa_inport": NOAA_INPORT, "dem": "USGS_OPR_PR_PuertoRico_2015_<tile>.tif",
                             "crs_read": crs_read, "geoid_grids": GEOID_GRIDS,
                             "crs_used": "EPSG:6566 + PRVD02 height (GEOID12B): z12b = z18 + N(GEOID18) - N(GEOID12B)",
                             "work_unit": "PR_PuertoRico_2015 (WESM and the project report: collected 2016-01-26..2017-03-16; "
                                          "the points' own GPS times start 2015-09-19, see summary.point_days)"},
                    "2018": {"product": "usgs_3dep_1m_pr_prvi_2018", "heights": "PRVD02 (GEOID12B)"}},
        "context_t2": {
            "report": REPORT_2016, "report_etag": REPORT_2016_ETAG, "statements": [
                "The initial lidar aerial acquisition was conducted from January 26, 2016 through May 15, 2016.",
                "only eighty percent (80%) of the project areas was surveyed during this acquisition period due to persistent, low lying cloud cover in the southeast region",
                "The subsequent lidar survey commenced on December 8, 2016 and was completed on March 16, 2017.",
                "Leading Edge Geomatics operated two Cessna 172 (C-FMNB, C-FCAU) and a Piper Navajo (C-GKCN). Each of the Cessna's carried a Riegl 680i scanner and the Navajo carried a Riegl 780.",
                "the project area was broken down into three areas based on height above sea level",
                "Swath Overlap (%): 50 (Riegl 680i and Riegl 780); Total Sensor Scan Angle (degree): 60",
                "Ten CORS base stations listed in Table 2 were employed by Leading Edge Geomatics for the collection. [...] Distances from base station to aircraft were kept to a maximum of 40 km.",
                "Roll, pitch and scanner scale are optimized during the calibration process until the relative accuracy is met.",
                "Relative Swath Accuracy <= 6 cm and <= 8 cm RMSDz within swath overlap.",
                "Actual NVA accuracy was found to be RMSEz = 9.7 cm, equating to +/- 19.0 cm at 95% confidence level. "
                + "[Table 3, raw swaths at 125 non-vegetated checkpoints: mean -0.011, median -0.023, std dev 0.097, min -0.254, max 0.467 m]"],
            "noaa_metadata": NOAA_METADATA, "noaa_metadata_etag": cat.get("noaa_metadata_etag"),
            "noaa_metadata_statements": [
                "gml:TimePeriod (description '| Currentness: Ground Condition'): beginPosition 2015-09-19, endPosition 2017-03-16",
                "The lidar data were acquired over two different acquisition campaigns. The first campaign occurred from January 26, 2016 through May 15, 2016 [...]. The second campaign occurred from December 8, 2016 through March 16, 2017 [...]"]},
        "method": {
            "tiles": (f"every tile of NOAA 8630 ({len(cat['chosen'])}), read in a fixed order: the comparison's core tiles, then the nine "
                      f"interleaved every-{EVERY}rd-tile lattices (tile-name easting and northing // {TILE_STEP} mod {EVERY}) in the order "
                      f"{[list(c) for c in LATTICE_ORDER]}, each by name"),
            "reads": f"HTTP byte ranges of each COPC file: header, hierarchy pages and the octree nodes of levels 0..{COPC_LEVELS}",
            "points": "class 2 (ground), not withheld, not flagged overlap",
            "horizontal": "header CRS (NAD83(2011) UTM) -> EPSG:6566, a change of projection only",
            "heights": ("z12b = z18 + N(GEOID18) - N(GEOID12B), the two PROJ grids sampled bilinearly at each point's NAD83(2011) "
                        "longitude (mod 360) and latitude"),
            "reference": "2018 1 m DEM sampled bilinearly at each point after EPSG:6566 -> NAD83(2011) UTM (projection only); both PRVD02 via GEOID12B",
            "mask": f"2018 Horn slope < {MAX_SLOPE_DEG} deg and ESA WorldCover 2021 class in {list(KEEP_CLASSES)} eroded by {WC_ERODE_CELLS} cell (10 m)",
            "segment": f"one PointSourceId (flight line) inside one tile, over the levels read, with >= {SEGMENT_MIN} kept points; its offset is the median of 2016 ground minus 2018 DEM",
            "time": "adjusted standard GPS time (LAS global encoding bit 0); UTC = GPS - 17 s before 2017-01-01, - 18 s after; days are AST (UTC-4)",
            "collection_periods": ("campaigns 1 and 2 as the project report gives them; campaign 0 = "
                                   f"{CAMPAIGNS[0][0]}..{CAMPAIGNS[0][1]}, points before the report's first day, from the NOAA metadata's begin date"),
            "lift": f"sampled GPS times split where more than {LIFT_GAP_H} h pass without a sample (aircraft flying at the same time share a lift)",
            "same_place": (f"segments compared on shared {PAIR_CELL_M:.0f} m cells (EPSG:6566) with >= {PAIR_CELL_MIN} kept points each; "
                           "a pair's gap is the median of its cell differences; pairs from two campaigns give a signed gap, later minus earlier"),
            "within_10km_cell": f"segment offsets minus their {CELL_M / 1000:.0f} km cell mean, over cells holding two or more days (or campaigns)",
            "tile_median": f"median over all kept points of a tile, counted with >= {TILE_MIN} points",
            "agreement": (f"(a) the same kept points against the 2016 OPR DEM tile of the same name, sampled bilinearly (tile medians within {COPIES_M} m); "
                          f"(b) core-tile points inside the comparison's 3 km core box against the DEM-based per-tile medians "
                          f"of {COMPARISON_C.parent.name} (tiles with >= 1 ha), within {AGREE_M} m; "
                          f"(c) NOAA copy minus USGS copy per (tile, flight line, 100 m cell), signed median within {COPIES_M} m; "
                          "(d) NOAA's file-name date against the tile's first point day"),
            "bootstrap": f"{BOOT} resamples, seed {SEED}, percentile 95% interval",
        },
        "tiles_listed": len(cat["chosen"]), "tiles_read": len(tiles), "tiles_failed": failed,
        "bytes_read": int(sum(t.get("bytes_read", 0) for t in tiles)),
        "tiles_common": {k: sorted({t.get(k) for t in tiles}, key=str) for k in TILE_COMMON},
        "summary": result,
        "copies": copies,
        "file_day_depth": file_day_depth_summary(result["file_day_check"]["first_point_day_after_file_day"],
                                                 WORK_DIR / "file_day_depth.json"),
        "files": {"segments.json": f"the {len(segs)} segments, columns {list(SEGMENT_COLUMNS)} (day, campaign, lift and cell are recomputed with annotate)",
                  "pairs.json": "same-place pairs [a, b, shared cells, gap_m]: a and b index segments.json, gap = median(cell median a - b)",
                  "scan.json": f"per segment with scan-angle bins: [segment index, then [points, median_m] per bin {list(SCAN_LABELS)}]",
                  "tiles.json": f"one row per tile read, columns {list(TILE_COLUMNS)}",
                  "tiles_provenance.json": "the NOAA key, ETag, Last-Modified and size of every tile read; USGS tiles of the copies check; rasters read"},
        "recomputable": "summary minus same_place_cells, from segments.json (with scan.json), pairs.json and tiles.json (segment_summary, tile_summary)",
    }
    (out / "segments.json").write_text(_dump({"columns": list(SEGMENT_COLUMNS),
                                              "segments": [[s.get(k) for k in SEGMENT_COLUMNS] for s in segs]}, ["segments"]))
    (out / "pairs.json").write_text(_dump({"columns": ["a", "b", "cells", "gap_m"], "pairs": pairs}, ["pairs"]))
    (out / "scan.json").write_text(_dump({"bins_deg": list(SCAN_BINS_DEG), "labels": list(SCAN_LABELS),
                                          "scan": [[i, *s["scan"]] for i, s in enumerate(segs) if s.get("scan")]}, ["scan"]))
    (out / "tiles.json").write_text(_dump({"columns": list(TILE_COLUMNS),
                                           "tiles": [[r[k] for k in TILE_COLUMNS] for r in rows]}, ["tiles"]))
    (out / "attribution.json").write_text(_dump(receipt, []))
    raster_urls = sorted({u for t in tiles for u in t.get("rasters", [])})
    prov = {"generated": receipt["generated"], "noaa_query": cat.get("noaa_query"), "noaa_metadata": NOAA_METADATA,
            "noaa_metadata_etag": cat.get("noaa_metadata_etag"), "dem_2018_query": cat["dem_2018_query"],
            "noaa_url": f"{NOAA_BUCKET}/<key>",
            "noaa_tile_columns": ["tile", "key", "etag", "last_modified", "content_length"],
            "noaa_tiles": [[t["tile"], t.get("key"), t["head"]["etag"], t["head"]["last_modified"], t["head"]["content_length"]]
                           for t in tiles],
            "usgs_tiles_for_copies_check": [{"tile": r["tile"], "url": r["usgs_url"], "etag": r["usgs_etag"],
                                             "last_modified": r["usgs_last_modified"]} for r in copies.get("rows", [])],
            "rasters_read": raster_urls}
    (out / "tiles_provenance.json").write_text(_dump(prov, ["noaa_tiles", "usgs_tiles_for_copies_check", "rasters_read"]))
    brief = {k: v for k, v in result.items() if k not in ("days", "agreement", "collection_days", "before_report_window")}
    brief["before_report_window"] = {k: v for k, v in result["before_report_window"].items() if k != "tile_ids"}
    print(json.dumps(brief, indent=1)[:8000])
    print(json.dumps({k: v for k, v in copies.items() if k != "rows"}))
    print(json.dumps({k: v for k, v in result["agreement"]["core_tiles_vs_dem_comparison"].items() if k != "rows"}))
    print("receipt:", out)
    return 0


# -- lists: the tile lists D used, against independent listings --------------------

def url_digest(urls: Iterable[str]) -> str:
    """sha256 of the sorted, unique URLs (or tile ids), one per line: a list's fingerprint."""
    return hashlib.sha256("\n".join(sorted(set(urls))).encode()).hexdigest()


def compare_sets(a: Iterable[str], b: Iterable[str]) -> dict:
    """Two lists as sets: sizes, how many both hold, what only one holds, and whether they are equal."""
    sa, sb = set(a), set(b)
    return {"a": len(sa), "b": len(sb), "both": len(sa & sb), "only_a": sorted(sa - sb), "only_b": sorted(sb - sa),
            "equal": sa == sb}


def staged_dem_tiles(keys: Iterable[str]) -> dict[str, list[str]]:
    """2018 1 m DEM GeoTIFFs of an S3 listing of the PR_PRVI projects, by project: {project: [url]}."""
    out: dict[str, list[str]] = {}
    for k in keys:
        m = _STAGED_DEM.search(k)
        if m and m.group(2).endswith(f"_{m.group(1)}.tif"):
            out.setdefault(m.group(1), []).append(f"{BUCKET}/{k}")
    return {p: sorted(v) for p, v in sorted(out.items())}


def lpc_names(text: str) -> set[str]:
    """Tile ids of the 2016 LPC files named in a listing (an index page or S3 keys)."""
    return set(_LPC_NAME.findall(text))


def boxes_overlap(a: Mapping | None, b: Mapping | None) -> bool:
    """Whether two lon/lat boxes ({minX, maxX, minY, maxY}) overlap, edges included: ``dem_tiles_over``'s test."""
    if not a or not b:
        return False
    return a["minX"] <= b["maxX"] and b["minX"] <= a["maxX"] and a["minY"] <= b["maxY"] and b["minY"] <= a["maxY"]


def unread_tile_rows(unread: Sequence[Mapping], d_tiles: Sequence[str], lpc_box: Mapping[str, Mapping],
                     rasters: Mapping[str, Sequence[str]] | None, ground: Mapping[str, int] | None = None) -> list[dict]:
    """For each listed 2018 DEM tile D never read: the D tiles whose footprint overlaps it, and why it went unread.

    ``unread`` is [{url, bbox}], ``lpc_box`` the TNM lon/lat box of each 2016 tile and ``rasters`` the DEM tiles
    each D tile read (the per-tile cache), or None without the cache. A tile no 2016 footprint overlaps could not
    give a reference ("no_overlap"). ``_reference`` reads a tile's DEM tiles in URL order and stops once every point
    has a height, so an overlapping tile is "earlier_tile_filled" when every overlapping D tile read a DEM tile that
    sorts before it; otherwise it is "not_explained" (or "no_cache") and is reported as such.

    ``ground`` (D's ground points read per tile, from its receipt) is a second look, outside the rule: each examined
    tile carries it, and a "not_explained" row lists it for the tiles that read no earlier DEM tile. A tile with no
    ground point read never asked the 2018 DEM for a height.
    """
    rows = []
    for d in unread:
        hits = sorted(t for t in d_tiles if boxes_overlap(d.get("bbox"), lpc_box.get(t)))
        examined = []
        for t in hits:
            read = None if rasters is None or t not in rasters else sorted(u for u in rasters[t] if "_PR_PRVI_" in u)
            examined.append({"tile": t, "dem_read": read, "ground_read": (ground or {}).get(t),
                             "earlier_read": None if read is None else any(u < d["url"] for u in read)})
        if not hits:
            why = "no_overlap"
        elif rasters is None:
            why = "no_cache"
        elif all(e["earlier_read"] for e in examined):
            why = "earlier_tile_filled"
        else:
            why = "not_explained"
        row = {"url": d["url"], "bbox": d.get("bbox"), "overlapping_2016_tiles": len(hits), "why_unread": why,
               "examined": examined}
        if why == "not_explained":
            row["second_look_ground_read"] = {e["tile"]: e["ground_read"] for e in examined if not e["earlier_read"]}
        rows.append(row)
    return rows


def tiles_around(tile: str, boxes: Mapping[str, Mapping | None]) -> list[str]:
    """The tiles whose lon/lat box touches or overlaps ``tile``'s, by geometry: tile names cannot be used, because
    the 100 km square letter of the 2016 tiles changes along a row (19QGA58002700 has 19QGV56502700 to its west)."""
    box = boxes.get(tile)
    return sorted(t for t, b in boxes.items() if t != tile and boxes_overlap(box, b))


def _raster_lonlat_box(url: str) -> dict:
    """A GeoTIFF's bounds as a lon/lat box, from its header only."""
    import rasterio
    from pyproj import Transformer

    with rasterio.open("/vsicurl/" + url) as src:
        b = src.bounds
        xs, ys = Transformer.from_crs(src.crs, "EPSG:4326", always_xy=True).transform(
            [b.left, b.left, b.right, b.right], [b.bottom, b.top, b.bottom, b.top])
    return {"minX": round(min(xs), 6), "maxX": round(max(xs), 6), "minY": round(min(ys), 6), "maxY": round(max(ys), 6)}


def _worldcover_share(box: Mapping) -> dict:
    """ESA WorldCover 2021 classes inside a lon/lat box: cells and share per class (80 = permanent water)."""
    import rasterio
    from rasterio.windows import Window

    url = WORLDCOVER.format(tile=worldcover_tile((box["minX"] + box["maxX"]) / 2, (box["minY"] + box["maxY"]) / 2))
    with rasterio.open("/vsicurl/" + url) as src:
        r0, c0 = src.index(box["minX"], box["maxY"])
        r1, c1 = src.index(box["maxX"], box["minY"])
        a = src.read(1, window=Window(c0, r0, c1 - c0 + 1, r1 - r0 + 1), boundless=True, fill_value=0)
    vals, counts = np.unique(a, return_counts=True)
    return {"worldcover_tile": url, "cells": int(a.size),
            "share": {str(int(v)): round(float(c) / a.size, 4) for v, c in zip(vals, counts)}}


def usgs_only_tile(tile: str, lpc: Mapping[str, Mapping], noaa: set[str]) -> dict:
    """What the USGS copy holds where NOAA's has no tile: LAZ header (ranges only), tile metadata, neighbours, cover."""
    import laspy

    lpc_entry = lpc.get(tile)
    f = RangeFile(LPC_LAZ.format(tile=tile))
    with laspy.open(io.BufferedReader(f, buffer_size=1 << 16)) as r:
        h = r.header
        crs = h.parse_crs()
        header = {"las_version": str(h.version), "point_format": h.point_format.id, "point_count": int(h.point_count),
                  "points_by_return": [int(v) for v in h.number_of_points_by_return if int(v)],
                  "mins": [round(float(v), 3) for v in h.mins], "maxs": [round(float(v), 3) for v in h.maxs],
                  "crs": crs.name if crs is not None else None,
                  "creation_date": h.creation_date.isoformat() if h.creation_date else None,
                  "generating_software": str(h.generating_software).strip("\x00 ") or None}
    meta_url = LPC_TILE_META.format(tile=tile)
    meta = get(meta_url).decode("utf-8", "replace")
    bc = {k: float(v) for k, v in re.findall(r"<(westbc|eastbc|northbc|southbc)>\s*([-0-9.]+)\s*<", meta)}
    around = tiles_around(tile, {t: e.get("bbox") for t, e in lpc.items()})
    box = (lpc_entry or {}).get("bbox")
    return {"tile": tile, "url": LPC_LAZ.format(tile=tile), "head": f.head, "bytes_read": f.bytes_read,
            "requests": f.requests, "header": header, "tnm_bbox": box,
            "tnm_size_bytes": (lpc_entry or {}).get("size_bytes"),
            "tile_metadata": {"url": meta_url, "etag": etag(meta_url), "bounding": bc},
            "tiles_around_in_noaa": {t: t in noaa for t in around},
            "cover": _worldcover_share(box) if box else None}


def _local_catalogue(path: Path, tnm_now: set[str], staged: set[str]) -> dict | None:
    """Counts and fingerprint of a fetch catalogue's 2018 DEM list (a git-ignored local cache), or None."""
    if not path.exists():
        return None
    cat = json.loads(path.read_text())
    urls = [d["url"] for d in cat.get("dem_2018_tiles", [])]
    return {"path": str(path.relative_to(REPO_ROOT)), "fetched": cat.get("fetched"), "source": cat.get("source"),
            "dem_2018_rows": len(urls), "dem_2018_unique": len(set(urls)),
            "repeated": sorted(u for u in set(urls) if urls.count(u) > 1),
            "sha256_unique": url_digest(urls), "equals_tnm_now": set(urls) == tnm_now, "equals_staged": set(urls) == staged,
            "lpc_tiles": cat.get("lpc_tiles"), "noaa_tiles": cat.get("noaa_tiles")}


def tile_list_verdict(comparisons: Mapping[str, Mapping], excluded: Mapping[str, Mapping], local: Mapping,
                      rows: Sequence[Mapping], second: Mapping[str, int], only_usgs: Sequence[str]) -> dict:
    """The receipt's verdict. A staged project the TNM answers lack entirely is left out of the staged set the
    lists are compared with, so the DEM list is complete only if no such project overlaps the query box; no
    reference can be called safe unless the list is complete in that full sense."""
    dem_complete = comparisons["dem_tnm_vs_staged"]["equal"] and not any(e["overlaps_bbox"] for e in excluded.values())
    return {
        "dem_list_complete": dem_complete,
        "excluded_projects_off_box": sorted(p for p, e in excluded.items() if not e["overlaps_bbox"]),
        "lpc_list_complete": comparisons["lpc_tnm_vs_rockyweb"]["equal"],
        "d_read_only_listed_tiles": not comparisons["d_dem_read_vs_staged"]["only_a"],
        "local_catalogues_match_staged": [c["equals_staged"] for c in (local["usgs"], local["noaa"]) if c],
        "unread_tiles": len(rows), "unread_why": dict(sorted(Counter(r["why_unread"] for r in rows).items())),
        "unread_all_explained": all(r["why_unread"] in ("no_overlap", "earlier_tile_filled") for r in rows),
        "second_look": {"2016_tiles_reading_no_earlier_dem_tile": len(second),
                        "of_which_without_ground_points": sum(1 for g in second.values() if g == 0)},
        "no_reference_lost": (dem_complete
                              and all(r["why_unread"] != "no_cache" for r in rows)
                              and all(g == 0 for g in second.values())),
        "usgs_only_tiles": list(only_usgs), "noaa_only_tiles": comparisons["lpc_usgs_vs_noaa"]["only_b"],
    }


def lists(args) -> int:
    """Check the tile lists D used against listings that do not come from the TNM API; write tile_lists.json."""
    _gdal_env()
    now = datetime.now(timezone.utc)
    dem, dem_lookup = dem_2018_tiles()
    lpc, lpc_lookup = lpc_tiles()
    dem_urls, lpc_ids = {d["url"] for d in dem}, set(lpc)

    staged_by = staged_dem_tiles(list_keys(DEM_STAGED_PREFIX))
    excluded = {}
    for p in [p for p in staged_by if not dem_urls & set(staged_by[p])]:
        boxes = [_raster_lonlat_box(u) for u in staged_by[p]]
        box = {"minX": min(b["minX"] for b in boxes), "maxX": max(b["maxX"] for b in boxes),
               "minY": min(b["minY"] for b in boxes), "maxY": max(b["maxY"] for b in boxes)}
        bbox = dict(zip(("minX", "minY", "maxX", "maxY"), PR_BBOX))
        excluded[p] = {"tiles": len(staged_by[p]), "lonlat_box_from_headers": box, "overlaps_bbox": boxes_overlap(box, bbox)}
    staged = {u for p, v in staged_by.items() if p not in excluded for u in v}

    rocky = lpc_names(get(LPC_ROCKYWEB).decode("utf-8", "replace"))
    lpc_keys = list_keys(LPC_STAGED_PREFIX)
    by_folder: dict[str, set[str]] = {}
    for k in lpc_keys:
        by_folder.setdefault(k[len(LPC_STAGED_PREFIX):].split("/")[0], set()).update(lpc_names(k))
    prov = json.loads((D_RECEIPT / "tiles_provenance.json").read_text())
    noaa = {row[0] for row in prov["noaa_tiles"]}
    read_dem = sorted(u for u in prov["rasters_read"] if "_PR_PRVI_" in u)
    d_table = json.loads((D_RECEIPT / "tiles.json").read_text())
    d_tiles = [row[0] for row in d_table["tiles"]]
    ground = {row[0]: row[d_table["columns"].index("ground_read")] for row in d_table["tiles"]}

    cache = WORK_DIR / "tiles"
    rasters = None
    if cache.is_dir():
        rasters = {}
        for t in d_tiles:
            p = cache / f"{t}.json"
            if p.exists():
                rasters[t] = json.loads(p.read_text()).get("rasters", [])
    read_set = set(read_dem)
    unread = [d for d in dem if d["url"] not in read_set]
    rows = unread_tile_rows(unread, d_tiles, {t: e.get("bbox") for t, e in lpc.items()}, rasters, ground)
    second = {t: g for r in rows for t, g in r.get("second_look_ground_read", {}).items()}

    only_usgs = sorted(lpc_ids - noaa)
    extra = {t: usgs_only_tile(t, lpc, noaa) for t in only_usgs}
    local = {"note": "D's fetch catalogues are git-ignored local caches; null where this checkout has none",
             "usgs": _local_catalogue(USGS_DIR / "catalogue.json", dem_urls, staged),
             "noaa": _local_catalogue(WORK_DIR / "catalogue.json", dem_urls, staged)}
    comparisons = {
        "dem_tnm_vs_staged": compare_sets(dem_urls, staged),
        "lpc_tnm_vs_rockyweb": compare_sets(lpc_ids, rocky),
        **{f"lpc_rockyweb_vs_s3_{k}": compare_sets(rocky, v) for k, v in sorted(by_folder.items())},
        "lpc_usgs_vs_noaa": compare_sets(lpc_ids, noaa),
        "d_dem_read_vs_staged": compare_sets(read_dem, staged),
    }
    verdict = tile_list_verdict(comparisons, excluded, local, rows, second, only_usgs)
    receipt = {
        "generated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "question": ("Did the TNM API lookups give vector D every 2018 1 m DEM tile and every 2016 point-cloud tile over "
                     "its box, and could its earlier pager (which stopped at the first empty page and kept repeats) "
                     "have cost D a reference?"),
        "receipt_checked": str(D_RECEIPT.relative_to(REPO_ROOT)),
        "method": {
            "tnm": (f"{TNM_API}?datasets=<dataset>&bbox={','.join(map(str, PR_BBOX))}, paged strictly by tnm_listing: "
                    f"an error, malformed or empty page before total is asked again (6 tries); {TNM_ANSWERS} answers, "
                    "union by downloadURL, a URL repeated inside one answer counted once"),
            "dem_filter": "downloadURL contains _PR_PRVI_ and ends _2018.tif",
            "lpc_filter": f"title starts {LPC_TITLE!r}, LAZ URL, keyed by tile id",
            "staged_dem": f"anonymous S3 listing of {BUCKET}/{DEM_STAGED_PREFIX}*: <project>/TIFF/USGS_1m_*_<project>.tif; "
                          "a project none of whose tiles the TNM answer lists is excluded, and its box is read from "
                          "the GeoTIFF headers to show whether it lies off the query box",
            "lpc_rockyweb": f"tile ids named in the index page {LPC_ROCKYWEB}",
            "lpc_s3": f"tile ids named in the S3 listing of {BUCKET}/{LPC_STAGED_PREFIX} (per folder; S3 holds no LAZ)",
            "noaa": f"NOAA 8630 tiles of {D_RECEIPT.name}/tiles_provenance.json (not fetched again)",
            "unread_rule": ("fixed before the run: a listed 2018 tile D never read is 'no_overlap' when no 2016 tile's TNM "
                            "lon/lat box overlaps its own (edges included, as dem_tiles_over tests); otherwise each "
                            "overlapping tile's cached DEM reads are examined and it is 'earlier_tile_filled' when every "
                            "one read a DEM tile sorting before it (_reference stops once each point has a height), "
                            "else 'not_explained'"),
            "second_look": ("added after a first run gave 'not_explained' rows, and kept apart from the rule: the ground "
                            "points D read in each 2016 tile that read no earlier DEM tile (tiles.json ground_read). "
                            "A tile with none never asked the 2018 DEM for a height"),
            "usgs_only": "LAZ header by HTTP range reads, the tile's S3 metadata record, whether NOAA 8630 holds each 2016 "
                         "tile whose TNM box touches its own, and ESA WorldCover 2021 classes inside its TNM box",
        },
        "tnm": {
            "dem_2018": {**dem_lookup, "sha256_kept": url_digest(dem_urls)},
            "lpc": {**{k: v for k, v in lpc_lookup.items() if k != "duplicates"},
                    "duplicates": len(lpc_lookup["duplicates"]), "sha256_kept": url_digest(lpc_ids)},
        },
        "independent": {
            "dem_2018_staged": {"prefix": f"{BUCKET}/{DEM_STAGED_PREFIX}",
                                "projects": {p: len(v) for p, v in staged_by.items() if p not in excluded},
                                "excluded": excluded, "tiles": len(staged), "sha256": url_digest(staged)},
            "lpc_rockyweb": {"url": LPC_ROCKYWEB, "tiles": len(rocky), "sha256": url_digest(rocky)},
            "lpc_s3": {"prefix": f"{BUCKET}/{LPC_STAGED_PREFIX}", "keys": len(lpc_keys),
                       "laz_keys": sum(k.endswith(".laz") for k in lpc_keys),
                       "tiles_by_folder": {k: len(v) for k, v in sorted(by_folder.items())}},
            "noaa_8630": {"source": f"{D_RECEIPT.name}/tiles_provenance.json", "tiles": len(noaa),
                          "sha256": url_digest(noaa)},
            "d_dem_read": {"source": f"{D_RECEIPT.name}/tiles_provenance.json rasters_read", "tiles": len(read_dem)},
        },
        "comparisons": comparisons,
        "local_catalogues": local,
        "unread_tiles": {"rows": rows, "cache": "outputs/lidar_2016_flight_lines_noaa/tiles (git-ignored)"
                         if rasters is not None else None},
        "usgs_only": extra,
        "verdict": verdict,
    }
    day = now.strftime("%Y-%m-%d")
    out = Path(args.out) if args.out else REPO_ROOT / "evidence" / "dem_sources" / f"lidar_2016_tile_lists_{day}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "tile_lists.json").write_text(_dump(receipt, []))
    print(json.dumps(verdict, indent=1))
    print("receipt:", out)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="read the sampled points of each 2016 tile (resumable)")
    f.add_argument("--source", choices=("noaa", "usgs"), default="noaa",
                   help="noaa: COPC levels from NOAA S3 (the analysis); usgs: LAZ chunks from rockyweb (copies check)")
    f.add_argument("--workers", type=int, default=0, help="threads (default 6 for noaa, 3 for usgs)")
    f.add_argument("--limit", type=int, default=0)
    f.add_argument("--only", default="", help="comma-separated tile ids to fetch (of the chosen ones)")
    d = sub.add_parser("depth", help="read deeper COPC levels of tiles whose sampled points start after their file-name day")
    d.add_argument("--only", default="", help="comma-separated tile ids (default: every such tile in the cache)")
    a = sub.add_parser("analyze", help="write the receipt from the cached tiles")
    a.add_argument("--out", default="")
    s = sub.add_parser("lists", help="check D's tile lists against listings that do not come from the TNM API")
    s.add_argument("--out", default="")
    args = ap.parse_args(argv)
    return {"fetch": fetch, "depth": depth, "analyze": analyze, "lists": lists}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
