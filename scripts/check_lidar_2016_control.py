#!/usr/bin/env python3
"""What in the 2016 survey's vertical control could make its place pattern (vector F).

The 2016 island-wide lidar (USGS project PR_PuertoRico_2015; NOAA Digital Coast 8630; elevation
inventory ``pr_commonwealth_lidar_2016``) sits about 6 cm below the 2018 survey on open flat ground,
by an amount that changes from place to place. The 2026-12-15 receipt
(``lidar_2016_place_pattern_2026-12-15``) puts about 78% of that place pattern on 2016. This script
reads everything public about how 2016 was tied to the ground and tests it.

Records (USGS staged metadata of the project, ``StagedProducts/Elevation/metadata/PR_PuertoRico_2015/``):

* Dewberry's QA checkpoints (``reports/Puerto_Rico_Checkpoints.xlsx``: 213 points; the checkpoint report
  states 215), surveyed by VRS RTK on PRVD02 through GEOID12B from 2016-01-30 to 02-05, and the
  141-point interim subset (shapefile);
* the ground-control workbook (``reports/Puerto_Rico_GCP.xlsx``), which lists only the ten CORS
  base stations;
* the FGDC metadata of the vendor deliverables (``reports/vendor_provided_xml/``): the 82
  "calibration points" Dewberry surveyed for the acquisition vendor (Leading Edge Geomatics, LEG),
  the checkpoints and the project lineage;
* the checkpoint survey report and the project report, read by their ETags; the figures this script
  uses from them are transcribed below with their page numbers (no PDF parser is a dependency);
* NGS's published coordinates of the ten CORS (NOAA CORS open data, ``coord_08``: IGS08-era
  NAD83(2011) epoch 2010.0, the coordinates current in 2016) and NGS Data Explorer records of the 13
  NGS monuments Dewberry occupied.

At each checkpoint it samples the 2016 OPR DEM, the 2018 1 m DEM and the D24 1 m DEM, both as the
value of the pixel that contains the point (Dewberry's ArcMap test) and bilinearly. Nothing raster
is stored; DEM tiles and the NGS geoid grids are read as cloud-optimised GeoTIFF windows over HTTP.

    python -I scripts/check_lidar_2016_control.py fetch     # cache under outputs/lidar_2016_control/
    python -I scripts/check_lidar_2016_control.py analyze   # receipt under evidence/dem_sources/lidar_2016_control_<date>/

The thresholds of every test are fixed below, before the run. Gate G0 (reproducing Dewberry's DEM
NVA test) must pass before F1-F3 are reported.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import sys
import time
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.attribute_lidar_2016_offsets import (  # noqa: E402
    BOOT,
    CORS_2016,
    REPORT_2016,
    REPORT_2016_ETAG,
    SEED,
    bootstrap_median,
    bootstrap_median_diff,
    campaign_of,
    omega_squared,
    robust_keep,
    source_id_block,
    spearman,
    tile_id,
)
from scripts.check_3dep_ngs_benchmarks import parse_mark, query_box  # noqa: E402
from scripts.check_3dep_vertical_realization import (  # noqa: E402
    GEOID_GRIDS,
    _gdal_env,
    _ssl,
    _tnm_tiles,
    summarize,
)
from scripts.compare_lidar_2016_2018 import _opr_2016  # noqa: E402
from scripts.trace_lidar_2016_place_pattern import (  # noqa: E402
    dominant_day,
    geoid_at,
    load_geoids,
    tile_footprint,
)

WORK_DIR = REPO_ROOT / "outputs" / "lidar_2016_control"
E_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_place_pattern_2026-12-15"
D_RECEIPT = REPO_ROOT / "evidence" / "dem_sources" / "lidar_2016_flight_lines_2026-12-13"
USER_AGENT = "spiderweb-pr-lidar-2016-control/1.0"
SOURCE_CRS = "EPSG:6566"   # NAD83(2011) / Puerto Rico and Virgin Is., metres; heights PRVD02 (GEOID12B)

STAGED = "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/metadata/PR_PuertoRico_2015/PR_PuertoRico_2015/"
CHECKPOINTS_XLSX = STAGED + "reports/Puerto_Rico_Checkpoints.xlsx"
GCP_XLSX = STAGED + "reports/Puerto_Rico_GCP.xlsx"
CHECKPOINT_REPORT = STAGED + "reports/Puerto_Rico_Checkpints_Survey%20Report.pdf"
INTERIM_DBF = STAGED + "shapefiles/Puerto_Rico_Interim_Checkpoints.dbf"
INTERIM_PRJ = STAGED + "shapefiles/Puerto_Rico_Interim_Checkpoints.prj"
VENDOR_XML = {
    "calibration_points": STAGED + "reports/vendor_provided_xml/USGS_Puerto_Rico_CALIBRATION_POINTS.xml",
    "survey_checkpoints": STAGED + "reports/vendor_provided_xml/USGS_Puerto_Rico_SURVEY_CHECKPOINTS.xml",
    "project": STAGED + "reports/vendor_provided_xml/USGS_Puerto_Rico_PROJECT.xml",
}
CORS_COORD = "https://noaa-cors-pds.s3.amazonaws.com/coord/coord_08/{station}_08.coord.txt"
GEOID09 = "https://cdn.proj.org/us_noaa_g2009p01.tif"   # GEOID09 Puerto Rico / USVI grid, for the base-station test only

# -- transcribed records (T1/T2), with pages -------------------------------------------------------

# Project report (REPORT_2016, 126 pp; ETag REPORT_2016_ETAG). Delta Z = DEM (or lidar) minus survey:
# Table 13, VVA-04, DEM 1.790 - survey 2.126 = -0.336.
REPORT_FIGURES = {
    "acquisition_areas": {"page": 8, "text": "Due to large changes in terrain height, the project area was broken down "
                          "into three areas based on height above sea level."},
    "swath_deliveries": {"page": 8, "text": "Dewberry received calibrated swath data from LEG on April 4, 2016 and "
                         "August 2, 2016."},
    "data_void": {"pages": "15, 21-22", "text": "Data voids ... are present in the southeast region of Puerto Rico's "
                  "mainland. Lidar data could not be collected in this area due to persistent cloud cover"},
    "control": {"page": 10, "text": "Ten CORS base stations listed in Table 2 were employed by Leading Edge Geomatics "
                "for the collection. ... All control and calibration points are also provided in shapefile format "
                "as part of the final deliverables."},
    "leg_internal_check": {"page": 14, "points": 837, "average_dz_m": 0.062, "rms_m": 0.083, "std_m": 0.055,
                           "accuracy_95_m": 0.163,
                           "text": "A preliminary RMSEz error check is performed by Leading Edge Geomatics at this stage "
                                   "of the project life cycle in the raw lidar dataset against GPS static and kinematic "
                                   "data ... compared to 837 GPS static check points."},
    "swath_nva": {"page": 15, "table": 3, "n": 125, "rmse_m": 0.097, "mean_m": -0.011, "median_m": -0.023,
                  "std_m": 0.097, "min_m": -0.254, "max_m": 0.467, "removed": ["NVA-27", "NVA-41", "NVA-85"],
                  "removed_page": 15,
                  "table4_note": "Table 4 gives NVA-85 as easting 228041.671, northing 235139.849: the two the other "
                                 "way round from the workbook and the checkpoint report, whose position is in the void"},
    "table5": {"pages": "34-40", "checkpoints": 212, "nva": 127, "vva": 85, "nva_not_listed": ["NVA-85"]},
    "classified_nva": {"page": 43, "table": 9, "n": 127, "rmse_m": 0.093, "mean_m": -0.023, "median_m": -0.034,
                       "std_m": 0.090, "min_m": -0.274, "max_m": 0.229, "removed": ["NVA-85"], "removed_page": 40},
    "dem_nva": {"page": 58, "table": 14, "n": 127, "rmse_m": 0.094, "mean_m": -0.022, "median_m": -0.026,
                "std_m": 0.092, "min_m": -0.264, "max_m": 0.224,
                "method": "the elevation of the pixel that contains the x/y coordinates of the checkpoint (Esri ArcMap), p57"},
    "dem_vva": {"page": 58, "table": 14, "n": 85, "p95_m": 0.231, "mean_m": 0.016, "median_m": 0.016},
    "appendix_b": {"page": 61, "file": "Appendix_B_Puerto_Rico_Lidar_Ground_Control_Survey_Report.pdf",
                   "public": False},
}
# Project report Table 2 (pp 10-11): the base stations' NAD83(2011) ellipsoid height and PRVD02 (GEOID12B)
# orthometric height as LEG gave them.
CORS_HEIGHTS_2016 = {"PRAR": (-18.543, 24.9412), "PRGY": (35.76, 75.2273), "PRHL": (-22.539, 18.8358),
                     "PRJC": (24.727, 66.4938), "PRLP": (58.883, 98.7046), "PRFJ": (-20.768, 20.6545),
                     "PRLT": (-13.36, 26.7868), "PRN4": (131.067, 169.7802), "VITH": (6.38, 48.5751),
                     "CRO1": (-29.423, 11.8903)}

# Checkpoint survey report (CHECKPOINT_REPORT, 25 pp), section 2.4 (pp 7-8): the 13 NGS monuments, VRS
# observed against NGS data sheet, EPSG:6566 metres; dZ = observed - data sheet, "N/A" where the report gives none.
# PIDs in the report's order (p7), which is the table's.
MONUMENTS = (
    ("B 1018", "DN8632", 253301.934, 320807.744, 0.956, 1.013, -0.057),
    ("L 1017", "DO1063", 255455.798, 284113.274, 3.433, 3.392, 0.041),
    ("HUMACAO 2", "AB9846", 233305.105, 264562.753, 33.204, 33.252, -0.048),
    ("BERRIOS", "DE5485", 267123.114, 201085.701, 43.256, 43.368, None),
    ("UTUADO", "AB9838", 248478.171, 170061.955, 166.508, 166.476, 0.032),
    ("SANABRIA", "DE5470", 265276.028, 230024.220, 3.929, 3.927, 0.002),
    ("MAGAS", "AB9842", 220084.464, 164710.331, 8.414, 8.450, -0.036),
    ("COCO", "AB9844", 218681.540, 219613.401, 45.296, 45.410, None),
    ("GPS 62", "DI1789", 246946.524, 123063.992, 3.976, 3.988, -0.012),
    ("M 1005", "DE5532", 270891.014, 140261.255, 108.166, 108.204, -0.038),
    ("LAJAS 2", "AB9841", 226494.729, 144332.157, 87.879, 87.909, -0.030),
    ("975 2695 H", "DN8538", 229319.911, 301787.900, 3.661, 3.654, 0.007),
    ("UPRM GPS 13", "DI1785", 242403.871, 125328.955, 18.040, 18.280, None),
)
MONUMENT_COLUMNS = ("name", "pid", "northing_m", "easting_m", "observed_m", "data_sheet_m", "reported_dz_m")
# The report states 215 check points (pp 3 and 7) but its final coordinates (section 3, from p 11), its
# observation schedule (section 4, pp 17-22) and the workbook list 213: NVA-1..130 without NVA-127 and NVA-129,
# and VVA-1..85. Section 5 (pp 23-25): vertical difference of each re-observation from the first occupation
# (m), 102 rows; VVA-19 has a second date but no comparison row.
STATED_CHECKPOINTS = {"n": 215, "pages": "3, 7"}
LISTED_CHECKPOINTS = 213
NUMBERING_GAPS = ("NVA-127", "NVA-129")
SCHEDULE_ROWS = 213
SCHEDULE_YEAR_SLIPS = ("NVA-25", "NVA-94", "VVA-31")  # dated 2015 with 2016 day-of-year numbers
SURVEY_DAYS = ("2016-01-30", "2016-02-05")
REOBSERVED_ONLY_DATED = ("VVA-19",)
REOBSERVATIONS = (
    "NVA-1:-0.013 NVA-2:+0.006 NVA-3:+0.003 NVA-4:-0.007 NVA-5:-0.008 NVA-6:-0.010 NVA-7:+0.001 NVA-8:-0.010 "
    "NVA-9:+0.001 NVA-10:+0.006 NVA-11:-0.017 NVA-13:+0.001 NVA-14:+0.006 NVA-16:+0.011 NVA-18:+0.018 "
    "NVA-20:-0.027 NVA-21:+0.018 NVA-22:-0.009 NVA-23:+0.003 NVA-24:+0.015 NVA-29:-0.006 NVA-36:+0.010 "
    "NVA-37:-0.002 NVA-38:-0.017 NVA-39:-0.016 NVA-44:+0.001 NVA-50:-0.024 NVA-51:-0.003 NVA-52:-0.018 "
    "NVA-56:-0.004 NVA-57:+0.010 NVA-58:+0.001 NVA-61:+0.008 NVA-62:+0.004 NVA-63:-0.011 NVA-64:-0.012 "
    "NVA-68:-0.014 NVA-70:-0.011 NVA-72:+0.006 NVA-73:-0.008 NVA-81:+0.026 NVA-82:+0.022 NVA-83:-0.013 "
    "NVA-84:-0.026 NVA-88:-0.031 NVA-97:-0.009 NVA-98:+0.007 NVA-100:+0.014 NVA-101:-0.001 NVA-102:+0.010 "
    "NVA-104:-0.012 NVA-105:-0.012 NVA-106:-0.010 NVA-107:-0.002 NVA-108:+0.009 NVA-109:-0.012 NVA-110:-0.009 "
    "VVA-1:+0.009 VVA-2:+0.006 VVA-3:+0.010 VVA-4:+0.008 VVA-6:+0.007 VVA-7:+0.018 VVA-8:-0.009 VVA-9:+0.015 "
    "VVA-10:-0.007 VVA-11:-0.022 VVA-12:-0.059 VVA-16:+0.003 VVA-20:+0.017 VVA-21:+0.015 VVA-22:-0.014 "
    "VVA-25:-0.005 VVA-26:-0.073 VVA-27:+0.012 VVA-28:+0.007 VVA-33:+0.002 VVA-34:-0.001 VVA-37:-0.013 "
    "VVA-39:+0.021 VVA-44:+0.014 VVA-46:-0.018 VVA-47:+0.011 VVA-48:+0.010 VVA-49:-0.002 VVA-50:-0.019 "
    "VVA-54:-0.008 VVA-64:+0.015 VVA-66:-0.010 VVA-67:+0.010 VVA-68:+0.000 VVA-70:+0.009 VVA-72:-0.018 "
    "VVA-73:-0.001 VVA-76:+0.016 VVA-78:+0.007 VVA-79:+0.001 VVA-81:-0.032 VVA-82:-0.006 VVA-83:+0.009 "
    "VVA-84:-0.044 VVA-85:-0.009"
)
# Re-observations made on the same visit as the first occupation (minutes apart, from the schedule).
SAME_VISIT = {"NVA-84": 24, "NVA-105": 6, "NVA-106": 9, "NVA-107": 10, "NVA-108": 8, "NVA-109": 7, "NVA-110": 10,
              "VVA-1": 5, "VVA-2": 8, "VVA-3": 6, "VVA-4": 8, "VVA-6": 11, "VVA-7": 6, "VVA-8": 7, "VVA-9": 12}

# Searched for the records that are not public, 2026-12-15 (read-only).
SEARCH_LOG = (
    {"place": "USGS staged metadata, PR_PuertoRico_2015 (reports, shapefiles, breaklines, best_use_xml, vendor_provided_xml)",
     "result": "checkpoint report, checkpoint and GCP workbooks (GCP = the 10 CORS only), interim checkpoints, project "
               "report, FGDC metadata incl. CALIBRATION_POINTS (82 points, metadata only). Not found: Appendix B, "
               "the calibration points themselves, LEG's 837 check points, LEG's acquisition/calibration report."},
    {"place": "USGS LPC metadata, USGS_LPC_PR_PuertoRico_2015_LAS_2018 and USGS_LPC_PR_PuertoRico_2016_LAS_2017",
     "result": "per-tile XML only"},
    {"place": "NOAA Digital Coast 8630 bucket (laz/geoid18/8630/)", "result": "metadata, min/max csv, tile index, "
     "STAC; supplemental links only the project report and an extent KMZ"},
    {"place": "NOAA InPort 54852", "result": "the same two links; lineage says the deliverables included 'survey "
     "control, and a final acquisition/calibration report'"},
    {"place": "USGS ScienceBase", "result": "'Puerto Rico QL2 Lidar', 'G15PD00885', 'Ground Control Survey Report "
     "Puerto Rico lidar', 'Leading Edge Geomatics Puerto Rico': 0 items; 'PR_PuertoRico_2015': 11,243 per-tile "
     "items linking back to the staged folder"},
    {"place": "USGS Publications Warehouse", "result": "'Puerto Rico lidar ground control': 1 item (indexId "
     "70273201, PE&RS 91(12):777-785, 2025; paywalled; the project it tests in Puerto Rico is not stated in its "
     "abstract); 'Puerto Rico QL2 lidar': 0"},
    {"place": "data.gov catalog API", "result": "unreachable (HTTP 404 at /api/3/action and /api/action)"},
)
SEARCH_DATE = "2026-12-15"

# -- rules, fixed before the run -------------------------------------------------------------------

G0_RULE = {"n": 127, "n_tol": 3, "mean_m": -0.022, "mean_tol_m": 0.01, "rmse_m": 0.094, "rmse_tol_m": 0.01,
           "points": "NVA of Table 5 (every workbook NVA but NVA-85)", "sampling": "containing pixel"}
F1_RULE = {"min_rho": 0.4, "min_ci_low": 0.2, "max_abs_other": 0.2,
           "points": "G0's NVA points whose 2016 tile is in the 2026-12-15 receipt"}
F2_RULE = {"tolerance_m": 0.02}
SHAPE_RULE = {"min_share": 0.2, "margin": 0.1}
HEIGHT_EDGES_M = (300.0, 600.0)
EDGE_M = 100.0            # a checkpoint this close to its 2016 tile's edge is "at a seam"
BASE_H_TOL_M = 0.02       # base-station ellipsoid heights agree with NGS's to this
TILE_STEP_M = 1500.0
LOOKUP_REPEATS = 3        # TNM API answers per tile lookup; the tiles used are their union


# -- pure helpers ----------------------------------------------------------------------------------

def reobservations(text: str = REOBSERVATIONS) -> dict[str, float]:
    return {k: float(v) for k, v in (item.split(":") for item in text.split())}


def table5_nva(ids: Sequence[str]) -> list[str]:
    drop = set(REPORT_FIGURES["table5"]["nva_not_listed"])
    return [i for i in ids if i.startswith("NVA-") and i not in drop]


def height_band(z: float | None, edges: Sequence[float] = HEIGHT_EDGES_M) -> str | None:
    if z is None or not math.isfinite(z):
        return None
    if z < edges[0]:
        return f"<{edges[0]:g}"
    if z < edges[1]:
        return f"{edges[0]:g}-{edges[1]:g}"
    return f">={edges[1]:g}"


def nearest_cors(x: float, y: float, stations: Mapping[str, tuple[float, float]] = CORS_2016) -> tuple[str, float]:
    name = min(stations, key=lambda s: (stations[s][0] - x) ** 2 + (stations[s][1] - y) ** 2)
    return name, math.hypot(stations[name][0] - x, stations[name][1] - y) / 1000.0


def edge_distance(tile: str, x: float, y: float) -> float | None:
    """Distance (m) from (x, y) to the nearest edge of the 2016 tile ``tile`` (EPSG:6566); None if outside it."""
    try:
        x0, y0, x1, y1 = tile_footprint(tile, x)
    except ValueError:
        return None
    d = float(min(x - x0, x1 - x, y - y0, y1 - y))
    return d if d >= 0 else None


def at_seam(edge_m: float | None, limit: float = EDGE_M) -> bool:
    return edge_m is not None and edge_m <= limit


def surface_fit(x: Sequence[float], y: Sequence[float], v: Sequence[float]) -> dict | None:
    """A smooth field: least-squares plane plus quadratic in x and y; R2 and adjusted R2 (6 parameters)."""
    x, y, v = (np.asarray(a, dtype="float64") for a in (x, y, v))
    n, p = v.size, 6
    if n <= p + 1 or v.var() == 0:
        return None
    xs, ys = (x - x.mean()) / 1e5, (y - y.mean()) / 1e5
    a = np.c_[np.ones_like(xs), xs, ys, xs * xs, xs * ys, ys * ys]
    coef = np.linalg.lstsq(a, v, rcond=None)[0]
    resid = v - a @ coef
    r2 = 1.0 - float((resid ** 2).sum() / ((v - v.mean()) ** 2).sum())
    return {"n": int(n), "parameters": p, "r2": round(r2, 3), "adj_r2": round(1.0 - (1.0 - r2) * (n - 1) / (n - p), 3),
            "residuals": resid}


def shape_verdict(best_omega: float | None, adj_r2: float | None, rule: Mapping = SHAPE_RULE) -> str:
    """block-like / smooth / undetermined, from the best grouping's omega2 and the surface's adjusted R2."""
    w = -math.inf if best_omega is None else best_omega
    s = -math.inf if adj_r2 is None else adj_r2
    if w >= rule["min_share"] and w - s >= rule["margin"]:
        return "block-like"
    if s >= rule["min_share"] and s - w >= rule["margin"]:
        return "smooth"
    return "undetermined"


def spearman_ci(a: Sequence[float], b: Sequence[float], boot: int = BOOT, seed: int = SEED) -> dict | None:
    a, b = np.asarray(a, dtype="float64"), np.asarray(b, dtype="float64")
    rho = spearman(a, b)
    if rho is None:
        return None
    rng = np.random.default_rng(seed)
    draws = []
    for _ in range(boot):
        i = rng.integers(0, a.size, a.size)
        r = spearman(a[i], b[i])
        if r is not None:
            draws.append(r)
    return {"n": int(a.size), "rho": round(rho, 3),
            "ci95": [round(float(np.percentile(draws, 2.5)), 3), round(float(np.percentile(draws, 97.5)), 3)],
            "resamples": boot, "seed": seed}


def f1_verdict(own: Mapping | None, other: Mapping | None, rule: Mapping = F1_RULE) -> str:
    """Whose error the checkpoints show in the tile pattern: 2016's, 2018's, mixed or not confirmed."""
    if not own or not other:
        return "not tested"

    def strong(s):
        return s["rho"] >= rule["min_rho"] and s["ci95"][0] > rule["min_ci_low"]

    if strong(own) and abs(other["rho"]) < rule["max_abs_other"]:
        return "2016's"
    if strong(other) and abs(own["rho"]) < rule["max_abs_other"]:
        return "2018's"
    if own["ci95"][0] > 0 and other["ci95"][0] > 0:
        return "mixed"
    return "not confirmed"


def gate(stats: Mapping, rule: Mapping = G0_RULE) -> dict:
    checks = {"n": abs(stats["samples"] - rule["n"]) <= rule["n_tol"],
              "mean": abs(stats["mean_m"] - rule["mean_m"]) <= rule["mean_tol_m"],
              "rmse": abs(stats["rmse_m"] - rule["rmse_m"]) <= rule["rmse_tol_m"]}
    return {"passed": all(checks.values()), "checks": checks, "rule": dict(rule)}


def leg_readings(leg: Mapping = REPORT_FIGURES["leg_internal_check"],
                 swath: Mapping = REPORT_FIGURES["swath_nva"]) -> dict:
    """LEG's 'Average dz' against Dewberry's swath mean, under each reading of what LEG's figure is."""
    m, rms, sd, dw = leg["average_dz_m"], leg["rms_m"], leg["std_m"], swath["mean_m"]
    return {
        "identity_rms_from_mean_and_std_m": round(math.hypot(m, sd), 4),
        "readings": [
            {"reading": "signed, lidar minus LEG control (TerraScan's dz), checked after the final adjustment",
             "leg_control_minus_dewberry_checkpoints_m": round(dw - m, 3)},
            {"reading": "signed, LEG control minus lidar", "leg_control_minus_dewberry_checkpoints_m": round(dw + m, 3)},
            {"reading": "signed, lidar minus LEG control, checked before a final (mean) adjustment that removed it",
             "leg_control_minus_dewberry_checkpoints_m": None,
             "note": "consistent with Dewberry's swath mean; the adjustment the lineage describes would take it out"},
            {"reading": "mean of |dz|", "leg_control_minus_dewberry_checkpoints_m": None,
             "zero_mean_normal_with_this_rms": {"mean_abs_m": round(rms * math.sqrt(2 / math.pi), 3),
                                                "std_abs_m": round(rms * math.sqrt(1 - 2 / math.pi), 3)}},
        ],
    }


# -- parsing (downloaded bytes, in memory) -----------------------------------------------------------

def xlsx_rows(blob: bytes) -> list[list]:
    """Cell values of the first sheet of an .xlsx, row by row (shared strings resolved, numbers as float)."""
    z = zipfile.ZipFile(BytesIO(blob))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        sst = z.read("xl/sharedStrings.xml").decode("utf-8")
        for si in re.findall(r"<si>(.*?)</si>", sst, re.S):
            shared.append("".join(re.findall(r"<t[^>]*>(.*?)</t>", si, re.S)))
    sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
    rows = []
    for row in re.findall(r"<row[^>]*>(.*?)</row>", sheet, re.S):
        cells = []
        for attrs, body in re.findall(r"<c([^>]*?)(?:/>|>(.*?)</c>)", row, re.S):
            v = re.search(r"<v>(.*?)</v>", body or "")
            if v is None:
                cells.append(None)
            elif 't="s"' in attrs:
                cells.append(shared[int(v.group(1))].strip())
            else:
                cells.append(float(v.group(1)))
        rows.append(cells)
    return rows


def checkpoint_rows(rows: list[list]) -> list[dict]:
    """The workbook's points: POINT # | NORTHING (m) | EASTING (m) | ELEV. (m) (northing first)."""
    out = []
    for r in rows:
        m = re.fullmatch(r"(NVA|VVA)-(\d+)", r[0]) if len(r) >= 4 and isinstance(r[0], str) else None
        if m and all(isinstance(v, float) for v in r[1:4]):
            # the workbook writes VVA-1..9 as VVA-01..09; the reports write VVA-1..9
            out.append({"id": f"{m.group(1)}-{int(m.group(2))}", "workbook_id": r[0], "type": m.group(1),
                        "northing_m": r[1], "easting_m": r[2], "elev_m": r[3]})
    return out


def gcp_rows(rows: list[list]) -> list[dict]:
    out = []
    for r in rows:
        vals = [v for v in r if v is not None]
        if len(vals) >= 3 and isinstance(vals[0], str) and re.fullmatch(r"[A-Z0-9]{4}", vals[0]) and all(isinstance(v, float) for v in vals[1:3]):
            out.append({"name": vals[0], "values": vals[1:]})
    return out


def dbf_records(blob: bytes) -> list[dict]:
    """dBase III records (deleted rows skipped), fields stripped; numeric fields as float where they parse."""
    n, header_len, rec_len = struct.unpack("<IHH", blob[4:12])
    fields, pos = [], 32
    while blob[pos] != 0x0D:
        name = blob[pos:pos + 11].split(b"\x00")[0].decode("ascii")
        ftype, flen = chr(blob[pos + 11]), blob[pos + 16]
        fields.append((name, ftype, flen))
        pos += 32
    out = []
    for i in range(n):
        rec = blob[header_len + i * rec_len: header_len + (i + 1) * rec_len]
        if rec[:1] == b"*":
            continue
        off, row = 1, {}
        for name, ftype, flen in fields:
            raw = rec[off:off + flen].decode("latin-1").strip()
            off += flen
            if ftype in "NF":
                try:
                    row[name] = float(raw)
                except ValueError:
                    row[name] = None
            else:
                row[name] = raw
        out.append(row)
    return out


def fgdc_facts(xml: str) -> dict:
    """Counts, dates, bounding box and the adjustment sentences of a vendor FGDC record."""
    def first(tag):
        m = re.search(rf"<{tag}>(.*?)</{tag}>", xml, re.S)
        return m.group(1).strip() if m else None

    text = re.sub(r"\s+", " ", " ".join(re.findall(r"<procdesc>(.*?)</procdesc>", xml, re.S)))
    counts = re.findall(r"provide (\d+) (calibration points|QA Check Points)", text)
    monuments = re.findall(r"(\w+(?: \(\d+\))?) existing NGS monuments", text)
    adjust = [s.strip() for s in re.split(r"(?<=\.) ", text) if re.search(r"adjustment|adjusted to", s, re.I)]
    return {"bbox": {k: float(first(t)) for k, t in (("west", "westbc"), ("east", "eastbc"), ("north", "northbc"),
                                                     ("south", "southbc")) if first(t) is not None},
            "begdate": first("begdate"), "enddate": first("enddate"), "procdate": first("procdate"),
            "counts": [{"n": int(n), "what": w} for n, w in counts], "ngs_monuments_stated": monuments,
            "adjustment_sentences": adjust}


def cors_arp_height(text: str) -> dict:
    """NAD83(2011) epoch 2010.0 ellipsoid height of the antenna reference point (the first NAD_83 block)."""
    m = re.search(r"NAD_83 \(2011\) POSITION \(EPOCH ([\d.]+)\).*?ellipsoid height =\s*(-?[\d.]+)", text, re.S)
    ret = re.search(r"Retrieved from NGS DataBase on (\S+)", text)
    return {"epoch": m.group(1) if m else None, "arp_ellipsoid_height_m": float(m.group(2)) if m else None,
            "retrieved": ret.group(1) if ret else None}


# -- fetch -----------------------------------------------------------------------------------------------

CLIENTS = {"downloads_and_heads": USER_AGENT,
           "tnm_api": "spiderweb-pr-3dep-vertical-realization/1.0 (scripts/check_3dep_vertical_realization.py)",
           "ngs_data_explorer": "Python urllib's default (see scripts/check_3dep_ngs_benchmarks.py, NDE_CLIENT_NOTE)",
           "rasters": "GDAL /vsicurl"}


def _request(url: str, method: str = "GET", attempts: int = 4):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, attempts + 1):
        try:
            return urllib.request.urlopen(req, context=_ssl(), timeout=120)
        except OSError:
            if attempt == attempts:
                raise
            time.sleep(3 * 2 ** (attempt - 1))
    raise AssertionError("unreachable")


def _head(url: str) -> dict:
    with _request(url, method="HEAD") as r:
        return {"etag": (r.headers.get("ETag") or "").strip('"') or None, "last_modified": r.headers.get("Last-Modified"),
                "content_length": int(r.headers.get("Content-Length") or 0) or None}


def _download(url: str) -> tuple[bytes, dict]:
    with _request(url) as r:
        body = r.read()
        return body, {"url": url, "etag": (r.headers.get("ETag") or "").strip('"') or None,
                      "last_modified": r.headers.get("Last-Modified"), "bytes": len(body),
                      "sha256": hashlib.sha256(body).hexdigest()}


def bilinear_weights(row: float, col: float) -> tuple[int, int, float, float]:
    """Top-left cell (r0, c0) of the 2 x 2 cell centres around fractional (row, col), and the fractions inside."""
    r0, c0 = math.floor(row - 0.5), math.floor(col - 0.5)
    return r0, c0, row - 0.5 - r0, col - 0.5 - c0


def _pixel_and_bilinear(src, x: float, y: float) -> tuple[float | None, float | None]:
    """The value of the pixel containing (x, y) and the bilinear value at (x, y), in the raster's own CRS.

    Fractional pixel positions come from the inverse transform. This script keeps its own sampler because
    it needs the containing pixel as well as the bilinear value. When it was written, ``sample_raster`` in
    ``check_3dep_vertical_realization`` took the position from ``DatasetReader.index(op=float)``, which
    casts it to int (rasterio 1.4.4, 1.5.0 and 1.5.2 checked); it now uses the inverse transform too.
    """
    from rasterio.windows import Window

    b = src.bounds
    if not (b.left <= x < b.right and b.bottom < y <= b.top):
        return None, None
    a, bb, c, d, e, f = tuple(src.transform)[:6]
    det = a * e - bb * d
    col, row = (e * (x - c) - bb * (y - f)) / det, (a * (y - f) - d * (x - c)) / det

    def read(r, c, h, w):
        a = src.read(1, window=Window(c, r, w, h), boundless=True, fill_value=np.nan).astype("float64")
        if src.nodata is not None:
            a[a == src.nodata] = np.nan
        a[a < -1e30] = np.nan
        return a

    v = float(read(math.floor(row), math.floor(col), 1, 1)[0, 0])
    r0, c0, fr, fc = bilinear_weights(row, col)
    w = read(r0, c0, 2, 2)
    bl = float(w[0, 0] * (1 - fr) * (1 - fc) + w[0, 1] * (1 - fr) * fc + w[1, 0] * fr * (1 - fc) + w[1, 1] * fr * fc)
    return (v if math.isfinite(v) else None), (bl if math.isfinite(bl) else None)


def _sample_tiles(urls: Sequence[str], x: float, y: float) -> dict:
    import rasterio
    from pyproj import Transformer

    px, bl, used = [], [], []
    for u in urls:
        with rasterio.open("/vsicurl/" + u) as src:
            xx, yy = Transformer.from_crs(SOURCE_CRS, src.crs, always_xy=True).transform(x, y)
            p, b = _pixel_and_bilinear(src, xx, yy)
            if p is not None:
                px.append(p)
                used.append(u)
            if b is not None:
                bl.append(b)
    return {"pixel_m": None if not px else round(float(np.median(px)), 3),
            "bilinear_m": None if not bl else round(float(np.median(bl)), 3), "tiles": used}


def tile_lookups(lon: float, lat: float, repeats: int = LOOKUP_REPEATS) -> tuple[list[str], list[str], list[str], list]:
    """2016 OPR, 2018 and D24 tiles at (lon, lat): the union of ``repeats`` TNM API answers.

    The API at times answers with fewer items than it holds (a run of 2026-12-15 lost three
    checkpoints' tiles that way), so each lookup is asked ``repeats`` times. Each answer's size is
    returned so the receipt can show where they differed.
    """
    d = 0.0003
    opr, u18, u24, sizes = set(), set(), set(), []
    for _ in range(repeats):
        o = [it["downloadURL"] for it in _opr_2016(lon - d, lat - d, lon + d, lat + d)]
        a, b = _tnm_tiles(lon, lat)
        opr.update(o), u18.update(a), u24.update(b)
        sizes.append([len(o), len(a), len(b)])
    return sorted(opr), sorted(u18), sorted(u24), sizes


def sample_point(p: Mapping, geoids: Mapping) -> dict:
    from pyproj import Transformer

    x, y = p["easting_m"], p["northing_m"]
    lon, lat = Transformer.from_crs(SOURCE_CRS, "EPSG:6318", always_xy=True).transform(x, y)
    opr, u18, u24, sizes = tile_lookups(lon, lat)
    s16 = _sample_tiles(opr, x, y)
    s18, s24 = _sample_tiles(u18, x, y), _sample_tiles(u24, x, y)
    n12 = float(geoid_at(geoids["GEOID12B"], np.array([lon]), np.array([lat]))[0])
    n18 = float(geoid_at(geoids["GEOID18"], np.array([lon]), np.array([lat]))[0])
    tile = tile_id(s16["tiles"][0]) if s16["tiles"] else None
    return {**p, "lon": round(lon, 6), "lat": round(lat, 6), "tile_2016": tile,
            "dem_2016_pixel_m": s16["pixel_m"], "dem_2016_bilinear_m": s16["bilinear_m"],
            "dem_2018_pixel_m": s18["pixel_m"], "dem_2018_bilinear_m": s18["bilinear_m"],
            "dem_d24_pixel_m": s24["pixel_m"], "dem_d24_bilinear_m": s24["bilinear_m"],
            "geoid18_minus_geoid12b_m": round(n18 - n12, 4), "lookup_sizes": sizes,
            "rasters": sorted(set(s16["tiles"] + s18["tiles"] + s24["tiles"]))}


def fetch(args) -> int:
    _gdal_env()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    files = {}

    blob, files["checkpoints_xlsx"] = _download(CHECKPOINTS_XLSX)
    points = checkpoint_rows(xlsx_rows(blob))
    blob, files["gcp_xlsx"] = _download(GCP_XLSX)
    gcp = gcp_rows(xlsx_rows(blob))
    blob, files["interim_dbf"] = _download(INTERIM_DBF)
    interim = dbf_records(blob)
    blob, files["interim_prj"] = _download(INTERIM_PRJ)
    interim_prj = blob.decode("latin-1")
    vendor = {}
    for k, u in VENDOR_XML.items():
        blob, files[f"{k}_xml"] = _download(u)
        vendor[k] = fgdc_facts(blob.decode("utf-8", "replace"))
    for k, u in (("checkpoint_report", CHECKPOINT_REPORT), ("project_report", REPORT_2016)):
        files[k] = {"url": u, **_head(u)}

    cors = {}
    for s in CORS_HEIGHTS_2016:
        url = CORS_COORD.format(station=s.lower())
        blob, meta = _download(url)
        cors[s] = {**cors_arp_height(blob.decode("latin-1")), "url": url, "sha256": meta["sha256"]}

    monuments = []
    from pyproj import Transformer
    to_ll = Transformer.from_crs(SOURCE_CRS, "EPSG:6318", always_xy=True)
    for row in MONUMENTS:
        m = dict(zip(MONUMENT_COLUMNS, row))
        lon, lat = to_ll.transform(m["easting_m"], m["northing_m"])
        d = 0.0015
        meta, recs = query_box(m["pid"], [lon - d, lat - d, lon + d, lat + d])
        hit = [parse_mark(r) for r in recs if str(r.get("pid", "")).strip() == m["pid"]]
        monuments.append({**m, "lon": round(lon, 6), "lat": round(lat, 6), "nde_url": meta["url"],
                          "nde_sha256": meta["sha256"], "nde": hit[0] if hit else None})

    geoids = load_geoids()
    import rasterio
    with rasterio.open("/vsicurl/" + GEOID09) as src:
        z = src.read(1).astype("float64")
        if src.nodata is not None:
            z[z == src.nodata] = np.nan
        geoids["GEOID09"] = (z, tuple(src.transform)[:6])
    for s in cors:
        x, y = CORS_2016[s]
        lon, lat = to_ll.transform(x, y)
        cors[s]["geoid_m"] = {k: round(float(geoid_at(geoids[k], np.array([lon]), np.array([lat]))[0]), 4)
                              for k in ("GEOID12B", "GEOID09", "GEOID18")}
    for m in monuments:
        m["geoid12b_m"] = round(float(geoid_at(geoids["GEOID12B"], np.array([m["lon"]]), np.array([m["lat"]]))[0]), 4)

    t0 = time.time()
    with ThreadPoolExecutor(args.workers) as pool:
        sampled = list(pool.map(lambda p: sample_point(p, geoids), points))
    rasters = sorted({u for p in sampled for u in p["rasters"]})
    with ThreadPoolExecutor(args.workers) as pool:
        heads = list(pool.map(_head, rasters))

    cache = {"retrieved": date.today().isoformat(), "user_agent": USER_AGENT, "files": files,
             "geoid_grids": {**GEOID_GRIDS, "GEOID09": GEOID09}, "points": sampled, "gcp": gcp,
             "interim": interim, "interim_prj": interim_prj, "vendor_xml": vendor, "cors": cors,
             "monuments": monuments, "rasters": [{"url": u, **h} for u, h in zip(rasters, heads)]}
    (WORK_DIR / "cache.json").write_text(json.dumps(cache, indent=1) + "\n")
    print(f"{len(sampled)} checkpoints sampled in {time.time() - t0:.0f} s; {len(rasters)} rasters; "
          f"cache {(WORK_DIR / 'cache.json').relative_to(REPO_ROOT)}")
    for k in ("2016", "2018", "d24"):
        print(f"no {k} value at: {[p['id'] for p in sampled if p[f'dem_{k}_pixel_m'] is None]}")
    print(f"TNM answers differed at: {[p['id'] for p in sampled if any(s != p['lookup_sizes'][0] for s in p['lookup_sizes'])]}")
    return 0


# -- analyze ---------------------------------------------------------------------------------------------

def _table(path: Path, key: str) -> list[dict]:
    t = json.loads(path.read_text())
    return [dict(zip(t["columns"], r)) for r in t[key]]


def tile_groups() -> dict[str, dict]:
    """Per 2016 tile: its campaign (from the tile's dominant day) and flight block (most kept points), from D."""
    out: dict[str, dict] = {}
    for t in _table(D_RECEIPT / "tiles.json", "tiles"):
        day = dominant_day(t["point_days"])
        out[t["tile"]] = {"campaign": None if day is None else campaign_of(date.fromisoformat(day)), "block": None}
    kept: dict[str, dict[str, int]] = {}
    for s in _table(D_RECEIPT / "segments.json", "segments"):
        b = kept.setdefault(s["tile"], {})
        k = source_id_block(s["source_id"])
        b[k] = b.get(k, 0) + int(s["kept"] or 0)
    for t, b in kept.items():
        out.setdefault(t, {"campaign": None})["block"] = max(sorted(b), key=lambda k: b[k])
    return out


def errors(p: Mapping) -> dict:
    """e16, e18 and e24 (each DEM minus the checkpoint, on GEOID12B) by pixel and bilinear sampling."""
    cp, dn = p["elev_m"], p["geoid18_minus_geoid12b_m"]
    out = {}
    for s in ("pixel", "bilinear"):
        d16, d18, d24 = p[f"dem_2016_{s}_m"], p[f"dem_2018_{s}_m"], p[f"dem_d24_{s}_m"]
        out[f"e16_{s}_m"] = None if d16 is None else round(d16 - cp, 3)
        out[f"e18_{s}_m"] = None if d18 is None else round(d18 - cp, 3)
        out[f"e24_{s}_m"] = None if d24 is None else round(d24 + dn - cp, 3)
    return out


def shape_test(rows: Sequence[Mapping], value: str) -> dict:
    """omega2 of ``value`` by each candidate grouping against a smooth surface, on the rows every grouping covers."""
    keys = ("cors", "height_band", "campaign", "block")
    use = [r for r in rows if r.get(value) is not None and all(r.get(k) is not None for k in keys)]
    keep = robust_keep([r[value] for r in use])
    left_out = int((~keep).sum())
    use = [r for r, k in zip(use, keep) if k]
    if len(use) < 10:
        return {"n": len(use), "verdict": "not tested"}
    v = [r[value] for r in use]
    omega = {k: (None if (w := omega_squared(v, [r[k] for r in use])) is None else round(w, 3)) for k in keys}
    levels = {k: len({r[k] for r in use}) for k in keys}
    surf = surface_fit([r["x_m"] for r in use], [r["y_m"] for r in use], v)
    resid = surf.pop("residuals") if surf else None
    beyond = None if resid is None else {k: (None if (w := omega_squared(resid, [r[k] for r in use])) is None else round(w, 3))
                                         for k in keys}
    best = max((k for k in keys if omega[k] is not None), key=lambda k: omega[k], default=None)
    return {"n": len(use), "left_out": left_out, "omega2": omega, "levels": levels, "surface": surf,
            "best": best, "verdict": shape_verdict(omega.get(best) if best else None, surf["adj_r2"] if surf else None),
            "omega2_of_surface_residuals": beyond}


def _med_diff(rows, value, test) -> dict | None:
    a = [r[value] for r in rows if r.get(value) is not None and not test(r)]
    b = [r[value] for r in rows if r.get(value) is not None and test(r)]
    return bootstrap_median_diff(a, b)


def analyze(args) -> int:
    cache = json.loads((WORK_DIR / "cache.json").read_text())
    e_tiles = {t["tile"]: t for t in _table(E_RECEIPT / "tiles.json", "tiles")}
    groups = tile_groups()
    interim = {r.get("Point_ID") or r.get("POINT_ID"): r for r in cache["interim"]}
    reobs = reobservations()
    sched_reobs = set(reobs) | set(REOBSERVED_ONLY_DATED)

    rows = []
    for p in cache["points"]:
        r = {k: p[k] for k in ("id", "type", "easting_m", "northing_m", "elev_m", "lon", "lat", "tile_2016",
                               "dem_2016_pixel_m", "dem_2016_bilinear_m", "dem_2018_pixel_m", "dem_2018_bilinear_m",
                               "dem_d24_pixel_m", "dem_d24_bilinear_m", "geoid18_minus_geoid12b_m")}
        r.update(errors(p))
        t = r["tile_2016"]
        e = e_tiles.get(t)
        g = groups.get(t, {})
        cors, km = nearest_cors(r["easting_m"], r["northing_m"])
        r.update({"x_m": r["easting_m"], "y_m": r["northing_m"], "cors": cors, "cors_km": round(km, 1),
                  "height_band": height_band(r["elev_m"]), "campaign": g.get("campaign"), "block": g.get("block"),
                  "tile_2016_minus_2018_m": None if e is None else e["lidar2016_minus_2018_m"],
                  "edge_m": None if t is None or (ed := edge_distance(t, r["easting_m"], r["northing_m"])) is None else round(ed, 1),
                  "interim": r["id"] in interim, "reobserved": r["id"] in sched_reobs,
                  "in_table5": r["type"] == "VVA" or r["id"] in table5_nva([r["id"]])})
        rows.append(r)
    rows.sort(key=lambda r: (r["type"], int(r["id"][4:])))
    ids = [r["id"] for r in rows]
    by_id = {r["id"]: r for r in rows}

    # G0 -- Dewberry's DEM NVA test, reproduced.
    g0_ids = table5_nva(ids)
    g0_pixel = summarize(by_id[i]["e16_pixel_m"] for i in g0_ids)
    g0 = {"points": len(g0_ids), "pixel": g0_pixel, "bilinear": summarize(by_id[i]["e16_bilinear_m"] for i in g0_ids),
          "report": REPORT_FIGURES["dem_nva"], "gate": gate(g0_pixel),
          "vva_pixel": summarize(r["e16_pixel_m"] for r in rows if r["type"] == "VVA"), "vva_report": REPORT_FIGURES["dem_vva"]}
    control: dict = {"generated": cache["retrieved"], "vector": "F", "g0": g0}

    if g0["gate"]["passed"]:
        nva = [by_id[i] for i in g0_ids]
        # F1 -- whose error is in the tile pattern, seen at 2016-epoch checkpoints.
        f1_rows = [r for r in nva if r["tile_2016_minus_2018_m"] is not None and r["e16_pixel_m"] is not None
                   and r["e18_pixel_m"] is not None]
        tile = [r["tile_2016_minus_2018_m"] for r in f1_rows]
        own = spearman_ci([r["e16_pixel_m"] for r in f1_rows], tile)
        other = spearman_ci([-r["e18_pixel_m"] for r in f1_rows], tile)
        control["f1"] = {"rule": F1_RULE, "points": len(f1_rows), "e16_vs_tile": own, "minus_e18_vs_tile": other,
                         "verdict": f1_verdict(own, other),
                         "bilinear": {"e16_vs_tile": spearman_ci([r["e16_bilinear_m"] for r in f1_rows if r["e16_bilinear_m"] is not None],
                                                                 [r["tile_2016_minus_2018_m"] for r in f1_rows if r["e16_bilinear_m"] is not None])}}
        # F2 -- does the island-wide 2016 - 2018 offset close at the checkpoints?
        target = round(float(np.median([t["lidar2016_minus_2018_m"] for t in e_tiles.values()
                                        if t["lidar2016_minus_2018_m"] is not None])), 3)
        both = [r for r in nva if r["e16_pixel_m"] is not None and r["e18_pixel_m"] is not None]
        m16 = bootstrap_median([r["e16_pixel_m"] for r in both])
        m18 = bootstrap_median([r["e18_pixel_m"] for r in both])
        m24 = bootstrap_median([r["e24_pixel_m"] for r in both if r["e24_pixel_m"] is not None])
        gap = round(m16["median_m"] - m18["median_m"], 3)
        control["f2"] = {"rule": {**F2_RULE, "target_m": target, "target": "median 2016 - 2018 of the 2026-12-15 tiles"},
                         "points": len(both), "e16": m16, "e18": m18, "e24_on_geoid12b": m24,
                         "median_e16_minus_median_e18_m": gap,
                         "paired_median_2016_minus_2018_m": bootstrap_median([r["e16_pixel_m"] - r["e18_pixel_m"] for r in both]),
                         "closes": abs(gap - target) <= F2_RULE["tolerance_m"],
                         "share_of_offset_from_2016": None if target == 0 else round(m16["median_m"] / target, 3)}
        # F3 -- the shape of 2016's error: blocks or a smooth field, at checkpoints and over the tiles.
        tile_rows = []
        for t, e in e_tiles.items():
            g = groups.get(t, {})
            cors, _ = nearest_cors(e["x_m"], e["y_m"])
            tile_rows.append({"x_m": e["x_m"], "y_m": e["y_m"], "v": e["lidar2016_minus_2018_m"], "cors": cors,
                              "height_band": height_band(e["z2018_m"]), "campaign": g.get("campaign"), "block": g.get("block")})
        control["f3"] = {"rule": {**SHAPE_RULE, "height_edges_m": HEIGHT_EDGES_M,
                                  "groupings": {"cors": "nearest of the 10 base stations (identity)",
                                                "height_band": "terrain height band (checkpoint elevation; tile 2018 median)",
                                                "campaign": "2016 campaign of the tile's dominant day (2026-12-13 receipt)",
                                                "block": "PointSourceId thousand-block with the most kept points in the tile"},
                                  "surface": "plane + quadratic in x and y; adjusted R2 (chance-corrected, like omega2)"},
                         "checkpoints_e16": shape_test(nva, "e16_pixel_m"), "tiles_2016_minus_2018": shape_test(tile_rows, "v")}
    else:
        control["stopped"] = "G0 failed: F1-F3 not reported"

    # F4 -- LEG's internal check against Dewberry's.
    control["f4"] = {"figures": {k: REPORT_FIGURES[k] for k in ("leg_internal_check", "swath_nva", "classified_nva", "dem_nva")},
                     **leg_readings()}
    # F5 -- the checkpoints' own realization of PRVD02, at the 13 NGS monuments.
    mons = []
    for m in cache["monuments"]:
        nde = m["nde"] or {}
        lev = nde.get("orthometric_height_m") if nde.get("vertical_datum") == "PRVD02" and nde.get("vertical_source") == "ADJUSTED" else None
        h = nde.get("ellipsoid_height_m")
        mons.append({k: m[k] for k in MONUMENT_COLUMNS} | {
            "nde_vertical": [nde.get("vertical_datum"), nde.get("vertical_source"), nde.get("vertical_order")],
            "setting": nde.get("setting"), "stability": nde.get("stability"), "condition": nde.get("condition"),
            "last_recovered": nde.get("last_recovered"), "leveled_prvd02_m": lev, "ellipsoid_height_m": h,
            "vrs_minus_leveled_m": None if lev is None else round(m["observed_m"] - lev, 3),
            "vrs_ellipsoid_minus_ngs_m": None if h is None else round(m["observed_m"] + m["geoid12b_m"] - h, 3),
            "geoid12b_misfit_m": None if (lev is None or h is None) else round(lev - (h - m["geoid12b_m"]), 3)})
    rep = [m["reported_dz_m"] for m in mons if m["reported_dz_m"] is not None]
    lev = [m["vrs_minus_leveled_m"] for m in mons if m["vrs_minus_leveled_m"] is not None]
    ell = [m["vrs_ellipsoid_minus_ngs_m"] for m in mons if m["vrs_ellipsoid_minus_ngs_m"] is not None]
    mis = [m["geoid12b_misfit_m"] for m in mons if m["geoid12b_misfit_m"] is not None]
    control["f5"] = {"monuments": mons, "as_reported": summarize(rep), "all_leveled_prvd02": summarize(lev),
                     "all_leveled_median": bootstrap_median(lev), "ellipsoidal": summarize(ell),
                     "geoid12b_misfit_at_leveled_marks": summarize(mis),
                     "reported_na_but_leveled": [m["name"] for m in mons if m["reported_dz_m"] is None and m["leveled_prvd02_m"] is not None]}
    # F6 -- the calibration points: what their metadata can and cannot say.
    vx = cache["vendor_xml"]
    bb = vx["calibration_points"]["bbox"]
    outside = [r["id"] for r in rows if not (bb["west"] <= r["lon"] <= bb["east"] and bb["south"] <= r["lat"] <= bb["north"])]
    control["f6"] = {"calibration_points": vx["calibration_points"], "survey_checkpoints": vx["survey_checkpoints"],
                     "bbox_identical": vx["calibration_points"]["bbox"] == vx["survey_checkpoints"]["bbox"],
                     "checkpoints_outside_bbox": len(outside), "checkpoints": len(rows),
                     "project_lineage_adjustment": vx["project"]["adjustment_sentences"],
                     "points_public": False}
    # F7 -- the base stations (descriptive; added after the table was first read on 2026-12-15).
    base = []
    for s, (h, hh) in CORS_HEIGHTS_2016.items():
        c = cache["cors"][s]
        base.append({"station": s, "table_ellipsoid_m": h, "table_orthometric_m": hh,
                     "ngs_arp_ellipsoid_m": c["arp_ellipsoid_height_m"], "ngs_epoch": c["epoch"], "ngs_retrieved": c["retrieved"],
                     "table_minus_ngs_m": None if c["arp_ellipsoid_height_m"] is None else round(h - c["arp_ellipsoid_height_m"], 3),
                     "table_h_minus_H_minus_geoid_m": {k: round(h - hh - n, 3) for k, n in c["geoid_m"].items()}})
    dh = [b["table_minus_ngs_m"] for b in base if b["table_minus_ngs_m"] is not None]
    control["f7"] = {"note": "descriptive: added after LEG's Table 2 was first compared with the geoid grids on 2026-12-15",
                     "stations": base, "ellipsoid_heights_agree": bool(dh) and max(abs(d) for d in dh) <= BASE_H_TOL_M,
                     "max_abs_table_minus_ngs_m": max(abs(d) for d in dh) if dh else None,
                     "orthometric_column": {k: summarize(b["table_h_minus_H_minus_geoid_m"][k] for b in base)
                                            for k in ("GEOID12B", "GEOID09", "GEOID18")}}
    # Contradiction checks.
    val = "e16_pixel_m"
    nva_all = [r for r in rows if r["type"] == "NVA"]
    t5 = [r for r in nva_all if r["in_table5"]]
    reob = reobservations()
    control["checks"] = {
        "nva_vs_vva": {"nva": summarize(r[val] for r in t5), "vva": summarize(r[val] for r in rows if r["type"] == "VVA")},
        "interim_vs_rest": {"interim_ids": len(interim), "in_workbook": sum(r["interim"] for r in rows),
                            "nva_median_diff_interim_minus_rest": _med_diff(t5, val, lambda r: r["interim"]),
                            # Is it the points or their place? The same difference of 2018's error, of the
                            # 2016 - 2018 tile median, and of e16 less that tile median.
                            "nva_median_diff_interim_minus_rest_e18": _med_diff(t5, "e18_pixel_m", lambda r: r["interim"]),
                            "nva_median_diff_interim_minus_rest_tile": _med_diff(t5, "tile_2016_minus_2018_m", lambda r: r["interim"]),
                            "nva_median_diff_interim_minus_rest_e16_less_tile": _med_diff(
                                [{**r, "d": None if None in (r[val], r["tile_2016_minus_2018_m"]) else r[val] - r["tile_2016_minus_2018_m"]}
                                 for r in t5], "d", lambda r: r["interim"]),
                            "nva_campaigns": {name: {str(c): sum(1 for r in t5 if r["interim"] == k and r["campaign"] == c)
                                                     for c in sorted({r["campaign"] for r in t5}, key=str)}
                                              for name, k in (("interim", True), ("rest", False))},
                            "interim_prj_vertical": re.findall(r'VERTCS\["([^"]+)"', cache["interim_prj"]),
                            "elevation_mismatches": [i for i, rec in interim.items() if i in by_id
                                                     and abs((rec.get("Elev_m") or 0.0) - by_id[i]["elev_m"]) > 0.0005]},
        "reobserved_vs_single": {"reobserved": sum(r["reobserved"] for r in rows),
                                 "nva_median_diff_reobserved_minus_single": _med_diff(t5, val, lambda r: r["reobserved"]),
                                 "reobservation_vertical_m": summarize(reob.values()),
                                 "same_visit_reobservations": len(SAME_VISIT)},
        "tile_seam": {"edge_m": EDGE_M, "nva_median_diff_seam_minus_inner": _med_diff(t5, val, lambda r: at_seam(r["edge_m"])),
                      "points_at_seam": sum(at_seam(r["edge_m"]) for r in t5)},
        "pixel_vs_bilinear": summarize((r["e16_pixel_m"] - r["e16_bilinear_m"]) for r in t5
                                       if r["e16_pixel_m"] is not None and r["e16_bilinear_m"] is not None),
        "not_in_table5": {i: {"e16_pixel_m": by_id[i]["e16_pixel_m"], "e18_pixel_m": by_id[i]["e18_pixel_m"]}
                          for i in REPORT_FIGURES["table5"]["nva_not_listed"] if i in by_id},
        "no_2016_tile": [{"id": r["id"], "in_table5": r["in_table5"], "e18_pixel_m": r["e18_pixel_m"]}
                         for r in rows if r["tile_2016"] is None],
        "missing_dem_values": {k: [r["id"] for r in rows if r[f"dem_{k}_pixel_m"] is None] for k in ("2016", "2018", "d24")},
        "tile_lookups": {"repeats": LOOKUP_REPEATS, "answers": "2016 OPR, 2018 1 m, D24 1 m: tiles found per TNM API answer",
                         "points_where_answers_differed": {p["id"]: p["lookup_sizes"] for p in cache["points"]
                                                           if any(s != p["lookup_sizes"][0] for s in p["lookup_sizes"])}},
        "counts": {"stated": STATED_CHECKPOINTS, "listed": LISTED_CHECKPOINTS, "workbook": len(rows),
                   "numbering_gaps": list(NUMBERING_GAPS), "schedule_rows": SCHEDULE_ROWS,
                   "survey_checkpoints_xml": vx["survey_checkpoints"]["counts"],
                   "zero_padded_workbook_ids": sum(p.get("workbook_id", p["id"]) != p["id"] for p in cache["points"])},
        "schedule": {"year_slips": list(SCHEDULE_YEAR_SLIPS), "survey_days": list(SURVEY_DAYS)},
        "gcp_workbook_is_cors_only": sorted(g["name"] for g in cache["gcp"]) == sorted(CORS_2016),
    }
    control["records"] = {"search_date": SEARCH_DATE, "search_log": list(SEARCH_LOG),
                          "not_public": ["Appendix B, Ground Control Survey Report (project report p61)",
                                         "the 82 calibration points (coordinates, heights)",
                                         "LEG's 837 static/kinematic GPS check points and their lidar residuals",
                                         "LEG's final acquisition/calibration report (mean and block adjustments, boundaries of the three height areas)",
                                         "the base station used for each mission"]}

    out = REPO_ROOT / "evidence" / "dem_sources" / f"lidar_2016_control_{cache['retrieved']}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "control.json").write_text(json.dumps(control, indent=1) + "\n")
    (out / "checkpoints.json").write_text(json.dumps({"columns": list(CHECKPOINT_COLUMNS),
                                                      "points": [[r[c] for c in CHECKPOINT_COLUMNS] for r in rows]}) + "\n")
    (out / "provenance.json").write_text(json.dumps({
        "retrieved": cache["retrieved"], "clients": CLIENTS, "files": cache["files"],
        "project_report_etag_expected": REPORT_2016_ETAG, "geoid_grids": cache["geoid_grids"],
        "cors": {s: {k: c[k] for k in ("url", "sha256")} for s, c in cache["cors"].items()},
        "monuments": {m["pid"]: {"url": m["nde_url"], "sha256": m["nde_sha256"]} for m in cache["monuments"]},
        "e_receipt": str(E_RECEIPT.relative_to(REPO_ROOT)), "d_receipt": str(D_RECEIPT.relative_to(REPO_ROOT)),
        "rasters": cache["rasters"]}, indent=1) + "\n")
    print(f"G0 {'passed' if g0['gate']['passed'] else 'FAILED'}: {json.dumps(g0['pixel'])}")
    for k in ("f1", "f2"):
        if k in control:
            print(k, json.dumps({kk: vv for kk, vv in control[k].items() if kk in ("verdict", "closes", "median_e16_minus_median_e18_m")}))
    if "f3" in control:
        print("f3", control["f3"]["checkpoints_e16"]["verdict"], control["f3"]["tiles_2016_minus_2018"]["verdict"])
    print(f"receipt: {out.relative_to(REPO_ROOT)}")
    return 0


CHECKPOINT_COLUMNS = ("id", "type", "easting_m", "northing_m", "elev_m", "lon", "lat", "tile_2016",
                      "dem_2016_pixel_m", "dem_2016_bilinear_m", "dem_2018_pixel_m", "dem_2018_bilinear_m",
                      "dem_d24_pixel_m", "dem_d24_bilinear_m", "geoid18_minus_geoid12b_m",
                      "e16_pixel_m", "e16_bilinear_m", "e18_pixel_m", "e18_bilinear_m", "e24_pixel_m", "e24_bilinear_m",
                      "cors", "cors_km", "height_band", "campaign", "block", "tile_2016_minus_2018_m", "edge_m",
                      "interim", "reobserved", "in_table5")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download the records and sample the three DEMs at the 213 checkpoints")
    f.add_argument("--workers", type=int, default=6)
    sub.add_parser("analyze", help="write the receipt from the cache")
    args = p.parse_args(argv)
    return {"fetch": fetch, "analyze": analyze}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
