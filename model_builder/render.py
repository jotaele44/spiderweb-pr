"""Pictures of a model without a browser or graphics card, to hold next to the photographs.

A plain depth-buffer renderer with one sun, its shadows and a soft sky. It also gives the
view from straight above that compare.py measures.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from .geometry import corner_normals, pattern_uv
from .patterns import SIZE, pattern
from .recipe import CERTAINTIES, Model

TINT = {"measured": (0.25, 0.65, 0.85), "sourced": (0.35, 0.75, 0.45), "guessed": (0.95, 0.65, 0.15)}
SKY = np.array([[0.62, 0.72, 0.80], [0.90, 0.91, 0.90]])
GROUND = np.array([0.50, 0.50, 0.46])


def raster(screen: np.ndarray, width: int, height: int, perspective: bool = False):
    """Nearest triangle in each pixel. `screen` is (n, 3, 3): column, row, distance.

    Returns the triangle index (-1 for none), its corner weights, and the distance.
    """
    found = np.full((height, width), -1, np.int32)
    depth = np.full((height, width), np.inf)
    weights = np.zeros((height, width, 3))
    low = np.maximum(np.ceil(screen[..., :2].min(1) - 0.5), 0).astype(int)
    high = np.minimum(np.floor(screen[..., :2].max(1) - 0.5), [width - 1, height - 1]).astype(int)
    a, b, c = screen[:, 0], screen[:, 1], screen[:, 2]
    area = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    for i in np.nonzero((high >= low).all(1) & (np.abs(area) > 1e-9))[0]:
        (x0, y0), (x1, y1) = low[i], high[i]
        x = np.arange(x0, x1 + 1) + 0.5
        y = (np.arange(y0, y1 + 1) + 0.5)[:, None]
        w1 = ((x - a[i, 0]) * (c[i, 1] - a[i, 1]) - (y - a[i, 1]) * (c[i, 0] - a[i, 0])) / area[i]
        w2 = ((b[i, 0] - a[i, 0]) * (y - a[i, 1]) - (b[i, 1] - a[i, 1]) * (x - a[i, 0])) / area[i]
        w0 = 1 - w1 - w2
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not inside.any():
            continue
        w = np.stack([w0, w1, w2], -1)
        if perspective:
            w = w / screen[i, :, 2]
            z = 1 / np.maximum(w.sum(-1), 1e-12)
            w = w * z[..., None]
        else:
            z = w @ screen[i, :, 2]
        box = (slice(y0, y1 + 1), slice(x0, x1 + 1))
        nearer = inside & (z < depth[box])
        depth[box][nearer] = z[nearer]
        found[box][nearer] = i
        weights[box][nearer] = w[nearer]
    return found, weights, depth


def _axes(forward: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    right = np.cross(forward, [0, 0, 1.0])
    right = right / np.linalg.norm(right) if np.linalg.norm(right) > 1e-6 else np.array([1.0, 0, 0])
    return right, np.cross(right, forward)


def _clip_near(tris: np.ndarray, near: float) -> tuple[np.ndarray, np.ndarray]:
    """Drops what is behind the camera. Triangles that cross it are split finely instead of cut exactly."""
    keep = tris[..., 2].min(1) > near
    return tris[keep], np.nonzero(keep)[0]


def picture(model: Model, *, eye=None, target=None, azimuth: float = 215.0, elevation: float = 25.0, distance: float | None = None,
            fov: float = 35.0, size: tuple[int, int] = (1200, 800), sun=(235.0, 42.0), certainty: bool = False, scale: int = 2,
            floor: float | None = None) -> np.ndarray:
    """(height, width, 3) picture. The camera is at `eye`, or `azimuth` degrees round from the model's +y (clockwise)."""
    tris, colours, uvs, grain = [], [], [], []
    names = [n for n in model.materials]
    for part in model.parts:
        for name, surface in part.surfaces.items():
            m = model.materials[name]
            tris.append(surface)
            colours.append(np.tile(TINT[part.certainty] if certainty else m.colour, (len(surface), 1)))
            uvs.append(pattern_uv(surface) / m.scale)
            grain.append(np.full(len(surface), names.index(name)))
    normals = np.concatenate([corner_normals(t) for t in tris])
    tris, colours, uvs, grain = (np.concatenate(x) for x in (tris, colours, uvs, grain))
    low, high = tris.reshape(-1, 3).min(0), tris.reshape(-1, 3).max(0)
    target = np.array(target if target is not None else (low + high) / 2, float)
    reach = float(np.linalg.norm(high - low))
    if eye is None:
        a, e = math.radians(azimuth), math.radians(elevation)
        eye = target + (distance or reach * 0.62 / math.tan(math.radians(fov / 2))) * np.array(
            [math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)])
    eye = np.array(eye, float)
    width, height = size[0] * scale, size[1] * scale
    forward = (target - eye) / np.linalg.norm(target - eye)
    right, up = _axes(forward)

    ground_z = low[2] if floor is None else floor
    g = reach * 30
    x, y = target[:2]
    pad = np.array([[[x - g, y - g, ground_z], [x + g, y - g, ground_z], [x + g, y + g, ground_z]],
                    [[x - g, y - g, ground_z], [x + g, y + g, ground_z], [x - g, y + g, ground_z]]]) - [0, 0, 0.01]

    def shade(points, normal, base):
        a, e = np.radians(sun)
        to_sun = np.array([math.sin(a) * math.cos(e), math.cos(a) * math.cos(e), math.sin(e)])
        s_right, s_up = _axes(-to_sun)
        cells = 1800
        flat = np.stack([tris @ s_right, tris @ s_up], -1)
        s_low, span = flat.min((0, 1)), float(np.ptp(flat.reshape(-1, 2), axis=0).max()) * 1.001
        _, _, lit_depth = raster(np.concatenate([(flat - s_low) / span * cells, -(tris @ to_sun)[..., None]], -1), cells, cells)
        # Moved off the surface a little, so a face does not shade itself.
        p = points + normal * span / cells * 1.5
        uv = np.stack([p @ s_right, p @ s_up], -1)
        light = np.zeros(points.shape[:-1])
        for dx, dy in ((0, 0), (0.7, 0.3), (-0.3, 0.7), (-0.7, -0.3), (0.3, -0.7)):
            ij = np.floor((uv - s_low) / span * cells + [dx, dy]).astype(int)
            outside = ((ij < 0) | (ij >= cells)).any(-1)
            ij = np.clip(ij, 0, cells - 1)
            light += outside | (-(p @ to_sun) <= lit_depth[ij[..., 1], ij[..., 0]] + span / cells * 2)
        direct = np.clip(normal @ to_sun, 0, 1) * light / 5
        sky = 0.34 + 0.16 * normal[..., 2]
        return base * (direct[..., None] * np.array([1.0, 0.95, 0.86]) * 0.85 + sky[..., None] * np.array([0.92, 0.98, 1.08]))

    def project(t):
        local = np.stack([(t - eye) @ right, (t - eye) @ up, (t - eye) @ forward], -1)
        local, which = _clip_near(local, 0.2)
        f = width / 2 / math.tan(math.radians(fov / 2))
        return np.stack([width / 2 + f * local[..., 0] / local[..., 2], height / 2 - f * local[..., 1] / local[..., 2],
                         local[..., 2]], -1), which

    # Sky, then ground by ray, then the model on top.
    f = width / 2 / math.tan(math.radians(fov / 2))
    cx, cy = np.meshgrid(np.arange(width) + 0.5 - width / 2, height / 2 - np.arange(height) - 0.5)
    ray = forward + (cx / f)[..., None] * right + (cy / f)[..., None] * up
    ray /= np.linalg.norm(ray, axis=-1, keepdims=True)
    t = np.clip(ray[..., 2] * 2.2, 0, 1)[..., None]
    image = SKY[1] * (1 - t) + SKY[0] * t
    with np.errstate(divide="ignore", invalid="ignore"):
        hit = (pad[0, 0, 2] - eye[2]) / ray[..., 2]
    on_ground = np.isfinite(hit) & (hit > 0) & (hit < g)
    points = eye + ray[on_ground] * hit[on_ground][:, None]
    lit = shade(points, np.tile([0, 0, 1.0], (len(points), 1)), GROUND)
    haze = np.clip(hit[on_ground] / (reach * 14), 0, 1)[:, None] ** 0.7
    image[on_ground] = lit * (1 - haze) + SKY[1] * haze
    ground_depth = np.full((height, width), np.inf)
    ground_depth[on_ground] = hit[on_ground] * (ray[on_ground] @ forward)

    screen, which = project(tris)
    found, weights, depth = raster(screen, width, height, perspective=True)
    on = (found >= 0) & (depth < ground_depth)
    face, w = which[found[on]], weights[on]
    point = np.einsum("ij,ijk->ik", w, tris[face])
    normal = np.einsum("ij,ijk->ik", w, normals[face])
    normal /= np.maximum(np.linalg.norm(normal, axis=1, keepdims=True), 1e-9)
    base = colours[face]
    if not certainty:
        uv = np.einsum("ij,ijk->ik", w, uvs[face])
        tone = np.ones(len(face))
        for i, name in enumerate(names):
            if model.materials[name].pattern != "plain":
                mine = grain[face] == i
                ij = np.floor(uv[mine] * [SIZE, -SIZE]).astype(int) % SIZE
                tone[mine] = pattern(model.materials[name].pattern)[ij[:, 1], ij[:, 0]] / 255
        base = base * tone[:, None]
    image[on] = shade(point, normal, base)
    image = np.clip(image, 0, 1).reshape(size[1], scale, size[0], scale, 3).mean((1, 3))
    return np.round(image * 255).astype(np.uint8)


def save(image: np.ndarray, path: str | Path) -> None:
    from matplotlib.image import imsave
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    imsave(path, image)


assert set(TINT) == set(CERTAINTIES)
