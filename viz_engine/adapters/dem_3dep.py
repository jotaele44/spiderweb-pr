"""USGS 3DEP 1 arc-second seamless DEM adapter.

Two separate steps, so nothing is downloaded by accident:

* ``fetch(tiles, cache_dir)`` downloads public GeoTIFF tiles from The National Map into
  an operator-local folder and writes ``manifest.json`` (URL, SHA-256, size, dates).
  Rasters are never committed (``docs/DATA_POLICY.md``).
* ``Dem3depAdapter(cache_dir, bbox, factor).build(...)`` reads those files, checks them
  against that manifest, and writes one frozen ``raster_dem`` layer.  Offline.

Every value is a tile's own value, or with ``factor > 1`` the plain mean of a
``factor`` x ``factor`` block.  A block holding any missing cell is missing.

Vertical datum.  The tile XML says NAVD88, but its abstract adds that the reference
"will vary in other areas" than the conterminous United States, and NAVD88 is not
defined for Puerto Rico.  The lidar behind the current tiles (``PR_PuertoRicoUSVI_D24``)
is the only lidar project the tile metadata names, and it
is PRVD02 through GEOID18 according to its survey report; see that product in
``data_sources/elevation/dem_platform_catalog.yml``.  The layer is therefore PRVD02 and
carries both statements.  ``WELL_ALTITUDE_DISAGREES`` tests it against surveyed wells.

Needs ``rasterio`` and ``numpy`` (the ``server`` or ``dem`` extra).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import base
from .base import AdapterError

NAME = "usgs_3dep_1arcsec"
URL = (
    "https://prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/current/"
    "{tile}/USGS_1_{tile}.tif"
)
PUERTO_RICO_TILES = ("n18w066", "n18w067", "n18w068", "n19w066", "n19w067", "n19w068")
MANIFEST = "manifest.json"
MANIFEST_SCHEMA = "viz_dem_cache/v1"
CELLS_PER_DEGREE = 3600
NODATA = -9999
DATUM = "PRVD02"
DATUM_STATEMENTS = {
    "tile_metadata_xml": "North American Vertical Datum of 1988",
    "tile_metadata_abstract": "The vertical reference will vary in other areas.",
    "source_lidar_survey_report": "PRVD02 height - Geoid18",
    "used": DATUM,
    "reason": "NAVD88 is not defined for Puerto Rico; the source lidar project reports PRVD02",
}


def fetch(tiles: list[str], cache_dir: str | Path) -> dict[str, Any]:
    """Download *tiles* and record what was received."""
    unknown = sorted(set(tiles) - set(PUERTO_RICO_TILES))
    if unknown:
        raise AdapterError(f"unknown tile(s) {unknown}; expected {PUERTO_RICO_TILES}")
    cache = Path(cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    known: dict[str, Any] = {}
    if (cache / MANIFEST).is_file():
        known = json.loads((cache / MANIFEST).read_text(encoding="utf-8"))["tiles"]
    for tile in tiles:
        url = URL.format(tile=tile)
        path = cache / f"USGS_1_{tile}.tif"
        partial = path.with_suffix(".part")
        with urllib.request.urlopen(
            url, timeout=120
        ) as resp:  # noqa: S310 - fixed https URL
            modified = resp.headers.get("Last-Modified")
            with partial.open("wb") as fh:
                while block := resp.read(1 << 20):
                    fh.write(block)
        partial.replace(path)
        known[tile] = {
            **base.fingerprint(path),
            "url": url,
            "last_modified": modified,
            "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    doc = {"schema": MANIFEST_SCHEMA, "product": NAME, "tiles": known}
    (cache / MANIFEST).write_text(
        json.dumps(doc, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )
    return doc


class Dem3depAdapter:
    name = NAME

    def __init__(
        self, cache_dir: str | Path, *, bbox: list[float], factor: int = 1
    ) -> None:
        if factor < 1:
            raise AdapterError("factor must be 1 or more")
        self.cache = Path(cache_dir)
        self.bbox = bbox
        self.factor = factor

    def _tiles(self) -> dict[str, dict[str, Any]]:
        path = self.cache / MANIFEST
        if not path.is_file():
            raise AdapterError(f"no {MANIFEST} in {self.cache}; run fetch first")
        doc = json.loads(path.read_text(encoding="utf-8"))
        if doc.get("schema") != MANIFEST_SCHEMA:
            raise AdapterError(f"{path} must declare schema {MANIFEST_SCHEMA!r}")
        for tile, row in doc["tiles"].items():
            if base.fingerprint(self.cache / row["file"])["sha256"] != row["sha256"]:
                raise AdapterError(f"tile {tile} no longer matches its recorded sha256")
        return dict(doc["tiles"])

    def _read(self, bbox: list[float], k: int) -> tuple[Any, int, int, list[Any]]:
        """Cells of *bbox* (whole k x k blocks), their global indices, and the tiles used."""
        try:
            import numpy as np
            import rasterio
            from rasterio.windows import Window
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise AdapterError("the DEM adapter needs rasterio and numpy") from exc
        n = CELLS_PER_DEGREE
        w, s, e, north = bbox
        # whole-degree-aligned global cell indices: column from 180 W, row from 90 N
        col0, row0 = round((w + 180) * n), round((90 - north) * n)
        ncols = round((e - w) * n) // k
        nrows = round((north - s) * n) // k
        if ncols < 3 or nrows < 3:
            raise AdapterError("bbox is smaller than three DEM cells")
        grid = np.full((nrows * k, ncols * k), np.nan, dtype="float64")
        used = []
        for tile, row in sorted(self._tiles().items()):
            with rasterio.open(self.cache / row["file"]) as src:
                t = src.transform
                if src.crs.to_epsg() != 4269 or abs(t.a * n - 1) > 1e-6:
                    raise AdapterError(f"tile {tile} is not a 1 arc-second NAD83 grid")
                c = round((t.c + 180) * n) - col0
                r = round((90 - t.f) * n) - row0
                left, top = max(c, 0), max(r, 0)
                right = min(c + src.width, grid.shape[1])
                bottom = min(r + src.height, grid.shape[0])
                if right <= left or bottom <= top:
                    continue
                data = src.read(
                    1,
                    window=Window(left - c, top - r, right - left, bottom - top),
                    masked=True,
                )
                part = np.asarray(data.astype("float64").filled(np.nan))
                view = grid[top:bottom, left:right]
                view[np.isnan(view)] = part[np.isnan(view)]
                used.append({"tile": tile, **row})
        if not used or np.isnan(grid).all():
            raise AdapterError("no cached tile covers the bbox")
        return grid, col0, row0, used

    @staticmethod
    def _node_bbox(col0: int, row0: int, nrows: int, ncols: int, k: int) -> list[float]:
        """The engine puts nodes on the bbox edges, so it runs between block centres."""
        n = CELLS_PER_DEGREE
        west, north = (col0 + k / 2) / n - 180, 90 - (row0 + k / 2) / n
        return [
            round(west, 8),
            round(north - (nrows - 1) * k / n, 8),
            round(west + (ncols - 1) * k / n, 8),
            round(north, 8),
        ]

    def full_resolution(
        self, bbox: list[float]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Unaveraged elevations for *bbox* (in memory only) and where they came from."""
        import numpy as np

        grid, col0, row0, used = self._read(bbox, 1)
        nrows, ncols = grid.shape
        grid[np.isnan(grid)] = NODATA
        dem = {
            "bbox": self._node_bbox(col0, row0, nrows, ncols, 1),
            "nrows": nrows,
            "ncols": ncols,
            "nodata": NODATA,
            "values": grid,
        }
        return dem, {
            "adapter": NAME,
            "resolution_arcsec": 1,
            "vertical_datum": DATUM,
            "unit": "m",
            "inputs": used,
        }

    def build(
        self, out_dir: str | Path, *, snapshot_id: str, version: str
    ) -> dict[str, Any]:
        k = self.factor
        grid, col0, row0, used = self._read(self.bbox, k)
        nrows, ncols = grid.shape[0] // k, grid.shape[1] // k
        blocks = grid.reshape(nrows, k, ncols, k).mean(axis=(1, 3))
        bbox = self._node_bbox(col0, row0, nrows, ncols, k)
        values = [
            [NODATA if math.isnan(v) else round(float(v), 2) for v in line]
            for line in blocks
        ]
        layer = {
            "layer_id": "usgs_3dep_dem",
            "kind": "raster_dem",
            "crs": "EPSG:4326",
            "vertical_datum": DATUM,
            "unit": "m",
            "bbox": bbox,
            "nrows": nrows,
            "ncols": ncols,
            "nodata": NODATA,
            "values": values,
            "source": {
                "adapter": NAME,
                "adapter_version": base.ADAPTER_VERSION,
                "authority": "USGS 3D Elevation Program, 1 arc-second seamless DEM",
                "catalog_source_id": "usgs_3dep_1arcsec_seamless_pr",
                "evidence_tier": "T1",
                "license": "public domain",
                "surface": "bare earth",
                "resolution_arcsec": k,
                "resampling": "none" if k == 1 else f"mean of {k}x{k} source cells",
                "horizontal_datum": (
                    "NAD83 (EPSG:4269) used as EPSG:4326 without a shift; the difference is "
                    "of the order of a metre, against a 30 m cell"
                ),
                "vertical_datum_statements": DATUM_STATEMENTS,
                "inputs": used,
                "missing_cells": sum(v == NODATA for line in values for v in line),
            },
        }
        base.write_layer(Path(out_dir), "dem.json", layer, compact=True)
        return base.finish(
            Path(out_dir),
            snapshot_id=snapshot_id,
            version=version,
            features=[],
            vertical_datum=DATUM,
            extent=bbox,
        )


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m viz_engine.adapters.dem_3dep")
    ap.add_argument("--tile", action="append", choices=PUERTO_RICO_TILES)
    ap.add_argument("--cache-dir", default="data/viz_dem_3dep")
    ap.add_argument("--acknowledge-no-commit", action="store_true")
    args = ap.parse_args(argv)
    if not args.acknowledge_no_commit:
        print(
            "refusing to fetch: pass --acknowledge-no-commit (rasters stay local and uncommitted)",
            file=sys.stderr,
        )
        return 2
    doc = fetch(args.tile or list(PUERTO_RICO_TILES), args.cache_dir)
    print(json.dumps(doc["tiles"], indent=1, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
