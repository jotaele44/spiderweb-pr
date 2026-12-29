#!/usr/bin/env python3
"""Rebuild the ground and rock-layer grids of the Arecibo Observatory reconstruction.

Reads public USGS data and rewrites only the numbers under ``land`` in
``server/frontend/src/spatial/reconstruction/sites/arecibo-observatory.json``;
everything else in that file is written by hand.

    python3 tools/build_reconstruction_land.py            # rebuild the file
    python3 tools/build_reconstruction_land.py --check     # report differences only

Places without such a history need no tool of their own: see "Landforms" in
docs/MODEL_BUILDER.md, whose code this shares.

Needs numpy, scipy, rasterio, Pillow and poppler's ``pdftoppm``.

What is measured, mapped and assumed:

* Ground: USGS 3DEP elevation. It postdates the telescope, so it shows the bowl
  shaped for the dish and not the untouched sinkhole. Inside the outline of the
  dish it is lowered to ``DISH_CLEARANCE_M`` below it where the 12.5 m grid is too
  coarse for the steep rim and would poke through; the run prints by how much.
* Rock at the surface: read by colour from the printed USGS geologic maps I-525
  (Bayaney, 1968) and I-480 (Utuado, 1967). Their datum is shifted to NAD83 by
  the difference USGS publishes for a well on the site, and then by the
  ``MAP_FIT_M`` that makes the Cibao/Lares contact most nearly a plane.
* Cibao/Lares contact: the smoothest surface that leaves every mapped rock unit
  where the maps put it.
* Below the lowest exposures there is no published evidence: the 1961 well has no
  published rock log. The depths are estimates that follow cross-section
  A-A' of map I-480, about 3 km to the east: old volcanic hills buried under the
  limestone, with flanks of about ``FLANK_SLOPE``, and Lares Limestone at most
  ``LARES_MAX_M`` thick.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import binary_erosion, gaussian_filter, uniform_filter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from model_builder.land import (  # noqa: E402
    classify,
    drop_small_patches,
    dump,
    fetch_ground,
    on_sheet,
    read_map,
)

SITE = (
    ROOT
    / "server/frontend/src/spatial/reconstruction/sites/arecibo-observatory.json"
)
BOUNDS = (-66.7605, 18.3345, -66.7453, 18.3525)  # west, south, east, north (NAD83)
COLUMNS, ROWS = 129, 161  # about 12.5 m apart
FINE = 5  # map cells per grid cell, each way

# USGS-182056066451300 is at 18 20 56 N, 66 45 13 W (NAD27) and
# 18.3468946, -66.7532308 (NAD83).
NAD27_TO_NAD83 = (66.7536111 - 66.7532308, 18.3468946 - 18.3488889)
MAP_FIT_M = (-18.0, 2.0)
M_PER_DEG = (105_650.0, 110_690.0)
DISH_CLEARANCE_M = 0.5
DISH_MARGIN_M = 13

LARES, CIBAO, VOLCANIC = 0, 1, 2
# Per map: PDF, west edge, corner pixels (NW, NE, SW, SE) at 200 dpi, unit colours.
MAPS = (
    (
        "https://pubs.usgs.gov/imap/0525/plate-1.pdf",
        -66.875,
        ((1092.6, 221.0), (6285.8, 206.0), (1095.9, 5666.5), (6288.5, 5655.4)),
        ((255, 153, 111), (159, 201, 111), (255, 255, 123)),
    ),
    (
        "https://pubs.usgs.gov/imap/0480/plate-1.pdf",
        -66.75,
        ((2007.0, 235.3), (7188.5, 228.4), (2005.6, 5670.3), (7190.3, 5666.7)),
        ((249, 177, 135), (171, 213, 129), (255, 255, 141)),
    ),
)
MAP_NORTH, MAP_SPAN = 18.375, 0.125

FLANK_SLOPE = 0.6
LARES_MAX_M = 180.0
FLOOR_M = 0.0


def fetch_units() -> np.ndarray:
    """Mapped rock unit at the grid points, south row first."""
    west, south, east, north = BOUNDS
    columns, rows = (COLUMNS - 1) * FINE + 1, (ROWS - 1) * FINE + 1
    lon, lat = np.meshgrid(
        np.linspace(west, east, columns), np.linspace(south, north, rows)
    )
    lon = lon - NAD27_TO_NAD83[0] - MAP_FIT_M[0] / M_PER_DEG[0]
    lat = lat - NAD27_TO_NAD83[1] - MAP_FIT_M[1] / M_PER_DEG[1]
    units = np.full(lon.shape, -1)
    for url, map_west, corners, colours in MAPS:
        u, v = (lon - map_west) / MAP_SPAN, (MAP_NORTH - lat) / MAP_SPAN
        on_map = (u >= 0) & (u <= 1)
        u, v = u[on_map], v[on_map]
        x, y = on_sheet(corners, u, v)
        pixels = read_map(url)[y.round().astype(int), x.round().astype(int)]
        units[on_map] = classify(pixels, colours)
    votes = np.stack(
        [
            uniform_filter((units == unit).astype(float), 9)
            for unit in (LARES, CIBAO, VOLCANIC)
        ]
    )
    cell = (
        (east - west)
        * M_PER_DEG[0]
        / (columns - 1)
        * (north - south)
        * M_PER_DEG[1]
        / (rows - 1)
    )
    return drop_small_patches(votes.argmax(0), cell, 3)[::FINE, ::FINE]


def positions_m() -> tuple[np.ndarray, np.ndarray]:
    west, south, east, north = BOUNDS
    return np.meshgrid(
        np.linspace(0, (east - west) * M_PER_DEG[0], COLUMNS),
        np.linspace(0, (north - south) * M_PER_DEG[1], ROWS),
    )


def contact_surface(ground: np.ndarray, units: np.ndarray) -> np.ndarray:
    """Altitude of the Cibao/Lares contact, also where erosion has removed it."""
    x, y = (axis[: ground.shape[0], : ground.shape[1]] for axis in positions_m())
    edge = np.zeros(ground.shape, bool)
    edge[:, 1:] |= (units[:, 1:] + units[:, :-1] == LARES + CIBAO) & (
        units[:, 1:] != units[:, :-1]
    )
    edge[1:] |= (units[1:] + units[:-1] == LARES + CIBAO) & (units[1:] != units[:-1])
    # lares/cibao only: 0 + 1; volcanic (2) never sums to 1.
    basis = np.c_[x[edge], y[edge], np.ones(edge.sum())]
    fit, *_ = np.linalg.lstsq(basis, ground[edge], rcond=None)
    plane = fit[0] * x + fit[1] * y + fit[2]
    surface = plane.copy()
    for _ in range(600):
        surface = plane + gaussian_filter(surface - plane, 2.0, mode="nearest")
        surface = np.where(
            units == CIBAO, np.minimum(surface, ground - 1), np.maximum(surface, ground)
        )
    return surface


def layer_bases(ground: np.ndarray, units: np.ndarray) -> dict[str, np.ndarray]:
    """Base altitude of each layer above the volcanic rock, top to bottom."""
    x, y = (axis[: ground.shape[0], : ground.shape[1]] for axis in positions_m())
    contact = contact_surface(ground, units)

    volcanic = units == VOLCANIC
    outline = volcanic & ~binary_erosion(volcanic)
    flank = np.full(ground.shape, -np.inf)
    for px, py, altitude in zip(x[outline], y[outline], ground[outline], strict=True):
        flank = np.maximum(flank, altitude - FLANK_SLOPE * np.hypot(x - px, y - py))
    top_of_volcanic = np.where(volcanic, ground, np.minimum(flank, ground - 1))
    top_of_volcanic = np.maximum(top_of_volcanic, FLOOR_M)

    cibao = np.minimum(contact, ground)
    cibao = np.maximum(cibao, top_of_volcanic)
    lares = np.clip(contact - LARES_MAX_M, top_of_volcanic, cibao)
    return {"cibao": cibao, "lares": lares, "unknown": top_of_volcanic}


def clear_dish(ground: np.ndarray, site: dict) -> np.ndarray:
    """The ground, lowered where it would stick up through the dish."""
    parts = (
        part
        for item in site["structures"]
        for state in item["states"]
        for part in state["parts"]
    )
    dish = next(part for part in parts if part.get("shape") == "dish")
    lng, lat = np.meshgrid(
        np.linspace(BOUNDS[0], BOUNDS[2], COLUMNS),
        np.linspace(BOUNDS[1], BOUNDS[3], ROWS),
    )
    square = ((lng - dish["center"][0]) * M_PER_DEG[0]) ** 2 + (
        (lat - dish["center"][1]) * M_PER_DEG[1]
    ) ** 2
    curve = dish["curvatureRadiusM"]
    # One grid step past the rim too: the slope to the last cleared point starts there.
    inside = square <= (dish["radiusM"] + DISH_MARGIN_M) ** 2
    surface = dish["lowestM"] + curve - np.sqrt(np.maximum(curve**2 - square, 0))
    cleared = np.where(
        inside, np.minimum(ground, surface - DISH_CLEARANCE_M), ground
    ).round(1)
    print(f"under the dish: lowered by at most {(ground - cleared).max():.1f} m")
    return cleared


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="report differences and write nothing"
    )
    args = parser.parse_args()

    site = json.loads(SITE.read_text(encoding="utf-8"))
    measured = fetch_ground(BOUNDS, COLUMNS, ROWS).round(1)
    bases = layer_bases(measured, fetch_units())
    ground = clear_dish(measured, site)
    fresh = {
        "groundM": ground,
        **{key: np.minimum(base.round(1), ground) for key, base in bases.items()},
    }

    land = site["land"]
    layers = {layer["id"]: layer for layer in land["layers"]}
    worst = 0.0
    for key, grid in fresh.items():
        holder, field = (
            (land, "groundM") if key == "groundM" else (layers[key], "baseM")
        )
        old = holder.get(field) or []
        change = (
            float(np.abs(np.asarray(old) - grid.ravel()).max())
            if len(old) == grid.size
            else float("inf")
        )
        worst = max(worst, change)
        print(
            f"{key}: {grid.min():.1f} to {grid.max():.1f} m, "
            f"largest change {change:.1f} m"
        )
        holder[field] = grid.ravel().tolist()
    if args.check:
        return 1 if worst > 0.5 else 0
    site["bounds"] = list(BOUNDS)
    land["columns"], land["rows"], land["floorM"] = COLUMNS, ROWS, FLOOR_M
    SITE.write_text(dump(site, COLUMNS, ROWS), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
