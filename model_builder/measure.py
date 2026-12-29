"""Reads the 2016 airborne lidar around a spot and measures the building there.

NOAA serves the survey (dataset 8630, all of Puerto Rico) as cloud-optimised files, so
only the part around the spot is read. Heights are metres in PRVD02. Positions are
handled in metres east and north of the spot, true north up.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy import ndimage

SOURCE = {
    "id": "lidar-2016", "title": "2015-2017 USGS lidar of Puerto Rico, NOAA dataset 8630",
    "url": "https://www.fisheries.noaa.gov/inport/item/54852", "licence": "public domain",
}
AGENT = "geodata-build/1.0"
GROUND, NOISE = 2, (7, 18)
RAISED_M = 2.0   # above ground, to count as a building
STOREY_M = 2.5


def metres_per_degree(lat: float) -> tuple[float, float]:
    """Length of a degree of longitude and of latitude on the GRS80 ellipsoid."""
    a, e2 = 6378137.0, 0.00669438002290
    s = math.sin(math.radians(lat))
    w = math.sqrt(1 - e2 * s * s)
    return math.radians(1) * a * math.cos(math.radians(lat)) / w, math.radians(1) * a * (1 - e2) / w**3


@dataclass
class Points:
    """Lidar returns around a spot: metres east, north and height."""

    lon: float
    lat: float
    xyz: np.ndarray
    kind: np.ndarray
    single: np.ndarray

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, at=[self.lon, self.lat], xyz=self.xyz.astype(np.float32), kind=self.kind, single=self.single)

    @classmethod
    def open(cls, path: Path) -> Points:
        with np.load(path) as f:
            return cls(*map(float, f["at"]), f["xyz"].astype(float), f["kind"], f["single"])

    def around(self, lon: float, lat: float) -> Points:
        """The same points measured from another spot."""
        ex, ny = metres_per_degree(self.lat)
        shift = [(self.lon - lon) * ex, (self.lat - lat) * ny, 0]
        return Points(lon, lat, self.xyz + shift, self.kind, self.single)


def fetch(lon: float, lat: float, half: float, listing: Path) -> Points:
    """Every return within `half` metres east, west, north and south. `listing` keeps the file list for next time."""
    import laspy
    from pyproj import Transformer

    from scripts.attribute_lidar_2016_offsets import (
        NOAA_BLOCK,
        S3_THROTTLE,
        RangeFile,
        noaa_tiles,
    )

    class Reader(RangeFile):
        user_agent = AGENT

    if listing.exists():
        tiles = json.loads(listing.read_text())
    else:
        tiles = {k: v["url"] for k, v in noaa_tiles().items()}
        listing.parent.mkdir(parents=True, exist_ok=True)
        listing.write_text(json.dumps(tiles))
    # A name gives its tile's south-west corner in the island's own grid, in tens of metres
    # and without the hundreds of kilometres; a tile is 1.5 km across.
    e, n = (v % 100_000 for v in Transformer.from_crs(4326, 6566, always_xy=True).transform(lon, lat))
    found = [url for name, url in tiles.items()
             if -half <= e - int(name[5:9]) * 10 < 1500 + half and -half <= n - int(name[9:13]) * 10 < 1500 + half]
    ex, ny = metres_per_degree(lat)
    parts = []
    for url in found:
        with laspy.CopcReader(Reader(url, block=NOAA_BLOCK // 4, throttle=S3_THROTTLE)) as copc:
            crs = copc.header.parse_crs()
            flat = crs.sub_crs_list[0] if crs.is_compound else crs
            x, y = Transformer.from_crs(4326, flat, always_xy=True).transform(lon, lat)
            low, high = copc.header.mins, copc.header.maxs
            reach = half * 1.03
            if x + reach < low[0] or x - reach > high[0] or y + reach < low[1] or y - reach > high[1]:
                continue
            got = copc.query(laspy.Bounds(mins=np.array([x - reach, y - reach]), maxs=np.array([x + reach, y + reach])))
            if not len(got):
                continue
            lons, lats = Transformer.from_crs(flat, 4326, always_xy=True).transform(np.array(got.x), np.array(got.y))
            xyz = np.stack([(lons - lon) * ex, (lats - lat) * ny, np.array(got.z)], 1)
            keep = (np.abs(xyz[:, :2]) <= half).all(1) & ~np.isin(got.classification, NOISE)
            parts.append((xyz[keep], np.array(got.classification)[keep], np.array(got.number_of_returns)[keep] == 1))
    if not parts:
        raise LookupError("the 2016 survey has no points there")
    return Points(lon, lat, *(np.concatenate([p[i] for p in parts]) for i in range(3)))


# -- grids -------------------------------------------------------------------------

@dataclass
class Grid:
    """North-up cells of `step` metres, `half` metres each way from the spot."""

    half: float
    step: float

    @property
    def count(self) -> int:
        return round(2 * self.half / self.step)

    def cell(self, xy: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        column = np.floor((xy[..., 0] + self.half) / self.step).astype(int)
        row = np.floor((self.half - xy[..., 1]) / self.step).astype(int)
        return row, column, (row >= 0) & (row < self.count) & (column >= 0) & (column < self.count)

    def centres(self) -> np.ndarray:
        t = (np.arange(self.count) + 0.5) * self.step - self.half
        x, y = np.meshgrid(t, -t)
        return np.stack([x, y], -1)

    def highest(self, xyz: np.ndarray, lowest: bool = False) -> np.ndarray:
        """Highest (or lowest) point in each cell, NaN where there is none."""
        row, column, inside = self.cell(xyz[:, :2])
        empty = np.inf if lowest else -np.inf
        out = np.full((self.count, self.count), empty)
        (np.minimum if lowest else np.maximum).at(out, (row[inside], column[inside]), xyz[inside, 2])
        out[out == empty] = np.nan
        return out


def filled(grid: np.ndarray) -> np.ndarray:
    """Empty cells take the value of the nearest one that has any."""
    if np.isnan(grid).all():
        raise LookupError("no points to work from")
    nearest = ndimage.distance_transform_edt(np.isnan(grid), return_distances=False, return_indices=True)
    return grid[tuple(nearest)]


def ground_surface(points: Points, grid: Grid) -> np.ndarray:
    low = filled(grid.highest(points.xyz[points.kind == GROUND], lowest=True))
    return ndimage.gaussian_filter(low, 1 / grid.step)


def planes(xyz: np.ndarray, spread: float = 0.12, least_share: float = 0.04, most: int = 10) -> list[dict]:
    """Flat faces in a cloud of roof points, largest first."""
    rng = np.random.default_rng(0)
    left = xyz.copy()
    least = max(12, int(len(xyz) * least_share))
    out = []
    while len(left) >= least and len(out) < most:
        best = None
        for _ in range(300):
            p, q, r = left[rng.choice(len(left), 3, replace=False)]
            n = np.cross(q - p, r - p)
            size = np.linalg.norm(n)
            if size < 0.5 or abs(n[2]) < 0.25 * size:
                continue
            on = np.abs((left - p) @ (n / size)) < spread
            if best is None or on.sum() > best.sum():
                best = on
        if best is None or best.sum() < least:
            break
        face = left[best]
        (sx, sy, z0), *_ = np.linalg.lstsq(np.c_[face[:, :2], np.ones(len(face))], face[:, 2], rcond=None)
        out.append({
            "share": round(len(face) / len(xyz), 3),
            "slope_deg": round(math.degrees(math.atan(math.hypot(sx, sy))), 1),
            # The compass direction water would run.
            "falls_towards_deg": round(math.degrees(math.atan2(-sx, -sy)) % 360, 1) if math.hypot(sx, sy) > 0.02 else None,
            "lowest_m": round(float(np.percentile(face[:, 2], 2)), 2), "highest_m": round(float(np.percentile(face[:, 2], 98)), 2),
        })
        left = left[~best]
    return out


def measure(points: Points, step: float = 0.5) -> dict:
    """What stands nearest the spot: outline, long side, ground and roof heights, roof faces."""
    import shapely
    from shapely.geometry import MultiPoint

    grid = Grid(float(np.abs(points.xyz[:, :2]).max().round()), step)
    ground = ground_surface(points, grid)
    row, column, inside = grid.cell(points.xyz[:, :2])
    above = np.full(len(points.xyz), -1.0)
    above[inside] = points.xyz[inside, 2] - ground[row[inside], column[inside]]
    # A roof sends back one return; leaves send several.
    solid = (above > RAISED_M) & points.single
    leafy = (above > RAISED_M) & ~points.single
    share = np.zeros((2, grid.count, grid.count))
    for i, pick in enumerate((solid, leafy)):
        np.add.at(share[i], (row[pick], column[pick]), 1)
    near = [ndimage.uniform_filter(s, 5) for s in share]
    mask = ndimage.binary_closing(share[0] > 0, iterations=2) & (near[0] > 2.0 * near[1])
    # A terrace can stand well above the ground too: a drop of a storey ends the building.
    z = filled(np.where(share[0] > 0, grid.highest(points.xyz[solid]), np.nan))
    level = ndimage.maximum_filter(z, 3) - ndimage.minimum_filter(z, 3) < STOREY_M
    labels, count = ndimage.label(ndimage.binary_opening(mask & level, iterations=1))
    if not count:
        raise LookupError("nothing raised above the ground stands near the spot")
    middle = grid.centres()
    distance = np.where(labels > 0, np.hypot(middle[..., 0], middle[..., 1]), np.inf)
    core = labels == labels[np.unravel_index(distance.argmin(), distance.shape)]
    # The edge cells dropped above belong to the roof again, for the points that are at its height.
    chosen = ndimage.binary_dilation(core, iterations=2) & mask
    height = z[tuple(ndimage.distance_transform_edt(~core, return_distances=False, return_indices=True))]
    roof = solid & inside
    roof[inside] &= chosen[row[inside], column[inside]]
    roof[inside] &= np.abs(points.xyz[inside, 2] - height[row[inside], column[inside]]) < STOREY_M
    xyz = points.xyz[roof]
    hull = MultiPoint(xyz[:, :2]).minimum_rotated_rectangle
    corners = np.array(hull.exterior.coords)[:4]
    sides = np.diff(np.vstack([corners, corners[:1]]), axis=0)
    size = np.linalg.norm(sides, axis=1)
    long = sides[size.argmax()]
    outline = shapely.concave_hull(MultiPoint(xyz[:, :2]), ratio=0.08).simplify(0.6)
    around = ndimage.binary_dilation(chosen, iterations=round(3 / step)) & ~ndimage.binary_dilation(chosen, iterations=round(1 / step))
    foot = ground[around]
    ex, ny = metres_per_degree(points.lat)
    centre = hull.centroid
    return {
        "spot": {"lon": points.lon, "lat": points.lat},
        "centre": {"lon": round(points.lon + centre.x / ex, 7), "lat": round(points.lat + centre.y / ny, 7)},
        "long_side_m": round(float(size.max()), 2), "short_side_m": round(float(size.min()), 2),
        "long_side_bearing_deg": round(math.degrees(math.atan2(long[0], long[1])) % 180, 1),
        "outline_area_m2": round(outline.area, 1),
        "outline_east_north_m": [[round(x - centre.x, 1), round(y - centre.y, 1)] for x, y in outline.exterior.coords[:-1]]
        if outline.geom_type == "Polygon" else [],
        "ground_m": {"lowest": round(float(foot.min()), 2), "middle": round(float(np.median(foot)), 2), "highest": round(float(foot.max()), 2)},
        "roof_m": {"p10": round(float(np.percentile(xyz[:, 2], 10)), 2), "middle": round(float(np.median(xyz[:, 2])), 2),
                   "top": round(float(np.percentile(xyz[:, 2], 99.5)), 2), "highest_point": round(float(xyz[:, 2].max()), 2)},
        "roof_faces": planes(xyz), "points": int(roof.sum()),
        "points_per_m2": round(float(roof.sum() / (chosen.sum() * step**2)), 1),
    }


def relief(points: Points, path: Path, half: float | None = None) -> None:
    """A shaded height map with metres east and north along its edges, for finding things in."""
    from matplotlib.colors import LightSource
    from matplotlib.figure import Figure

    half = half or float(np.abs(points.xyz[:, :2]).max())
    grid = Grid(half, max(0.25, half / 500))
    z = filled(grid.highest(points.xyz))
    figure = Figure(figsize=(11, 10), dpi=100)
    axes = figure.add_subplot()
    import matplotlib
    shaded = LightSource(315, 45).shade(z, cmap=matplotlib.colormaps["cividis"], blend_mode="soft", dx=grid.step, dy=grid.step,
                                        vmin=np.percentile(z, 1), vmax=np.percentile(z, 99))
    axes.imshow(shaded, extent=(-half, half, -half, half))
    axes.plot(0, 0, "+", color="red", markersize=16)
    axes.grid(alpha=0.35)
    axes.set_xlabel(f"metres east of {points.lon:.6f}")
    axes.set_ylabel(f"metres north of {points.lat:.6f}")
    figure.tight_layout()
    figure.savefig(path)
