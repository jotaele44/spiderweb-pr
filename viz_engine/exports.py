"""Extra formats made from a finished render: PNG, GeoTIFF and 3D Tiles.

A FAIL render gets only a PNG, which carries the watermark. The data formats have nowhere to
show one, so they are not written at all.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import zipfile
from importlib.metadata import version
from importlib.util import find_spec
from typing import Any

from . import dem as demlib
from .raster import SCALE, svg_to_png
from .snapshot import Snapshot
from .svg import Svg

FORMATS: dict[str, tuple[str, ...]] = {
    "xy": ("png", "geotiff", "terrain_geotiff"),
    "section": ("png",),
    "3d": ("3dtiles",),
}
SUFFIX = {
    "png": ".png",
    "geotiff": ".map.tif",
    "terrain_geotiff": ".terrain.tif",
    "3dtiles": ".3dtiles.zip",
}
MEDIA_TYPES = {
    "png": "image/png",
    "geotiff": "image/tiff",
    "terrain_geotiff": "image/tiff",
    "3dtiles": "application/zip",
}
MAX_FLAT_ERROR_M = 50.0
NODATA = -9999.0


class FormatUnavailable(ValueError):
    """This picture has no such file; the picture itself is fine."""


def check_formats(view: str, formats: list[str]) -> list[str]:
    wrong = sorted(set(formats) - set(FORMATS[view]))
    if wrong:
        raise ValueError(
            f"format(s) {', '.join(wrong)} not available for view {view}; "
            f"choose from {', '.join(FORMATS[view])}"
        )
    return [f for f in FORMATS[view] if f in formats]


def _geotiff(
    bands: Any, bounds: list[float], tags: dict[str, str], **profile: Any
) -> bytes:
    from rasterio.io import MemoryFile
    from rasterio.transform import from_bounds

    count, height, width = bands.shape
    with MemoryFile() as mem:
        with mem.open(
            driver="GTiff", count=count, height=height, width=width, dtype=bands.dtype,
            crs="EPSG:4326", transform=from_bounds(*bounds, width, height),
            compress="deflate", **profile,
        ) as dst:  # fmt: skip
            dst.write(bands)
            dst.update_tags(**tags)
        return bytes(mem.read())


def map_geotiff(svg: Svg, png: bytes, tags: dict[str, str]) -> bytes:
    """The map area of the PNG, without the title and legend, as a georeferenced image."""
    import numpy as np
    from PIL import Image

    if svg.map_area is None:
        raise FormatUnavailable("this drawing has no map area")
    (x, y, w, h), bounds = svg.map_area
    pixels = np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))
    x, y, w, h = (v * SCALE for v in (x, y, w, h))
    area = pixels[y : y + h, x : x + w]
    return _geotiff(np.moveaxis(area, 2, 0), bounds, tags, photometric="RGB")


def terrain_geotiff(
    dem: dict[str, Any], extent: list[float], tags: dict[str, str]
) -> bytes:
    """The snapshot's own elevations inside *extent*: not resampled, one pixel per node."""
    import numpy as np

    w, s, e, n = dem["bbox"]
    dlon, dlat = demlib.cell_size_deg(dem)
    tiny = 1e-9
    c0 = max(0, math.ceil((extent[0] - w) / dlon - tiny))
    c1 = min(dem["ncols"] - 1, math.floor((extent[2] - w) / dlon + tiny))
    r0 = max(0, math.ceil((n - extent[3]) / dlat - tiny))
    r1 = min(dem["nrows"] - 1, math.floor((n - extent[1]) / dlat + tiny))
    if c1 < c0 or r1 < r0:
        raise FormatUnavailable("no terrain node inside the map extent")
    values = np.array(
        [
            [v if demlib._valid(dem, v) else NODATA for v in row[c0 : c1 + 1]]
            for row in dem["values"][r0 : r1 + 1]
        ],
        dtype="float32",
    )
    # a pixel is centred on its node, so the raster reaches half a cell further out
    bounds = [
        w + dlon * (c0 - 0.5), n - dlat * (r1 + 0.5),
        w + dlon * (c1 + 0.5), n - dlat * (r0 - 0.5),
    ]  # fmt: skip
    return _geotiff(values[None], bounds, tags, nodata=NODATA)


def tiles_zip(gltf: bytes) -> bytes:
    """3D Tiles 1.1: one tile whose content is the scene's glTF, placed on the globe."""
    doc = json.loads(gltf)
    info = doc["asset"]["extras"]
    placement = info["placement"]
    if placement["flat_plane_error_m"] > MAX_FLAT_ERROR_M:
        raise FormatUnavailable(
            f"scene is too wide for one flat tile: {placement['flat_plane_error_m']} m off at "
            f"its edge, limit {MAX_FLAT_ERROR_M:g} m"
        )
    spans = [
        doc["accessors"][m["primitives"][0]["attributes"]["POSITION"]]
        for m in doc["meshes"]
    ]
    lo = [min(a["min"][i] for a in spans) for i in range(3)]
    hi = [max(a["max"][i] for a in spans) for i in range(3)]
    # glTF is y-up; tiles are z-up, so (x, y, z) becomes (x, -z, y)
    low, high = [lo[0], -hi[2], lo[1]], [hi[0], -lo[2], hi[1]]
    mid = [(a + b) / 2 for a, b in zip(low, high)]
    half = [(b - a) / 2 for a, b in zip(low, high)]
    tileset = {
        "asset": {"version": "1.1", "extras": info},
        "geometricError": 2 * math.hypot(*half),
        "root": {
            "boundingVolume": {
                "box": [*mid, half[0], 0, 0, 0, half[1], 0, 0, 0, half[2]]
            },
            "geometricError": 0,
            "refine": "REPLACE",
            "transform": placement["transform"],
            "content": {"uri": "scene.gltf"},
        },
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        files = {
            "tileset.json": json.dumps(tileset, indent=1).encode(),
            "scene.gltf": gltf,
        }
        for name, data in files.items():
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(entry, data)
    return out.getvalue()


def _write(
    files: dict[str, bytes],
    fmt: str,
    snap: Snapshot,
    config: dict[str, Any],
    product: Any,
    png: bytes,
    artifact: bytes,
    tags: dict[str, str],
) -> str:
    """Add one data format to *files* and return the processing step that made it."""
    if fmt == "geotiff":
        files[fmt] = map_geotiff(product, png, tags)
        return f"map area as GeoTIFF, EPSG:4326, rasterio {version('rasterio')}"
    if fmt == "terrain_geotiff":
        dem = snap.layer("raster_dem")
        if dem is None or "terrain" not in (config.get("layers") or ["terrain"]):
            raise FormatUnavailable("the map draws no terrain")
        extent = config.get("extent") or snap.manifest["extent"]
        files[fmt] = terrain_geotiff(dem, extent, {**tags, "UNITS": "metre"})
        return (
            f"terrain values as GeoTIFF, not resampled, rasterio {version('rasterio')}"
        )
    files[fmt] = tiles_zip(artifact)
    return "3D Tiles 1.1: one flat tile, geoid offset not applied"


def make(
    snap: Snapshot,
    view: str,
    config: dict[str, Any],
    formats: list[str],
    product: Any,
    artifact: bytes,
    render_id: str,
    status: str,
) -> tuple[dict[str, bytes], list[str]]:
    """The requested formats' bytes, and the processing steps that made or withheld them."""
    tags = {
        "RENDER_ID": render_id,
        "SNAPSHOT_SHA256": snap.manifest_sha256,
        "VERTICAL_DATUM": str(snap.manifest["vertical_datum"]),
        "NOTE": "Picture only: a drawn line is not evidence of a connection.",
    }
    files: dict[str, bytes] = {}
    steps: list[str] = []
    png = b""
    if {"png", "geotiff"} & set(formats):
        png = svg_to_png(artifact.decode("utf-8"), f"render_id={render_id} {status}")
    for fmt in formats:
        if fmt == "png":
            files[fmt] = png
            steps.append(
                f"PNG drawn from the SVG at {SCALE}x, matplotlib {version('matplotlib')}"
            )
        elif status == "FAIL":
            steps.append(f"{fmt} not written: validation FAIL")
        elif fmt.endswith("geotiff") and find_spec("rasterio") is None:
            steps.append(f"{fmt} not written: rasterio is not installed")
        else:
            try:
                step = _write(files, fmt, snap, config, product, png, artifact, tags)
            except FormatUnavailable as exc:
                step = f"{fmt} not written: {exc}"
            steps.append(step)
    return files, steps


def describe(fmt: str, file: str, data: bytes) -> dict[str, Any]:
    return {
        "format": fmt,
        "file": file,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
