"""Holds a model against the lidar: heights part by part, outline, and the position that fits best."""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
from scipy import ndimage
from scipy.spatial import cKDTree

from .measure import RAISED_M, Grid, Points, ground_surface, metres_per_degree
from .recipe import Model, length
from .render import raster

#: More points than this add time and nothing else.
MOST_POINTS = 150_000
STEP = 0.2
EDGE_M = 0.6   # the lidar spot and position error: nearer than this to a step in height, a point says little


def to_model(xy: np.ndarray, heading: float) -> np.ndarray:
    """Metres east and north, seen in the model's own x and y. `heading` is where +y points, clockwise from north."""
    a = math.radians(heading)
    return np.stack([xy[..., 0] * math.cos(a) - xy[..., 1] * math.sin(a), xy[..., 0] * math.sin(a) + xy[..., 1] * math.cos(a)], -1)


def from_above(model: Model, margin: float = 4.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Highest surface of the model on a grid in its own x and y, which part it is, and the grid's corner."""
    tris = model.triangles()
    owner = np.concatenate([np.full(len(t), i) for i, p in enumerate(model.parts) for t in p.surfaces.values()])
    low = tris[..., :2].min((0, 1)) - margin
    size = np.ceil((tris[..., :2].max((0, 1)) + margin - low) / STEP).astype(int)
    found, _, depth = raster(np.concatenate([(tris[..., :2] - low) / STEP, -tris[..., 2:]], -1), size[0], size[1])
    return np.where(found >= 0, -depth, np.nan), np.where(found >= 0, owner[found], -1), low


def _look_up(grid: np.ndarray, low: np.ndarray, xy: np.ndarray, missing):
    ij = np.floor((xy - low) / STEP).astype(int)
    inside = ((ij >= 0) & (ij < grid.shape[::-1])).all(-1)
    out = np.full(len(xy), missing, dtype=grid.dtype)
    out[inside] = grid[ij[inside, 1], ij[inside, 0]]
    return out, inside


def _nearest(model: Model, points: Points, ground: float) -> dict:
    """For each part, how far its surface is from the nearest lidar point: the only check for walls and lattices.

    Points are about 0.4 m apart, so that is as near as it gets. A part the lidar half missed scores worse than it is.
    """
    xy = to_model(points.xyz[:, :2], model.raw["place"]["heading"])
    tree = cKDTree(np.column_stack([xy, points.xyz[:, 2] - ground]))
    limit = np.abs(points.xyz[:, :2]).max()
    out = {}
    for part in model.parts:
        tris = np.concatenate(list(part.surfaces.values()))
        area = np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
        dice = np.random.Generator(np.random.PCG64(1))
        pick = tris[dice.choice(len(tris), 1500, p=area / area.sum())]
        a, b = dice.random((2, 1500, 1))
        a, b = np.where(a + b > 1, 1 - a, a), np.where(a + b > 1, 1 - b, b)
        spots = pick[:, 0] + a * (pick[:, 1] - pick[:, 0]) + b * (pick[:, 2] - pick[:, 0])
        spots = spots[(np.abs(spots[:, :2]) < limit).all(1)]
        if len(spots) > 100:
            out[part.id] = round(float(np.median(tree.query(spots)[0])), 2)
    return out


def _raised(points: Points) -> np.ndarray:
    grid = Grid(float(np.abs(points.xyz[:, :2]).max().round()), 0.5)
    row, column, inside = grid.cell(points.xyz[:, :2])
    ground = ground_surface(points, grid)
    out = np.zeros(len(points.xyz))
    out[inside] = points.xyz[inside, 2] - ground[row[inside], column[inside]]
    return out


def compare(model: Model, points: Points, fit: bool = True, picture: Path | None = None) -> dict:
    """Points are taken around the model's own place. `fit` also searches for a better position.

    `picture` is where to draw a map of the differences, in the model's own x and y.
    """
    place = model.raw["place"]
    ground = length(place["ground"])
    points = points.around(place["lon"], place["lat"])
    top, owner, low = from_above(model)
    stands = np.nan_to_num(top, nan=-1e9) > -1e8
    height, width = top.shape
    reach = float(np.abs(np.concatenate([low, low + np.array([width, height]) * STEP])).max()) * 1.5 + 6
    seen = points.single & (np.abs(points.xyz[:, :2]) < reach).all(1)
    if seen.sum() < 30:
        raise LookupError("too few lidar points around the model")
    xyz, raised = points.xyz[seen], _raised(points)[seen]
    thin = max(1, len(xyz) // MOST_POINTS)
    xyz, raised = xyz[::thin], raised[::thin]
    filled = np.where(stands, top, -1e9)
    size = 2 * round(EDGE_M / STEP) + 1
    steady = ndimage.maximum_filter(filled, size) - ndimage.minimum_filter(filled, size) < 1.2

    def misfit(east, north, turn, dz=None):
        xy = to_model(xyz[:, :2] - [east, north], place["heading"] + turn)
        z, inside = _look_up(filled, low, xy, -1e9)
        on = z > -1e8
        gap = xyz[on, 2] - z[on] - ground
        if dz is None:
            dz = float(np.median(gap)) if len(gap) else 0.0
        # A building where the model has none counts as a full miss; trees do too, but equally everywhere.
        missed = inside & ~on & (raised > RAISED_M)
        return (np.minimum(np.abs(gap - dz), 1.0).sum() + missed.sum()) / max(inside.sum(), 1), dz

    out: dict = {}
    if fit:
        best = (0.0, 0.0, 0.0)
        around = (-2, -1, 0, 1, 2)
        for spread, turn in ((2.0, 3.0), (0.7, 1.0), (0.25, 0.4), (0.1, 0.15)):
            for _ in range(6):  # until this step size finds nothing better
                before = best
                best = min(((best[0] + i * spread, best[1] + j * spread, best[2] + k * turn) for i in around for j in around for k in around),
                           key=lambda t: (round(misfit(*t)[0], 5), sum(map(abs, t))))
                if best == before:
                    break
        ex, ny = metres_per_degree(place["lat"])
        dz = misfit(*best)[1]
        out["best_position"] = {
            "lon": round(place["lon"] + best[0] / ex, 7), "lat": round(place["lat"] + best[1] / ny, 7),
            "heading": round((place["heading"] + best[2]) % 360, 2), "ground": round(ground + dz, 2),
            "moved_m": round(math.hypot(best[0], best[1]), 2), "turned_deg": round(best[2], 2), "raised_m": round(dz, 2),
        }

    xy = to_model(xyz[:, :2], place["heading"])
    z, _ = _look_up(filled, low, xy, -1e9)
    who, _ = _look_up(owner, low, xy, -1)
    calm, _ = _look_up(steady, low, xy, False)
    gap = xyz[:, 2] - z - ground

    def summary(pick) -> dict:
        g = gap[pick]
        return {"points": int(pick.sum()), "lidar_minus_model_m": round(float(np.median(g)), 2),
                "typical_error_m": round(float(np.median(np.abs(g))), 2), "p90_error_m": round(float(np.percentile(np.abs(g), 90)), 2)}

    if picture:
        _draw(filled, low, xy, gap, z > -1e8, raised, picture)

    on = (z > -1e8) & calm
    out["surface"] = summary(on) if on.sum() >= 10 else None
    out["parts"] = {p.id: summary(on & (who == i)) for i, p in enumerate(model.parts) if (on & (who == i)).sum() >= 10}
    out["nearest_lidar_m"] = _nearest(model, points, ground)
    out["unchecked_parts"] = [p.id for p in model.parts if p.id not in out["parts"]]

    # The outline, from what stands well above the ground beside it, in both.
    count = Grid(reach, 0.5)
    row, column, inside = count.cell(xyz[:, :2])
    lidar = np.zeros((count.count, count.count), bool)
    lidar[row[inside & (raised > RAISED_M)], column[inside & (raised > RAISED_M)]] = True
    lidar = ndimage.binary_closing(lidar, iterations=2)
    middle = count.centres().reshape(-1, 2)
    model_top, _ = _look_up(filled, low, to_model(middle, place["heading"]), -1e9)
    whole = Grid(float(np.abs(points.xyz[:, :2]).max().round()), 0.5)
    r, c, ok = whole.cell(middle)
    under = np.full(len(middle), np.nan)
    under[ok] = ground_surface(points, whole)[r[ok], c[ok]]
    drawn = (model_top + ground - under > RAISED_M).reshape(lidar.shape)
    # The rims of terraces and kerbs are strips; leave them out unless there is nothing else.
    broad = ndimage.binary_opening(drawn, iterations=2)
    drawn = broad if broad.any() else drawn
    close = ndimage.binary_dilation(drawn, iterations=6)
    labels, _ = ndimage.label(lidar)
    keep = np.isin(labels, np.unique(labels[drawn & (labels > 0)]))
    lidar &= keep & close
    if drawn.any() and lidar.any():
        rim = drawn & ~ndimage.binary_erosion(drawn)
        other = lidar & ~ndimage.binary_erosion(lidar)
        far = ndimage.distance_transform_edt(~other)[rim] * 0.5
        out["outline"] = {"overlap": round(float((drawn & lidar).sum() / (drawn | lidar).sum()), 3),
                          "typical_error_m": round(float(np.median(far)), 2), "p90_error_m": round(float(np.percentile(far, 90)), 2)}
    full = points.xyz[seen]
    over, _ = _look_up(filled, low, to_model(full[:, :2], place["heading"]), -1e9)
    peak = full[over > -1e8, 2].max() if on.any() else math.nan
    out["highest"] = {"lidar_m": round(float(peak), 2), "model_m": round(float(np.nanmax(top) + ground), 2)}
    return out


def _draw(top, low, xy, gap, on, raised, path: Path) -> None:
    from matplotlib.figure import Figure

    figure = Figure(figsize=(12, 9), dpi=100)
    axes = figure.add_subplot()
    extent = (low[0], low[0] + top.shape[1] * STEP, low[1], low[1] + top.shape[0] * STEP)
    axes.imshow(np.where(top > -1e8, top, np.nan), extent=extent, origin="lower", cmap="Greys_r", alpha=0.7)
    dots = axes.scatter(xy[on, 0], xy[on, 1], c=gap[on], cmap="RdBu_r", vmin=-2, vmax=2, s=7)
    beside = ~on & (raised > RAISED_M)
    axes.scatter(xy[beside, 0], xy[beside, 1], c="#3a9a4a", s=3)
    axes.set_xlim(extent[0], extent[1])
    axes.set_ylim(extent[2], extent[3])
    axes.grid(alpha=0.3)
    axes.set_xlabel("model x (m). Red: the lidar is higher than the model. Blue: lower. Green: stands beside the model.")
    axes.set_ylabel("model y (m)")
    figure.colorbar(dots, label="lidar minus model (m)", shrink=0.7)
    figure.tight_layout()
    figure.savefig(path)
