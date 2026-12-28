"""Triangles: the few operations every building piece is made from.

A surface is an (n, 3, 3) array: n triangles, three corners, x y z in metres, z up,
corners anticlockwise seen from outside. Coordinates are rounded to 0.1 mm so that
corners meant to meet do meet, and so that a rebuild gives the same file.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

GRID = 1e-4
CREASE_DEG = 32.0


@dataclass
class Surface:
    tris: np.ndarray
    #: Material name, or None for the material of the piece itself.
    material: str | None = None
    #: Pattern coordinates in metres, one pair per corner; worked out from the slope when None.
    uv: np.ndarray | None = None


def snap(values) -> np.ndarray:
    return np.round(np.asarray(values, dtype=float) / GRID) * GRID + 0.0


def triangulate(polygon: Polygon) -> np.ndarray:
    """(n, 3, 2) anticlockwise triangles that use only the polygon's own corners."""
    found = shapely.constrained_delaunay_triangles(polygon)
    tris = [np.array(orient(t).exterior.coords)[:3] for t in found.geoms]
    # One fixed order, whatever order the library returns them in.
    tris = [np.roll(t, -min(range(3), key=lambda i: tuple(t[i])), axis=0) for t in tris]
    tris.sort(key=lambda t: t.tolist())
    return np.array(tris).reshape(-1, 3, 2)


def polygons(shape) -> list[Polygon]:
    """The polygons of a shapely result, snapped and with outer rings anticlockwise."""
    parts = shape.geoms if hasattr(shape, "geoms") else [shape]
    out = []
    for part in parts:
        if part.geom_type != "Polygon" or part.area < 1e-6:
            continue
        rings = [snap(r.coords[:-1]) for r in (part.exterior, *part.interiors)]
        out.append(orient(Polygon(rings[0], rings[1:])))
    return out


def rings_of(polygon: Polygon) -> list[np.ndarray]:
    return [np.array(r.coords)[:-1] for r in (polygon.exterior, *polygon.interiors)]


def extrude(shape, origin, u, v, depth: float) -> np.ndarray:
    """A flat shape in the plane of u and v, thickened by `depth` along u x v."""
    origin, u, v = (np.asarray(a, dtype=float) for a in (origin, u, v))
    n = np.cross(u, v) * depth
    out = []
    for polygon in polygons(shape):
        flat = triangulate(polygon)
        near = origin + flat[..., :1] * u + flat[..., 1:] * v
        out += [near + n, near[:, ::-1]]
        for ring in rings_of(polygon):
            a = origin + ring[:, :1] * u + ring[:, 1:] * v
            b = np.roll(a, -1, axis=0)
            out += [np.stack([a, b, b + n], 1), np.stack([a, b + n, a + n], 1)]
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def loft(rings: list[np.ndarray], closed: bool = False) -> np.ndarray:
    """A solid skinned over rings with equal numbers of corners, faces outward.

    `closed` joins the last ring to the first instead of capping the ends.
    """
    out = []
    pairs = list(zip(rings, rings[1:])) + ([(rings[-1], rings[0])] if closed else [])
    for low, high in pairs:
        a, b = np.asarray(low, float), np.roll(low, -1, axis=0)
        d, c = np.asarray(high, float), np.roll(high, -1, axis=0)
        out += [np.stack([a, b, c], 1), np.stack([a, c, d], 1)]
    if not closed:
        out += [_cap(rings[0])[:, ::-1], _cap(rings[-1])]
    tris = tidy(np.concatenate(out))
    return tris if volume(tris) >= 0 else tris[:, ::-1]


def _cap(ring) -> np.ndarray:
    """Triangles over a planar ring, facing the side from which it runs anticlockwise."""
    ring = np.asarray(ring, float)
    normal = sum(np.cross(p, q) for p, q in zip(ring, np.roll(ring, -1, axis=0)))
    size = np.linalg.norm(normal)
    if size < 1e-9:
        return np.zeros((0, 3, 3))
    normal /= size
    u = np.cross(normal, [1.0, 0, 0] if abs(normal[0]) < 0.9 else [0, 1.0, 0])
    u /= np.linalg.norm(u)
    flat = np.stack([ring @ u, ring @ np.cross(normal, u)], 1)
    ahead = np.roll(flat, -1, axis=0) - flat
    behind = np.roll(ahead, 1, axis=0)
    if (behind[:, 0] * ahead[:, 1] - behind[:, 1] * ahead[:, 0] > 1e-7).all():
        # A regular shape can be split in many equally good ways, and the choice between
        # them would come down to rounding. Splitting from the first corner leaves none.
        return np.stack([np.stack([ring[0], ring[i], ring[i + 1]]) for i in range(1, len(ring) - 1)])
    index = {tuple(np.round(p, 6)): i for i, p in enumerate(flat)}
    tris = triangulate(Polygon(flat))
    return ring[[[index[tuple(np.round(p, 6))] for p in t] for t in tris]]


def tidy(tris: np.ndarray) -> np.ndarray:
    """Snapped, without triangles that have collapsed to a line."""
    tris = snap(tris)
    size = np.linalg.norm(np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1)
    return tris[size > 1e-9]


def face_normals(tris: np.ndarray) -> np.ndarray:
    n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    return n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-15)


def corner_normals(tris: np.ndarray, crease_deg: float = CREASE_DEG) -> np.ndarray:
    """Normals that round off curves and keep real corners sharp."""
    flat = face_normals(tris)
    normals = np.repeat(flat[:, None], 3, axis=1)
    at: dict[tuple, list[tuple[int, int]]] = {}
    for i, tri in enumerate(np.round(tris / GRID).astype(np.int64).tolist()):
        for j, p in enumerate(tri):
            at.setdefault(tuple(p), []).append((i, j))
    edges = np.stack([tris[:, (j + 1) % 3] - tris[:, j] for j in range(3)], 1)
    edges /= np.maximum(np.linalg.norm(edges, axis=2, keepdims=True), 1e-15)
    angle = np.stack([np.arccos(np.clip(-(edges[:, j] * edges[:, j - 1]).sum(1), -1, 1)) for j in range(3)], 1)
    # A hair wider, so that two faces at just this angle are treated alike on every computer.
    limit = math.cos(math.radians(crease_deg)) - 1e-6
    for corners in at.values():
        faces = [i for i, _ in corners]
        n = flat[faces]
        weight = np.array([angle[c] for c in corners])
        mixed = ((n @ n.T > limit) * weight) @ n
        size = np.linalg.norm(mixed, axis=1)
        for k, (i, j) in enumerate(corners):
            if size[k] > 1e-9:
                normals[i, j] = mixed[k] / size[k]
    return normals


def pattern_uv(tris: np.ndarray) -> np.ndarray:
    """Metres along the surface and up its slope, so bricks lie level on any wall or roof."""
    n = face_normals(tris)
    along = np.stack([-n[:, 1], n[:, 0], np.zeros(len(n))], 1)
    size = np.linalg.norm(along, axis=1, keepdims=True)
    along = np.where(size > 0.02, along / np.maximum(size, 1e-15), [1.0, 0, 0])
    up = np.cross(n, along)
    return np.stack([np.einsum("ijk,ik->ij", tris, along), np.einsum("ijk,ik->ij", tris, up)], 2)


def open_edges(tris: np.ndarray) -> int:
    """How many edges lack a partner running the other way. 0 for a closed solid."""
    edges: dict[tuple, int] = {}
    for tri in np.round(tris / GRID).astype(np.int64).tolist():
        p = [tuple(c) for c in tri]
        for a, b in ((p[0], p[1]), (p[1], p[2]), (p[2], p[0])):
            if (b, a) in edges and edges[b, a] > 0:
                edges[b, a] -= 1
            else:
                edges[a, b] = edges.get((a, b), 0) + 1
    return sum(edges.values())


def volume(tris: np.ndarray) -> float:
    """Enclosed volume; positive when the faces point outward."""
    return float(np.einsum("ij,ij->i", tris[:, 0], np.cross(tris[:, 1], tris[:, 2])).sum() / 6)
