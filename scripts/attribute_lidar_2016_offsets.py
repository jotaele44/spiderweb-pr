#!/usr/bin/env python3
"""Do the 2016 lidar's offsets from 2018 follow how 2016 was collected?

The 2016 Commonwealth lidar (PR_PuertoRico_2015) sits from +0.06 to -0.40 m off the 2018
3DEP lidar on flat open ground, and the offset changes between 1.5 km tiles of one site
(``evidence/dem_sources/lidar_2016_vs_2018_2026-12-03``). The project report names two
campaigns (2016-01-26..05-15 and 2016-12-08..2017-03-16), three aircraft and three
height-based areas, but no tile carries a date. Only the point cloud does: every point has
its GPS time and the number of its flight line (PointSourceId).

Method
  Tiles: the 2016 point-cloud tiles (LPC ``USGS_LPC_PR_PuertoRico_2015_LAS_2018``) under the
  72 core tiles of the 2016-vs-2018 comparison, plus every third 1.5 km tile in each
  direction island-wide (by the tile name's easting and northing).
  Per tile, four LAZ chunks (the first, at one third, at two thirds and the last) are read
  over HTTP byte ranges; nothing else of the tile is downloaded. Ground points (class 2),
  not withheld and not flagged overlap, are kept.
  Each point is put on the 2018 1 m DEM's grid (EPSG:6566 to NAD83(2011) UTM, a change of
  projection only) and the 2018 DEM is sampled bilinearly. Both surveys are PRVD02 heights
  through GEOID12B, so no geoid shift applies. Points count where the 2018 Horn slope is
  under 2 degrees and ESA WorldCover 2021 is open (30, 40, 60) or built-up (50), eroded by
  one 10 m cell -- the open + built-up mask of the 2016-vs-2018 per-tile breakdown.
  The same points are also compared with the 2016 DEM itself (OPR tile of the same name), and, on
  the comparison's core tiles, the points inside its 3 km core box with its per-tile medians.

  A segment is one flight line (PointSourceId) inside one chunk of one tile; its offset is the
  median of 2016 ground minus 2018 DEM over its kept points, and it also keeps the median of
  each 100 m cell it covers. Days are local (AST, UTC-4). A lift is a run of sampled GPS
  times with no gap over LIFT_GAP_H hours (simultaneous aircraft fall in one lift).

  Tests (reported whatever they show):
    campaign   -- segment offsets in campaign 1 against campaign 2, with a bootstrap CI;
    eta2       -- the share of segment-offset variance between days, lifts, flight lines,
                  campaigns, 10 km cells and tiles; and between days and campaigns inside
                  10 km cells (place removed at 10 km);
    same place -- two segments compared only on the 100 m cells they share, by whether they
                  are the same line, the same day, another day or another campaign; the share
                  of cell-median variance that is place; how far one line moves along its path;
    agreement  -- point cloud against the 2016 DEM at the same points; core-box points against
                  the DEM-based tile medians; every date inside the project window.

Usage
    python scripts/attribute_lidar_2016_offsets.py fetch [--workers 3] [--limit N] [--only TILE,...]
    python scripts/attribute_lidar_2016_offsets.py analyze

``fetch`` caches one JSON per tile under ``outputs/lidar_2016_flight_lines/`` (git-ignored)
and can be rerun to resume. ``analyze`` writes ``attribution.json``, ``segments.json`` and
``tiles_provenance.json`` under ``evidence/dem_sources/lidar_2016_flight_lines_<date>/``.
No point cloud or raster is kept.
Needs ``laspy`` with the ``lazrs`` backend (``pip install "laspy[lazrs]"``) for ``fetch`` only.
"""

from __future__ import annotations

import argparse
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
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Mapping, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.check_3dep_vertical_realization import CA_BUNDLE, TNM_API, _gdal_env, get  # noqa: E402
from scripts.compare_lidar_2016_2018 import (  # noqa: E402
    CORE_CRS,
    CONFIG_PATH,
    GRID_ZONE,
    MAX_SLOPE_DEG,
    OPEN_CLASSES,
    WORLDCOVER,
    erode,
    horn_slope,
    worldcover_tile,
)
from scripts.run_dem_vs_3dep_lidar import summarize  # noqa: E402

WORK_DIR = REPO_ROOT / "outputs" / "lidar_2016_flight_lines"
COMPARISON_C = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_vs_2018_2026-12-03" / "comparison.json"

LPC_DATASET = "Lidar Point Cloud (LPC)"
LPC_TITLE = "USGS Lidar Point Cloud PR PuertoRico 2015"
DEM_2018_DATASET = "Digital Elevation Model (DEM) 1 meter"
PR_BBOX = (-67.95, 17.85, -65.20, 18.55)
SOURCE_CRS = "EPSG:6566"   # NAD83(2011) / Puerto Rico and Virgin Is., metres; heights PRVD02 (GEOID12B)
USER_AGENT = "spiderweb-pr-lidar-2016-flight-lines/1.0"
REQUEST_GAP_S = 0.5         # minimum gap between point-cloud requests, across all threads
OPR_2016 = ("https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/OPR/Projects/PR_PuertoRico_2015/PR_PuertoRico_2015/"
            "TIFF/USGS_OPR_PR_PuertoRico_2015_{tile}.tif")
REPORT_2016 = ("https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/metadata/PR_PuertoRico_2015/PR_PuertoRico_2015/"
               "reports/USGS_PuertoRico_QL2_Lidar_Project_Report_Final_Delivery_20171228_rev1.pdf")

CAMPAIGNS = {1: (date(2016, 1, 26), date(2016, 5, 15)), 2: (date(2016, 12, 8), date(2017, 3, 16))}
PROJECT_WINDOW = (date(2016, 1, 26), date(2017, 3, 16))
GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)
LEAP_2017 = datetime(2017, 1, 1, tzinfo=timezone.utc)   # GPS - UTC: 17 s before, 18 s from here
CHUNK_FRACTIONS = (0.0, 1 / 3, 2 / 3, 1.0)
TILE_STEP = 150             # tile names count in 10 m units; tiles are 1.5 km apart
EVERY = 3
KEEP_CLASSES = (*OPEN_CLASSES, 50)
WC_ERODE_CELLS = 1          # one 10 m WorldCover cell, the 10 m erosion of the per-tile breakdown
LIFT_GAP_H = 3.0
SEGMENT_MIN = 200           # kept points for a segment to count
TILE_MIN = 500              # kept points for a tile median to count
CELL_M = 10_000.0           # place cells for the variance split
PAIR_CELL_M = 100.0         # cells on which two flight lines are compared at the same place
PAIR_CELL_MIN = 30          # kept points of one segment in a cell for the cell to count
AST = timezone(timedelta(hours=-4))   # Atlantic Standard Time; Puerto Rico keeps no daylight saving
AGREE_M = 0.03
BOOT = 2000
SEED = 20161
_TILE = re.compile(r"(\d{2}Q[A-Z]{2})(\d{4})(\d{4})")


# -- pure helpers (unit-tested) ---------------------------------------------------

def gps_to_utc(adjusted_gps_seconds: float) -> datetime:
    """Adjusted standard GPS time (GPS seconds - 1e9, LAS global-encoding bit 0) to UTC."""
    t = GPS_EPOCH + timedelta(seconds=float(adjusted_gps_seconds) + 1e9)
    leap = 18 if t - timedelta(seconds=18) >= LEAP_2017 else 17
    return t - timedelta(seconds=leap)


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


def eta_squared(values: Sequence[float], groups: Sequence) -> float | None:
    """Share of the variance of ``values`` between the means of ``groups`` (one-way ANOVA eta squared)."""
    v = np.asarray(values, dtype="float64")
    if v.size < 2:
        return None
    total = float(((v - v.mean()) ** 2).sum())
    if total == 0.0:
        return None
    between = 0.0
    g = np.asarray([str(x) for x in groups])
    for key in np.unique(g):
        sel = v[g == key]
        between += sel.size * float((sel.mean() - v.mean()) ** 2)
    return between / total


def bootstrap_median_diff(a: Sequence[float], b: Sequence[float], n: int = BOOT, seed: int = SEED) -> dict | None:
    """Median(b) - median(a) with a percentile bootstrap 95% interval."""
    a, b = np.asarray(a, dtype="float64"), np.asarray(b, dtype="float64")
    if a.size < 2 or b.size < 2:
        return None
    rng = np.random.default_rng(seed)
    diffs = np.median(rng.choice(b, (n, b.size)), axis=1) - np.median(rng.choice(a, (n, a.size)), axis=1)
    return {"difference_m": round(float(np.median(b) - np.median(a)), 3),
            "ci95_m": [round(float(np.percentile(diffs, 2.5)), 3), round(float(np.percentile(diffs, 97.5)), 3)],
            "n": [int(a.size), int(b.size)], "resamples": n, "seed": seed}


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


THROTTLE = _Throttle(REQUEST_GAP_S)


class RangeFile(io.RawIOBase):
    """A read-only, seekable view of a remote file that fetches fixed blocks by HTTP Range and counts bytes."""

    def __init__(self, url: str, block: int = 1 << 18):
        super().__init__()
        self.url, self.block, self.pos, self.cache = url, block, 0, {}
        # The first block's response also gives the file's size, ETag and date: no separate HEAD request.
        resp = self._open((0, block - 1))
        data, h = resp.read(), resp.headers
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
        headers = {"User-Agent": USER_AGENT}
        if rng is not None:
            headers["Range"] = f"bytes={rng[0]}-{rng[1]}"
        for k in range(attempts):
            req = urllib.request.Request(self.url, headers=headers)
            THROTTLE.wait()
            try:
                return urllib.request.urlopen(req, context=_ssl(), timeout=180)
            except urllib.error.HTTPError as e:
                if e.code not in (429, 500, 502, 503, 504) or k == attempts - 1:
                    raise
                wait = e.headers.get("Retry-After")
                pause = min(float(wait) if wait and wait.isdigit() else 2.0 ** (k + 2), 300.0)
                if e.code == 429:
                    THROTTLE.pause(pause)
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

    def _blk(self, i: int) -> bytes:
        if i not in self.cache:
            lo = i * self.block
            hi = min(self.size, lo + self.block) - 1
            data = self._open((lo, hi)).read()
            if len(data) != hi - lo + 1:
                raise IOError(f"short range read from {self.url}")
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

def _tnm_items(dataset: str, bbox: Sequence[float]) -> list[dict]:
    items, offset = [], 0
    while True:
        q = urllib.parse.urlencode({"datasets": dataset, "bbox": ",".join(f"{v}" for v in bbox), "max": "1000",
                                    "offset": str(offset)})
        page = json.loads(get(f"{TNM_API}?{q}"))
        got = page.get("items", [])
        items.extend(got)
        offset += len(got)
        if not got or offset >= int(page.get("total", 0)):
            return items


def lpc_tiles() -> dict[str, dict]:
    out = {}
    for it in _tnm_items(LPC_DATASET, PR_BBOX):
        if not str(it.get("title", "")).startswith(LPC_TITLE):
            continue
        url = it.get("downloadLazURL") or it.get("downloadURL")
        t = tile_id(url or "")
        if t and url and url.endswith(".laz"):
            out[t] = {"tile": t, "url": url, "size_bytes": it.get("sizeInBytes"), "bbox": it.get("boundingBox"),
                      "metadata_url": it.get("metaUrl")}
    return out


def dem_2018_tiles() -> list[dict]:
    out = []
    for it in _tnm_items(DEM_2018_DATASET, PR_BBOX):
        url = str(it.get("downloadURL", ""))
        if "_PR_PRVI_" in url and url.endswith("_2018.tif"):
            out.append({"url": url, "bbox": it.get("boundingBox"), "title": it.get("title")})
    return sorted(out, key=lambda d: d["url"])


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
    """Per-thread open 2018 and WorldCover datasets."""

    def __init__(self):
        self.local = threading.local()

    def get(self, url: str):
        import rasterio

        cache = getattr(self.local, "cache", None)
        if cache is None:
            cache = self.local.cache = {}
        if url not in cache:
            cache[url] = rasterio.open("/vsicurl/" + url)
        return cache[url]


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


def fetch_tile(entry: Mapping, dem_tiles: Sequence[Mapping]) -> dict:
    """Read four LAZ chunks of one 2016 tile and compare its ground points with the 2018 DEM (and the 2016 DEM)."""
    import laspy
    import rasterio
    from pyproj import Transformer

    f = RangeFile(entry["url"])
    rec = {"tile": entry["tile"], "url": entry["url"], "head": f.head, "segments": [], "rasters": []}
    core = entry.get("core")
    pooled = {"point_minus_2018": [], "dem2016_minus_2018": [], "point_minus_dem2016": [], "in_core": []}
    dem16_url = OPR_2016.format(tile=entry["tile"])
    try:
        dem16 = rasterio.open("/vsicurl/" + dem16_url)
    except rasterio.errors.RasterioIOError:
        dem16 = None
    rec["dem_2016_url"] = dem16_url if dem16 is not None else None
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
                cls = np.asarray(p.classification)
                ok = (cls == 2) & ~np.asarray(p.withheld, dtype=bool) & ~np.asarray(p.overlap, dtype=bool)
                if not ok.any():
                    continue
                x, y, z = np.asarray(p.x)[ok], np.asarray(p.y)[ok], np.asarray(p.z)[ok]
                gt, src = np.asarray(p.gps_time)[ok], np.asarray(p.point_source_id)[ok]
                z18, slope, cover_ok, used = _reference(x, y, dem_tiles)
                rec["rasters"].extend(u for u in used if u not in rec["rasters"])
                keep = np.isfinite(z18) & (slope < MAX_SLOPE_DEG) & cover_ok
                diff = z - z18
                z16 = _sample_native(dem16, x, y) if dem16 is not None else np.full(x.shape, np.nan)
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
                        "chunk": int(ch), "source_id": int(sid), "ground": int(sel.sum()), "kept": int(k.sum()),
                        "gps_min": round(float(gt[sel].min()), 3), "gps_max": round(float(gt[sel].max()), 3),
                        "gps_median": round(float(np.median(gt[sel])), 3),
                        "x_median": round(float(np.median(x[sel])), 1), "y_median": round(float(np.median(y[sel])), 1),
                        "z_median": round(float(np.median(z[sel])), 2),
                        "median_m": st["median_m"], "nmad_m": st["nmad_m"], "mean_m": st["mean_m"],
                        "cells": cell_medians(x[k], y[k], diff[k])})
    finally:
        if dem16 is not None:
            dem16.close()
    cat = {k: (np.concatenate(v) if v else np.array([])) for k, v in pooled.items()}
    rec["kept"] = segment_stats(cat["point_minus_2018"])
    rec["same_points"] = {k: segment_stats(cat[k]) for k in ("dem2016_minus_2018", "point_minus_dem2016")}
    if core:
        rec["in_core_box"] = segment_stats(cat["in_core"])
    rec["bytes_read"], rec["requests"] = f.bytes_read, f.requests
    return rec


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


def fetch(args) -> int:
    _gdal_env()
    config = json.loads(CONFIG_PATH.read_text())
    cores = core_boxes(config)
    lpc = lpc_tiles()
    dem = dem_2018_tiles()
    chosen = sorted(t for t in lpc if t in cores or every_third(t))
    if args.only:
        chosen = [t for t in chosen if t in set(args.only.split(","))]
    if args.limit:
        chosen = chosen[: args.limit]
    cache = WORK_DIR / "tiles"
    cache.mkdir(parents=True, exist_ok=True)
    (WORK_DIR / "catalogue.json").write_text(json.dumps({
        "fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "lpc_query": f"{TNM_API}?datasets={LPC_DATASET}&bbox={','.join(map(str, PR_BBOX))} (title {LPC_TITLE!r})",
        "dem_2018_query": f"{TNM_API}?datasets={DEM_2018_DATASET}&bbox={','.join(map(str, PR_BBOX))} (_PR_PRVI_*_2018.tif)",
        "lpc_tiles": len(lpc), "dem_2018_tiles": dem, "core_tiles": cores,
        "chosen": sorted(t for t in lpc if t in cores or every_third(t))}, indent=1))
    todo = [t for t in chosen if not (cache / f"{t}.json").exists()]
    print(f"{len(lpc)} LPC tiles, {len(dem)} 2018 DEM tiles; {len(chosen)} chosen, {len(todo)} to fetch", flush=True)
    done = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futs = {pool.submit(fetch_tile, {**lpc[t], "core": cores.get(t)}, dem): t for t in todo}
        for fut in as_completed(futs):
            t = futs[fut]
            done += 1
            try:
                rec = fut.result()
                rec["core_site"] = (cores.get(t) or {}).get("site")
                (cache / f"{t}.json").write_text(json.dumps(rec))
                (cache / f"{t}.error").unlink(missing_ok=True)
                print(f"[{done}/{len(todo)}] {t} kept {rec['kept']['n']} median {rec['kept']['median_m']} "
                      f"{rec['bytes_read'] / 1e6:.1f} MB", flush=True)
            except Exception as exc:  # noqa: BLE001 - one tile's failure is recorded and the run goes on
                (cache / f"{t}.error").write_text(f"{type(exc).__name__}: {exc}")
                print(f"[{done}/{len(todo)}] {t} FAILED {type(exc).__name__}: {exc}", flush=True)
    return 0


# -- analysis ---------------------------------------------------------------------

def ast_day(adjusted_gps_seconds: float) -> date:
    """Local (AST, UTC-4) date of a GPS time: an evening flight stays on its own day."""
    return gps_to_utc(adjusted_gps_seconds).astimezone(AST).date()


def flatten_segments(tiles: Iterable[Mapping]) -> list[dict]:
    """Segments with enough kept points, with local day, campaign, lift and 10 km cell attached."""
    segs = []
    for t in tiles:
        for s in t.get("segments", []):
            if s["kept"] >= SEGMENT_MIN and s["median_m"] is not None:
                segs.append({**s, "tile": t["tile"]})
    lift = lifts([s["gps_median"] for s in segs])
    for s, m in zip(segs, lift):
        day = ast_day(s["gps_median"])
        meds = [v[1] for v in (s.get("cells") or {}).values()]
        s.update({"day": day.isoformat(), "campaign": campaign_of(day), "lift": m,
                  "cell": cell_of(s["x_median"], s["y_median"]),
                  "along_p10_p90_m": (round(float(np.percentile(meds, 90) - np.percentile(meds, 10)), 3)
                                      if len(meds) >= 3 else None)})
    return segs


def shared_cells_only(segs: Sequence[Mapping]) -> list[dict]:
    """Segments with only the 100 m cells that another segment also covers (all the same-place test reads)."""
    count: dict[str, int] = {}
    for s in segs:
        for c in s.get("cells") or {}:
            count[c] = count.get(c, 0) + 1
    return [{**s, "cells": {c: v for c, v in (s.get("cells") or {}).items() if count[c] >= 2}} for s in segs]


def within_group_eta2(values: Sequence[float], groups: Sequence, within: Sequence) -> dict:
    """eta squared of ``groups`` after removing the mean of each ``within`` block, over blocks holding 2+ groups."""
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
        return {"blocks": 0, "segments": 0, "eta2": None}
    return {"blocks": blocks, "segments": int(keep.sum()), "eta2": eta_squared(resid[keep], [f"{a}|{b}" for a, b in zip(w[keep], g[keep])])}


def relation(a: Mapping, b: Mapping) -> str:
    if a["campaign"] != b["campaign"]:
        return "other_campaign"
    if a["day"] != b["day"]:
        return "other_day_same_campaign"
    if a["source_id"] != b["source_id"]:
        return "same_day_other_line"
    return "same_line"


def same_place_pairs(segs: Sequence[Mapping]) -> dict:
    """Compare segments only on the 100 m cells they share; the gap of a pair is the median of their cell differences.

    Also splits the variance of all cell medians on shared cells into place (between cells) and the rest, and gives
    the spread of each segment's own cells (how much one line's offset moves along its path inside a chunk).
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
        for i, med in rows:
            shared_vals.append(med)
            shared_cells.append(cell)
        for x in range(len(rows)):
            for y in range(x + 1, len(rows)):
                (i, mi), (j, mj) = sorted((rows[x], rows[y]))
                diffs.setdefault((i, j), []).append(mi - mj)
    cats: dict[str, list[float]] = {"same_line": [], "same_day_other_line": [], "other_day_same_campaign": [],
                                    "other_campaign": []}
    signed_c2_minus_c1 = []
    for (i, j), d in diffs.items():
        gap = float(np.median(d))
        rel = relation(segs[i], segs[j])
        cats[rel].append(abs(gap))
        if rel == "other_campaign":
            signed_c2_minus_c1.append(gap if segs[i]["campaign"] == 2 else -gap)
    along = [s["along_p10_p90_m"] for s in segs if s.get("along_p10_p90_m") is not None]
    out = {"cell_m": PAIR_CELL_M, "cell_min_points": PAIR_CELL_MIN,
           "pairs": {k: {"pairs": len(v), "median_abs_gap_m": (round(float(np.median(v)), 3) if v else None),
                         "p90_abs_gap_m": (round(float(np.percentile(v, 90)), 3) if v else None)} for k, v in cats.items()},
           "other_campaign_signed_c2_minus_c1_m": (round(float(np.median(signed_c2_minus_c1)), 3) if signed_c2_minus_c1 else None),
           "shared_cells": len({c for c in shared_cells}),
           "place_share_of_variance_on_shared_cells": eta_squared(shared_vals, shared_cells),
           "along_line_p10_p90_spread_m": {"segments_with_3_cells": len(along),
                                           "median_m": (round(float(np.median(along)), 3) if along else None)}}
    return out


def _q(v: Sequence[float], p: float) -> float | None:
    return round(float(np.percentile(v, p)), 3) if len(v) else None


def segment_summary(segs: Sequence[Mapping]) -> dict:
    """Everything the receipt says about segments, from the segments alone (as ``segments.json`` holds them)."""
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
    cells = [s["cell"] for s in segs]
    return {
        "segments": len(segs), "tiles_with_segments": len({s["tile"] for s in segs}),
        "segment_offsets": {"median_m": _q(vals, 50), "p10_m": _q(vals, 10), "p90_m": _q(vals, 90)},
        "campaign": {"segments": {str(k): len(v) for k, v in by_campaign.items()},
                     "tiles": {str(k): len({s["tile"] for s in segs if s["campaign"] == k}) for k in CAMPAIGNS},
                     "median_m": {str(k): _q(v, 50) for k, v in by_campaign.items()},
                     "nmad_m": {str(k): (summarize(np.asarray(v)).get("nmad_m") if v else None) for k, v in by_campaign.items()},
                     "campaign2_minus_campaign1": bootstrap_median_diff(by_campaign[1], by_campaign[2])},
        "eta2": {k: (round(e, 3) if e is not None else None) for k, e in {
                     "day": eta_squared(vals, [s["day"] for s in segs]),
                     "lift": eta_squared(vals, [s["lift"] for s in segs]),
                     "flight_line": eta_squared(vals, [f"{s['day']}|{s['source_id']}" for s in segs]),
                     "campaign": eta_squared(vals, [s["campaign"] for s in segs]),
                     "cell_10km": eta_squared(vals, cells),
                     "tile": eta_squared(vals, [s["tile"] for s in segs])}.items()},
        "within_10km_cell": {"day": within_group_eta2(vals, [s["day"] for s in segs], cells),
                             "campaign": within_group_eta2(vals, [s["campaign"] for s in segs], cells)},
        "same_place": same_place_pairs(segs),
        "days": day_rows,
        "flight_lines": {"count": len(line_days), "ids_on_more_than_one_day": sorted(k for k, v in line_days.items() if len(v) > 1)},
        "segment_days_outside_campaigns": sorted({s["day"] for s in segs if s["campaign"] is None}),
    }


def tile_summary(tiles: Sequence[Mapping], c_tiles: Mapping[str, float]) -> dict:
    """Tile offsets, the agreement tests and the date window, from the receipt's tile rows."""
    counted = [t for t in tiles if t["kept"]["n"] >= TILE_MIN and t["kept"]["median_m"] is not None]
    tile_vals = [t["kept"]["median_m"] for t in counted]
    same = [t for t in tiles if (t.get("same_points") or {}).get("point_minus_dem2016", {}).get("n", 0) >= TILE_MIN]
    pm = [t["same_points"]["point_minus_dem2016"]["median_m"] for t in same]
    gap_dem = [round(t["kept"]["median_m"] - t["same_points"]["dem2016_minus_2018"]["median_m"], 3) for t in same
               if t["same_points"]["dem2016_minus_2018"]["median_m"] is not None and t["kept"]["median_m"] is not None]
    core_rows = []
    for t in tiles:
        tid, box = t["tile"], t.get("in_core_box") or {}
        if tid in c_tiles and box.get("n", 0) >= TILE_MIN:
            core_rows.append({"tile": tid, "site": t.get("core_site"), "point_cloud_in_core_median_m": box["median_m"],
                              "point_cloud_whole_sample_median_m": t["kept"]["median_m"], "points_in_core": box["n"],
                              "dem_median_m": c_tiles[tid], "gap_m": round(box["median_m"] - c_tiles[tid], 3)})
    core_gaps = [abs(r["gap_m"]) for r in core_rows]
    read = {t["tile"] for t in tiles}
    core_short = sorted(t for t in c_tiles if t in read and t not in {r["tile"] for r in core_rows})
    days = [ast_day(t[k]) for t in tiles for k in ("gps_first", "gps_last") if t.get(k) is not None]
    return {
        "tile_offsets": {"tiles": len(tile_vals), "median_m": _q(tile_vals, 50), "p10_m": _q(tile_vals, 10),
                         "p90_m": _q(tile_vals, 90), "std_m": round(float(np.std(tile_vals)), 3) if tile_vals else None},
        "point_days": {"first": min(days).isoformat() if days else None, "last": max(days).isoformat() if days else None,
                       "outside_project_window": sorted({d.isoformat() for d in days
                                                         if not (PROJECT_WINDOW[0] <= d <= PROJECT_WINDOW[1])})},
        "agreement": {
            "point_cloud_vs_2016_dem_same_points": {
                "tiles": len(same), "point_minus_dem2016_tile_median_m": {"median": _q(pm, 50), "p10": _q(pm, 10), "p90": _q(pm, 90)},
                "tile_gap_point_vs_dem_offset_from_2018_m": {"median_abs": _q([abs(g) for g in gap_dem], 50),
                                                             "p90_abs": _q([abs(g) for g in gap_dem], 90),
                                                             "within": sum(abs(g) <= AGREE_M for g in gap_dem),
                                                             "of": len(gap_dem), "within_m": AGREE_M}},
            "core_tiles_vs_dem_comparison": {"dem_tiles_with_1ha": len(c_tiles), "tiles": len(core_rows),
                                             "read_but_under_min_points_in_core_box": core_short, "within_m": AGREE_M,
                                             "within": sum(g <= AGREE_M for g in core_gaps),
                                             "median_abs_gap_m": _q(core_gaps, 50), "rows": core_rows}},
    }


def tile_row(t: Mapping) -> dict:
    """The receipt's record of one tile: what was read, its pooled offsets and the span of its GPS times."""
    segs = t.get("segments", [])
    row = {k: t.get(k) for k in ("tile", "core_site", "point_count", "chunk_size", "chunk_count", "chunks_read",
                                 "kept", "same_points", "in_core_box", "bytes_read", "requests", "gps_time_type",
                                 "crs", "las_version", "point_format")}
    row["gps_first"] = min((s["gps_min"] for s in segs), default=None)
    row["gps_last"] = max((s["gps_max"] for s in segs), default=None)
    return row


def c_tile_medians(path: Path = COMPARISON_C) -> dict[str, float]:
    out = {}
    for site in json.loads(path.read_text()).get("sites", []):
        for t in (site.get("by_2016_tile") or {}).get("tiles", []):
            tid = tile_id(t["tile"])
            if tid and t.get("dem_2016_minus_2018_median_m") is not None and t.get("pixels", 0) >= 10_000:
                out[tid] = t["dem_2016_minus_2018_median_m"]
    return out


def analyze(args) -> int:
    cat = json.loads((WORK_DIR / "catalogue.json").read_text())
    tiles = []
    for t in cat["chosen"]:
        p = WORK_DIR / "tiles" / f"{t}.json"
        if p.exists():
            tiles.append(json.loads(p.read_text()))
    failed = sorted(p.stem for p in (WORK_DIR / "tiles").glob("*.error"))
    segs = flatten_segments(tiles)
    rows = [tile_row(t) for t in tiles]
    result = {**segment_summary(segs), **tile_summary(rows, c_tile_medians())}
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out = Path(args.out) if args.out else REPO_ROOT / "evidence" / "dem_sources" / f"lidar_2016_flight_lines_{day}"
    out.mkdir(parents=True, exist_ok=True)
    receipt = {
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "question": "Do the 2016 lidar's offsets from the 2018 lidar on flat open and built-up ground follow its campaigns, collection days or flight lines?",
        "surveys": {"2016": {"point_cloud": "USGS_LPC_PR_PuertoRico_2015_LAS_2018", "dem": "USGS_OPR_PR_PuertoRico_2015_<tile>.tif",
                             "crs": "EPSG:6566 + PRVD02 height (GEOID12B)",
                             "work_unit": "PR_PuertoRico_2015 (WESM: one work unit, collected 2016-01-26..2017-03-16)"},
                    "2018": {"product": "usgs_3dep_1m_pr_prvi_2018", "heights": "PRVD02 (GEOID12B)"}},
        "context_t2": {"report": REPORT_2016, "statements": [
            "The initial lidar aerial acquisition was conducted from January 26, 2016 through May 15, 2016.",
            "only eighty percent (80%) of the project areas was surveyed during this acquisition period due to persistent, low lying cloud cover in the southeast region",
            "The subsequent lidar survey commenced on December 8, 2016 and was completed on March 16, 2017.",
            "Leading Edge Geomatics operated two Cessna 172 (C-FMNB, C-FCAU) and a Piper Navajo (C-GKCN). Each of the Cessna's carried a Riegl 680i scanner and the Navajo carried a Riegl 780.",
            "the project area was broken down into three areas based on height above sea level"]},
        "method": {
            "tiles": f"2016 LPC tiles under the 2016-vs-2018 comparison's core tiles, plus every {EVERY}rd tile in each direction (tile-name easting and northing // {TILE_STEP} divisible by {EVERY})",
            "reads": f"HTTP byte ranges: header, chunk table and the LAZ chunks at fractions {list(round(f, 3) for f in CHUNK_FRACTIONS)} of each tile",
            "points": "class 2 (ground), not withheld, not flagged overlap",
            "reference": "2018 1 m DEM sampled bilinearly at each point after EPSG:6566 -> NAD83(2011) UTM (projection only); both PRVD02 via GEOID12B, no geoid shift",
            "mask": f"2018 Horn slope < {MAX_SLOPE_DEG} deg and ESA WorldCover 2021 class in {list(KEEP_CLASSES)} eroded by {WC_ERODE_CELLS} cell (10 m)",
            "segment": f"one PointSourceId (flight line) inside one chunk of one tile, with >= {SEGMENT_MIN} kept points; its offset is the median of 2016 ground minus 2018 DEM",
            "time": "adjusted standard GPS time (LAS global encoding bit 0); UTC = GPS - 17 s before 2017-01-01, - 18 s after; days are AST (UTC-4)",
            "lift": f"sampled GPS times split where more than {LIFT_GAP_H} h pass without a sample (aircraft flying at the same time share a lift)",
            "same_place": f"segments compared on shared {PAIR_CELL_M:.0f} m cells (EPSG:6566) with >= {PAIR_CELL_MIN} kept points each; a pair's gap is the median of its cell differences",
            "within_10km_cell": f"segment offsets minus their {CELL_M / 1000:.0f} km cell mean, over cells holding two or more days (or campaigns)",
            "tile_median": f"median over all kept points of a tile, counted with >= {TILE_MIN} points",
            "agreement": (f"(a) the same kept points against the 2016 OPR DEM tile of the same name, sampled bilinearly; "
                          f"(b) core-tile points inside the comparison's 3 km core box against the DEM-based per-tile medians "
                          f"of lidar_2016_vs_2018_2026-12-03 (tiles with >= 1 ha); both within {AGREE_M} m"),
            "bootstrap": f"{BOOT} resamples, seed {SEED}, percentile 95% interval",
        },
        "tiles_chosen": len(cat["chosen"]), "tiles_read": len(tiles), "tiles_failed": failed,
        "bytes_read": int(sum(t.get("bytes_read", 0) for t in tiles)),
        "summary": result,
        "tiles": rows,
    }
    with (out / "segments.json").open("w") as fh:
        fh.write("[\n" + ",\n".join(json.dumps(s, separators=(",", ":")) for s in shared_cells_only(segs)) + "\n]\n")
    (out / "attribution.json").write_text(json.dumps(receipt, indent=1) + "\n")
    raster_urls = sorted({u for t in tiles for u in t.get("rasters", [])})
    prov = {"generated": receipt["generated"], "lpc_query": cat["lpc_query"], "dem_2018_query": cat["dem_2018_query"],
            "lpc_tiles": [{"tile": t["tile"], "url": t["url"], **t["head"], "bytes_read": t["bytes_read"],
                           "chunks_read": t["chunks_read"]} for t in tiles],
            "rasters_read": raster_urls}
    (out / "tiles_provenance.json").write_text(json.dumps(prov, indent=1) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k not in ("days", "agreement")}, indent=1)[:8000])
    print(json.dumps({k: v for k, v in result["agreement"]["core_tiles_vs_dem_comparison"].items() if k != "rows"}))
    print("receipt:", out)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="read the sampled chunks of each chosen 2016 tile (resumable)")
    f.add_argument("--workers", type=int, default=3)
    f.add_argument("--limit", type=int, default=0)
    f.add_argument("--only", default="", help="comma-separated tile ids to fetch (of the chosen ones)")
    a = sub.add_parser("analyze", help="write the receipt from the cached tiles")
    a.add_argument("--out", default="")
    args = ap.parse_args(argv)
    return fetch(args) if args.cmd == "fetch" else analyze(args)


if __name__ == "__main__":
    raise SystemExit(main())
