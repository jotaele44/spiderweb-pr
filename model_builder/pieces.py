"""The building pieces a recipe can use.

Each piece is a function from sizes in metres to surfaces, registered with the fields
it accepts. `FIELDS` drives the recipe checks and the JSON schema, so a piece is
described once, here.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
from shapely.geometry import LineString, Polygon
from shapely.geometry import box as rectangle

from .geometry import Surface, extrude, loft, snap, tidy

UP = np.array([0.0, 0.0, 1.0])


class PieceError(ValueError):
    """Sizes that cannot be built."""


@dataclass(frozen=True)
class Field:
    """One field: its kind, whether it must be given, and what it means."""

    kind: str
    help: str
    required: bool = False
    choices: tuple[str, ...] = ()


@dataclass(frozen=True)
class Piece:
    build: Callable[..., list[Surface]]
    help: str
    fields: dict[str, Field] = field(default_factory=dict)


PIECES: dict[str, Piece] = {}


def piece(name: str, help: str, **fields: Field):
    def register(build):
        PIECES[name] = Piece(build, help, {k.rstrip("_"): v for k, v in fields.items()})
        return build
    return register


def need(kind: str, help: str, *choices: str) -> Field:
    return Field(kind, help, True, choices)


def may(kind: str, help: str, *choices: str) -> Field:
    return Field(kind, help, False, choices)


def _circle(radius: float, segments: int) -> np.ndarray:
    a = np.arange(segments) * 2 * math.pi / segments
    return np.stack([radius * np.cos(a), radius * np.sin(a)], 1)


def _segments(radius: float, segments: int | None) -> int:
    """Sides for a circle: more for a larger one, always a multiple of 4 so it is as wide as it should be."""
    return segments or 4 * int(min(16, max(2, math.ceil(math.pi * math.sqrt(max(radius, 0.01)) * 1.6))))


def _unit(vector) -> np.ndarray:
    vector = np.asarray(vector, float)
    size = np.linalg.norm(vector)
    if size < 1e-6:
        raise PieceError("starts and ends at the same point")
    return vector / size


# -- solids ----------------------------------------------------------------------

@piece("box", "A block between two opposite corners.",
       from_=need("point3", "lowest corner"), to=need("point3", "highest corner"))
def box(from_, to) -> list[Surface]:
    (x0, y0, z0), (x1, y1, z1) = from_, to
    if not (x1 > x0 and y1 > y0 and z1 > z0):
        raise PieceError("every number in `to` must be greater than the one in `from`")
    return [Surface(extrude(rectangle(x0, y0, x1, y1), [0, 0, z0], [1, 0, 0], [0, 1, 0], z1 - z0))]


@piece("slab", "Any outline raised to a height. `batter` leans the sides inward, as a fortress wall does.",
       outline=need("points2", "corners [x, y] in order"), base=need("length", "height of the underside"),
       top=need("length", "height of the top"), holes=may("rings2", "outlines cut out of it"),
       batter=may("length", "how far each side has moved in by the top"))
def slab(outline, base, top, holes=(), batter=0.0) -> list[Surface]:
    if top <= base:
        raise PieceError("top must be above base")
    shape = Polygon(outline, holes)
    if not shape.is_valid:
        raise PieceError("the outline crosses itself, or a hole reaches outside it")
    if not batter:
        return [Surface(extrude(shape, [0, 0, base], [1, 0, 0], [0, 1, 0], top - base))]
    if holes:
        raise PieceError("a slab can have holes or a batter, not both")
    ring = snap(outline)
    if not shape.exterior.is_ccw:
        ring = ring[::-1]
    inner = _offset(ring, -batter)
    if not Polygon(inner).is_valid or Polygon(inner).area >= shape.area or not shape.contains(Polygon(inner)):
        raise PieceError("batter is too large for this outline")
    return [Surface(loft([np.c_[ring, np.full(len(ring), base)], np.c_[inner, np.full(len(ring), top)]]))]


def _offset(ring: np.ndarray, distance: float) -> np.ndarray:
    """An anticlockwise ring moved outward, corner by corner."""
    out = []
    for before, here, after in zip(np.roll(ring, 1, axis=0), ring, np.roll(ring, -1, axis=0)):
        d0, d1 = _unit(here - before), _unit(after - here)
        n0, n1 = np.array([d0[1], -d0[0]]), np.array([d1[1], -d1[0]])
        out.append(here + (n0 + n1) * distance / max(1 + n0 @ n1, 0.1))
    return np.array(out)


@piece("extrude", "A flat outline drawn upright, thickened: for gables, brackets, scrolls and anything cut from a sheet.",
       from_=need("point3", "where the drawing's [0, 0] sits"), outline=need("points2", "corners [along, up] in order"),
       holes=may("rings2", "outlines cut out of it"), thickness=need("size", "how thick"),
       direction=may("number", "degrees from x that `along` points; the thickness goes to its left"))
def extruded(from_, outline, thickness, holes=(), direction=0.0) -> list[Surface]:
    shape = Polygon(outline, holes)
    if not shape.is_valid:
        raise PieceError("the outline crosses itself, or a hole reaches outside it")
    a = math.radians(direction)
    u = np.array([math.cos(a), math.sin(a), 0.0])
    # along x up points to the right, so start at the far face
    left = np.cross(UP, u)
    return [Surface(tidy(extrude(shape, np.asarray(from_) + left * thickness, u, UP, thickness)))]


@piece("turned", "An outline spun round an upright axis: columns, balusters, finials, urns, round towers.",
       at=need("point3", "foot of the axis"), profile=need("points2", "[radius, height] from bottom to top"),
       segments=may("count", "sides of the circle"), sweep=may("range", "[from, to] degrees, for part of a turn"),
       hollow=may("flag", "true: the profile is a closed outline away from the axis, turned into a ring"))
def turned(at, profile, segments=None, sweep=None, hollow=False) -> list[Surface]:
    profile = [(float(r), float(z)) for r, z in profile]
    if len(profile) < 2 or min(r for r, _ in profile) < 0:
        raise PieceError("profile needs two or more points with radius 0 or more")
    if hollow and (len(profile) < 3 or min(r for r, _ in profile) <= 0):
        raise PieceError("a hollow profile needs three or more points, all away from the axis")
    if profile[0][0] > 0 and not hollow:
        profile.insert(0, (0.0, profile[0][1]))
    if profile[-1][0] > 0 and not hollow:
        profile.append((0.0, profile[-1][1]))
    if sum(r0 * z1 - r1 * z0 for (r0, z0), (r1, z1) in zip(profile, profile[1:] + profile[:1])) <= 0:
        raise PieceError("profile must run from bottom to top")
    return [Surface(_spin(np.array(profile), at, segments, sweep))]


def _spin(profile: np.ndarray, at, segments, sweep) -> np.ndarray:
    """A closed [radius, height] outline spun round the axis."""
    count = _segments(profile[:, 0].max(), segments)
    start, end = sweep or (0.0, 360.0)
    if not 0 < end - start <= 360:
        raise PieceError("sweep must run forward, by at most 360 degrees")
    full = end - start == 360
    steps = max(1, round(count * (end - start) / 360))
    angles = np.radians(start + np.arange(steps if full else steps + 1) * (end - start) / steps)
    rings = [np.stack([profile[:, 0] * math.cos(a), profile[:, 0] * math.sin(a), profile[:, 1]], 1) + at for a in angles]
    return loft([snap(r) for r in rings], closed=full)


@piece("dome", "Part of a sphere, or a squashed one, with a shell thickness. `open: up` makes a dish.",
       at=need("point3", "centre of the rim"), radius=need("size", "radius of the rim"),
       rise=need("size", "height of the crown above the rim"), thickness=may("size", "shell thickness; solid if left out"),
       open=may("choice", "which way the hollow faces", "down", "up"), segments=may("count", "sides of the circle"),
       sweep=may("range", "[from, to] degrees, for half a dome"))
def dome(at, radius, rise, thickness=None, open="down", segments=None, sweep=None) -> list[Surface]:
    if rise > radius * 1.0001 or thickness is not None and thickness >= min(radius, rise):
        ball = None  # taller than a half sphere, or a thick shell: an ellipse
    else:
        ball = (radius**2 + rise**2) / (2 * rise)
    steps = max(4, _segments(radius, segments) // 4)

    def arc(r, h):
        if ball is None:
            t = np.linspace(0, math.pi / 2, steps + 1)
            return np.stack([r * np.cos(t), h * np.sin(t)], 1)
        size = ball - (radius - r)
        t = np.linspace(math.asin(max(-1.0, min(1.0, (ball - rise) / size))), math.pi / 2, steps + 1)
        return np.stack([size * np.cos(t), size * np.sin(t) - (ball - rise)], 1)

    outer = arc(radius, rise)
    if thickness is None:
        profile = np.concatenate([[[0.0, 0.0]], outer])
    else:
        if thickness >= min(radius, rise):
            raise PieceError("thickness must be smaller than the radius and the rise")
        profile = np.concatenate([outer, arc(radius - thickness, rise - thickness)[::-1]])
    profile[np.abs(profile) < 1e-9] = 0.0
    if open == "up":
        profile = np.stack([profile[:, 0], -profile[:, 1]], 1)[::-1]
    return [Surface(_spin(profile, at, segments, sweep))]


# -- walls and openings ------------------------------------------------------------

OPENING_FIELDS = {
    "at": need("length", "distance of the opening's centre from the start of the wall"),
    "sill": need("length", "height of its bottom edge"),
    "width": need("size", "clear width"),
    "height": need("size", "from the sill to the highest point"),
    "head": may("choice", "shape of the top", "flat", "round", "pointed", "segmental"),
    "rise": may("size", "height of the curved part, for a segmental or pointed head"),
    "fill": may("fill", "a door, shutter or pane set into it: {material, recess, thickness}"),
    "frame": may("frame", "a raised surround: {material, width, project}"),
}


def _opening(item) -> Polygon:
    half, x, sill, top = item["width"] / 2, item["at"], item["sill"], item["sill"] + item["height"]
    head = item.get("head", "flat")
    if head == "flat":
        return rectangle(x - half, sill, x + half, top)
    rise = half if head == "round" else item.get("rise", half * (1.7 if head == "pointed" else 0.35))
    if rise > item["height"] + 1e-9:
        raise PieceError(f"the {head} head of the opening at {x:g} is taller than the opening")
    if head == "pointed":
        if rise < half:
            raise PieceError("a pointed head must rise at least half the width")
        r = (half**2 + rise**2) / (2 * half)
        t = np.linspace(0, math.asin(min(1.0, rise / r)), 9)
        right = np.stack([x + half - r + r * np.cos(t), top - rise + r * np.sin(t)], 1)
        curve = np.concatenate([right, (right[:-1] * [-1, 1] + [2 * x, 0])[::-1]])
    else:
        r = (half**2 + rise**2) / (2 * rise)
        t0 = math.asin(max(-1.0, (r - rise) / r))
        t = np.linspace(t0, math.pi - t0, 17)
        curve = np.stack([x + r * np.cos(t), top - r + r * np.sin(t)], 1)
    return Polygon([(x - half, sill), (x + half, sill), *map(tuple, curve)]).buffer(0)


@piece("wall", "A straight wall, seen from its right-hand side, with doors, windows and arches cut through it.",
       from_=need("point2", "start [x, y] of the outer face"), to=need("point2", "end [x, y] of the outer face"),
       thickness=need("size", "goes to the left of the direction from `from` to `to`"),
       base=need("length", "height of the foot"), top=need("top", "height, or [[along, height], ...] for a gable or a ruin"),
       openings=may("openings", "holes through the wall"))
def wall(from_, to, thickness, base, top, openings=()) -> list[Surface]:
    start = np.array([*from_, 0.0])
    u = _unit(np.subtract(to, from_))
    length = math.dist(from_, to)
    u = np.array([*u, 0.0])
    inward = np.cross(UP, u)
    line = [(0.0, top), (length, top)] if isinstance(top, (int, float)) else [tuple(p) for p in top]
    if any(b[0] < a[0] for a, b in zip(line, line[1:])) or line[0][0] < 0 or line[-1][0] > length + 1e-6:
        raise PieceError("the points of `top` must run from the start of the wall to its end")
    if min(z for _, z in line) < base:
        raise PieceError("top must be above base")
    face = Polygon([(line[0][0], base), (line[-1][0], base), *line[::-1]]).buffer(0)
    out = []
    cut = face
    for item in openings:
        hole = _opening(item)
        if not face.buffer(1e-6).contains(hole):
            raise PieceError(f"the opening at {item['at']:g} reaches outside the wall")
        cut = cut.difference(hole)
        for key, default in (("fill", 0.06), ("frame", 0.06)):
            extra = item.get(key)
            if not extra:
                continue
            if key == "fill":
                deep, thick, shape = extra.get("recess", thickness / 2), extra.get("thickness", default), hole
            else:
                deep, thick = -extra.get("project", default), extra.get("project", default)
                x0, z0, x1, z1 = hole.bounds
                # Open at the foot: a surround stands on the sill.
                shape = hole.buffer(extra["width"], join_style="mitre").difference(hole).intersection(
                    rectangle(x0 - 9e3, z0, x1 + 9e3, z1 + 9e3))
            far = start + inward * (deep + thick)
            out.append(Surface(tidy(extrude(shape, far, u, UP, thick)), extra.get("material")))
    solid = extrude(cut, start + inward * thickness, u, UP, thickness)
    return [Surface(tidy(solid)), *out]


@piece("battlement", "A row of merlons along a wall top.",
       from_=need("point2", "start [x, y] of the outer face"), to=need("point2", "end of the outer face"),
       base=need("length", "height of the wall top"), height=need("size", "height of a merlon"),
       thickness=need("size", "goes to the left"), merlon=need("size", "width of a merlon"), gap=need("size", "space between"))
def battlement(from_, to, base, height, thickness, merlon, gap) -> list[Surface]:
    length = math.dist(from_, to)
    if merlon > length:
        raise PieceError("a merlon is wider than the wall")
    count = max(1, round((length + gap) / (merlon + gap)))
    space = (length - count * merlon) / (count - 1) if count > 1 else 0.0
    if space < 0:
        count, space = count - 1, (length - (count - 1) * merlon) / max(count - 2, 1)
    u = np.array([*_unit(np.subtract(to, from_)), 0.0])
    start = np.array([*from_, 0.0]) + np.cross(UP, u) * thickness
    return [Surface(tidy(extrude(rectangle(i * (merlon + space), base, i * (merlon + space) + merlon, base + height),
                                 start, u, UP, thickness))) for i in range(count)]


# -- columns, mouldings, stairs ------------------------------------------------------

@piece("column", "A column with a base block and a capital, round or square.",
       at=need("point3", "centre of its foot"), height=need("size", "total height"), radius=need("size", "of the shaft at the foot"),
       top_radius=may("size", "of the shaft at the top"), shape=may("choice", "section of the shaft", "round", "square"),
       plinth=may("length", "height of the base block; 0 for none"), capital=may("length", "height of the capital; 0 for none"))
def column(at, height, radius, top_radius=None, shape="round", plinth=None, capital=None) -> list[Surface]:
    top_radius = top_radius or radius * (0.85 if shape == "round" else 1.0)
    plinth = radius * 0.6 if plinth is None else plinth
    capital = radius * 0.9 if capital is None else capital
    if plinth + capital >= height:
        raise PieceError("the base and capital leave no room for the shaft")
    x, y, z = at
    out = []
    if shape == "square":
        def ring(r, h):
            return np.array([[x - r, y - r, h], [x + r, y - r, h], [x + r, y + r, h], [x - r, y + r, h]])
        out.append(Surface(loft([ring(radius, z + plinth), ring(top_radius, z + height - capital)])))
    else:
        out += turned([x, y, z], [[radius * 1.18, plinth], [radius * 1.18, plinth + radius * 0.22],
                                  [radius, plinth + radius * 0.3], [top_radius, height - capital]])
    if plinth:
        r = radius * 1.35
        out += box([x - r, y - r, z], [x + r, y + r, z + plinth])
    if capital:
        r = top_radius * 1.4
        out += turned([x, y, z], [[top_radius, height - capital], [top_radius * 1.3, height - capital * 0.45]])
        out += box([x - r, y - r, z + height - capital * 0.45], [x + r, y + r, z + height])
    return out


@piece("moulding", "A profile run along a line on plan, mitred at the corners: cornices, plinths, string courses, kerbs.",
       path=need("points2", "corners [x, y]; the profile sticks out to the right of the line"),
       base=need("length", "height of the profile's zero"),
       profile=need("points2", "[out, up] corners in order"), closed=may("flag", "join the end to the start"))
def moulding(path, base, profile, closed=False) -> list[Surface]:
    pts = snap(path)
    shape = Polygon(profile)
    if not shape.is_valid or shape.area < 1e-6:
        raise PieceError("the profile crosses itself or has no area")
    prof = np.array(profile, float)
    rings = []
    count = len(pts)
    for i, here in enumerate(pts):
        before = pts[i - 1] if i or closed else None
        after = pts[(i + 1) % count] if i < count - 1 or closed else None
        dirs = [_unit(d) for d in ((here - before) if before is not None else None,
                                   (after - here) if after is not None else None) if d is not None]
        normals = [np.array([d[1], -d[0]]) for d in dirs]
        n = sum(normals) / max(1 + normals[0] @ normals[-1], 0.15) if len(normals) == 2 else normals[0]
        rings.append(snap(np.c_[here + prof[:, :1] * n, base + prof[:, 1]]))
    return [Surface(loft(rings, closed=closed))]


@piece("stairs", "A straight flight, solid down to `base`. Climbs along +y from `at`.",
       at=need("point3", "middle of the foot of the first riser"), width=need("size", "width at the top"),
       steps=need("count", "number of risers"), rise=need("size", "height climbed"), run=need("size", "length on plan"),
       left=may("length", "how much wider the foot is on the left"), right=may("length", "how much wider on the right"))
def stairs(at, width, steps, rise, run, left=0.0, right=0.0) -> list[Surface]:
    x, y, z = at
    going, riser = run / steps, rise / steps
    out = []
    for i in range(steps):
        wider = 1 - i / max(steps - 1, 1)
        # Each tread is a full-depth layer lying on the one below.
        out += box([x - width / 2 - left * wider, y + i * going, z + i * riser],
                   [x + width / 2 + right * wider, y + run, z + (i + 1) * riser])
    return out


# -- roofs -------------------------------------------------------------------------

@piece("roof", "A roof over a rectangle. Heights are of its upper surface; `eave` is above the wall line.",
       from_=need("point2", "lowest corner of the walls"), to=need("point2", "highest corner of the walls"),
       kind=need("choice", "form", "gable", "hip", "shed", "barrel"), eave=need("length", "height above the walls"),
       ridge=need("length", "height of the highest line"), along=may("choice", "direction of the ridge", "x", "y"),
       overhang=may("length", "reach past the eaves"), verge=may("length", "reach past the ends of a ridge"),
       thickness=may("size", "measured straight down"),
       low=may("choice", "low side of a shed roof", "x0", "x1", "y0", "y1"),
       tiles=may("tiles", "raised rows of barrel tiles: {spacing, material}"))
def roof(from_, to, kind, eave, ridge, along="x", overhang=0.0, verge=None, thickness=0.15, low="y0", tiles=None) -> list[Surface]:
    (x0, y0), (x1, y1) = from_, to
    if not (x1 > x0 and y1 > y0):
        raise PieceError("every number in `to` must be greater than the one in `from`")
    if ridge <= eave:
        raise PieceError("ridge must be above eave")
    verge = overhang if verge is None else verge
    if kind == "shed":
        along = "x" if low[0] == "y" else "y"
    # Worked out with the ridge along s and the slope along t, then turned back.
    s0, s1, t0, t1 = (x0, x1, y0, y1) if along == "x" else (y0, y1, x0, x1)
    half = (t1 - t0) / 2 if kind != "shed" else t1 - t0
    slope = (ridge - eave) / half
    drop = eave - overhang * slope
    mid = (t0 + t1) / 2
    a, b, c, d = s0 - verge, s1 + verge, t0 - overhang, t1 + overhang
    if kind == "gable":
        facets = [[(a, c, drop), (b, c, drop), (b, mid, ridge), (a, mid, ridge)],
                  [(b, d, drop), (a, d, drop), (a, mid, ridge), (b, mid, ridge)]]
    elif kind == "shed":
        top = ridge + overhang * slope
        facets = [[(a, c, drop), (b, c, drop), (b, d, top), (a, d, top)]]
        if low[1] == "1":
            facets = [[(b, d, drop), (a, d, drop), (a, c, top), (b, c, top)]]
    elif kind == "hip":
        a, b = s0 - overhang, s1 + overhang
        reach = half + overhang
        if b - a < 2 * reach - 1e-6:
            raise PieceError("the ridge of a hip roof must run along the longer side")
        p, q = (a + reach, mid, ridge), (b - reach, mid, ridge)
        facets = [[(a, c, drop), (b, c, drop), q, p], [(b, d, drop), (a, d, drop), p, q],
                  [(b, c, drop), (b, d, drop), q], [(a, d, drop), (a, c, drop), p]]
    else:
        t = np.linspace(math.pi, 0, 17)
        ys, zs = mid + half * np.cos(t), eave + (ridge - eave) * np.sin(t)
        facets = [[(a, y, z), (b, y, z), (b, yy, zz), (a, yy, zz)] for y, z, yy, zz in zip(ys, zs, ys[1:], zs[1:])]
    flat = [snap(_without_repeats(f)) for f in facets]
    out = [Surface(_turn(_shell(flat, thickness), along))]
    if tiles:
        out.append(Surface(_turn(_tile_rows(flat, tiles.get("spacing", 0.25)), along), tiles.get("material")))
    return out


def _without_repeats(corners):
    return [p for i, p in enumerate(corners) if math.dist(p, corners[i - 1]) > 1e-6]


def _turn(tris: np.ndarray, along: str) -> np.ndarray:
    """From ridge-along-s back to x and y. Swapping two axes mirrors, so the corners are reversed."""
    return tris if along == "x" else tris[:, ::-1][..., [1, 0, 2]]


def _shell(facets: list[np.ndarray], thickness: float) -> np.ndarray:
    """Facets that meet edge to edge, given a thickness straight down."""
    down = np.array([0, 0, thickness])
    edges = {}
    out = []
    for facet in facets:
        fan = np.array([[facet[0], facet[i], facet[i + 1]] for i in range(1, len(facet) - 1)])
        out += [fan, fan[:, ::-1] - down]
        for p, q in zip(facet, np.roll(facet, -1, axis=0)):
            if edges.pop((tuple(q), tuple(p)), None) is None:
                edges[tuple(p), tuple(q)] = (p, q)
    for p, q in edges.values():
        out.append(np.array([[p, p - down, q - down], [p, q - down, q]]))
    return tidy(np.concatenate(out))


def _tile_rows(facets: list[np.ndarray], spacing: float) -> np.ndarray:
    """Half-round ribs running up each slope."""
    out = []
    section = np.array([(math.cos(t) * 0.36, math.sin(t) * 0.3) for t in np.linspace(0, math.pi, 5)]) * spacing
    for facet in facets:
        normal = _unit(np.cross(facet[1] - facet[0], facet[2] - facet[0]))
        level = _unit(np.cross(UP, normal)) if math.hypot(*normal[:2]) > 1e-6 else np.array([1.0, 0, 0])
        up = np.cross(normal, level)
        o = facet[0]
        shape = Polygon([((p - o) @ level, (p - o) @ up) for p in facet])
        x0, y0, x1, y1 = shape.bounds
        count = max(1, round((x1 - x0) / spacing))
        for i in range(count):
            x = x0 + (i + 0.5) * (x1 - x0) / count
            line = LineString([(x, y0 - 1), (x, y1 + 1)]).intersection(shape)
            if line.length < spacing / 2:
                continue
            _, low, _, high = line.bounds
            rings = [o + (x + section[:, :1]) * level + y * up + section[:, 1:] * normal for y in (low, high)]
            out.append(loft([snap(r) for r in rings]))
    return np.concatenate(out)


# -- steel, timber and rope ----------------------------------------------------------

def _tube(points: np.ndarray, section: np.ndarray) -> np.ndarray:
    """A section carried along a line in space."""
    points = np.asarray(points, float)
    rings = []
    side = None
    for i, p in enumerate(points):
        d = _unit(points[min(i + 1, len(points) - 1)] - points[max(i - 1, 0)])
        if side is None:
            side = np.cross(UP, d) if abs(d[2]) < 0.999 else np.array([1.0, 0, 0])
        side = _unit(side - (side @ d) * d)
        up = np.cross(d, side)
        rings.append(p + section[:, :1] * side + section[:, 1:] * up)
    return loft(rings)


def _bar(a, b, width: float, height: float | None = None) -> np.ndarray:
    w, h = width / 2, (height or width) / 2
    return _tube([a, b], np.array([[-w, -h], [w, -h], [w, h], [-w, h]]))


def _brace(a, b, width: float) -> np.ndarray:
    """A thin bar of a lattice. Three sides: there are hundreds, and nobody sees the fourth."""
    return _tube([a, b], np.array([[-0.5, -0.4], [0.5, -0.4], [0.0, 0.6]]) * width)


@piece("beam", "A straight or bent bar through points in space.",
       points=need("points3", "two or more points [x, y, z] along its middle"),
       width=may("size", "for a square or rectangular bar"), height=may("size", "same as the width if left out"),
       radius=may("size", "for a round bar"))
def beam(points, width=None, height=None, radius=None) -> list[Surface]:
    if (width is None) == (radius is None):
        raise PieceError("give either width or radius")
    if radius:
        return [Surface(_tube(points, _circle(radius, 6 if radius < 0.1 else _segments(radius, None))))]
    w, h = width / 2, (height or width) / 2
    return [Surface(_tube(points, np.array([[-w, -h], [w, -h], [w, h], [-w, h]])))]


@piece("cable", "A rope or cable between two points.",
       from_=need("point3", "one end"), to=need("point3", "other end"), radius=need("size", "of the cable"),
       sag=may("length", "how far its middle hangs below the straight line"))
def cable(from_, to, radius, sag=0.0) -> list[Surface]:
    t = np.linspace(0, 1, 13 if sag else 2)[:, None]
    points = np.asarray(from_, float) * (1 - t) + np.asarray(to, float) * t
    points[:, 2] -= 4 * sag * (t * (1 - t))[:, 0]
    return [Surface(_tube(points, _circle(radius, 6)))]


@piece("truss", "A lattice of bars between two points: towers, bridge girders, masts, booms.",
       from_=need("point3", "middle of one end"), to=need("point3", "middle of the other end"),
       width=need("size", "across the section at the start"), end_width=may("size", "across the section at the end"),
       height=may("size", "section height, if not square"), bays=need("count", "panels along its length"),
       chord=need("size", "thickness of the main bars"), brace=need("size", "thickness of the bracing"),
       sides=may("count", "3 for a triangular section, 4 for a square one"),
       pattern=may("choice", "bracing", "x", "zigzag"))
def truss(from_, to, width, bays, chord, brace, end_width=None, height=None, sides=4, pattern="x") -> list[Surface]:
    if sides not in (3, 4):
        raise PieceError("sides must be 3 or 4")
    a, b = np.asarray(from_, float), np.asarray(to, float)
    d = _unit(b - a)
    side = _unit(np.cross(d, UP)) if abs(d[2]) < 0.999 else np.array([1.0, 0, 0])
    up = np.cross(side, d)
    end_width = end_width or width
    tall = (height or width) / width
    if sides == 4:
        corner = np.array([[-0.5, -0.5 * tall], [0.5, -0.5 * tall], [0.5, 0.5 * tall], [-0.5, 0.5 * tall]])
    else:
        corner = np.array([[-0.5, -tall * math.sqrt(3) / 6], [0.5, -tall * math.sqrt(3) / 6], [0, tall * math.sqrt(3) / 3]])
    frames = []
    for i in range(bays + 1):
        t = i / bays
        w = width * (1 - t) + end_width * t
        frames.append(a + (b - a) * t + corner[:, :1] * w * side + corner[:, 1:] * w * up)
    bars = [_bar(frames[0][k], frames[-1][k], chord) for k in range(sides)]
    for i, frame in enumerate(frames):
        for k in range(sides):
            j = (k + 1) % sides
            bars.append(_brace(frame[k], frame[j], brace))
            if i < bays:
                after = frames[i + 1]
                if pattern == "x" or (i + k) % 2 == 0:
                    bars.append(_brace(frame[k], after[j], brace))
                if pattern == "x" or (i + k) % 2:
                    bars.append(_brace(frame[j], after[k], brace))
    return [Surface(np.concatenate(bars))]


@piece("girder", "A lattice between an upper and a lower line, straight or curved: arched trusses, crane arms, ring girders.",
       top=need("points3", "points along the middle of the upper edge; end where you start for a ring"),
       bottom=need("points3", "points along the middle of the lower edge, one for each upper point"),
       width=may("size", "between its two faces; a single flat lattice if left out"),
       bays=need("count", "panels along its length"), chord=need("size", "thickness of the main bars"),
       brace=need("size", "thickness of the bracing"), bracing=may("choice", "bracing", "x", "zigzag"))
def girder(top, bottom, bays, chord, brace, width=None, bracing="zigzag") -> list[Surface]:
    top, bottom = np.asarray(top, float), np.asarray(bottom, float)
    if len(top) != len(bottom):
        raise PieceError("top and bottom need the same number of points")
    run = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(top, axis=0), axis=1))])
    if np.diff(run).min() < 1e-6:
        raise PieceError("two upper points in a row are the same")
    at = np.linspace(0, run[-1], bays + 1)
    upper, lower = (np.stack([np.interp(at, run, line[:, k]) for k in range(3)], 1) for line in (top, bottom))
    if np.linalg.norm(upper - lower, axis=1).min() < brace:
        raise PieceError("its upper and lower lines meet; keep them at least one brace apart")
    ring = np.allclose(top[0], top[-1])
    side = np.zeros((bays + 1, 3))
    for i in range(bays + 1):
        before, after = max(i - 1, 0), min(i + 1, bays)
        if ring and i in (0, bays):
            before, after = bays - 1, 1
        across = np.cross(upper[after] - upper[before], UP)
        if np.linalg.norm(across) < 1e-6:
            raise PieceError("must not run straight up; use a truss")
        side[i] = _unit(across)
    square = np.array([[-0.5, -0.5], [0.5, -0.5], [0.5, 0.5], [-0.5, 0.5]]) * chord
    faces = [(upper + side * s, lower + side * s) for s in ((-width / 2, width / 2) if width else (0.0,))]
    bars = [_tube(line, square) for face in faces for line in face]
    pairs = list(faces)
    if width:
        pairs += [(faces[0][0], faces[1][0]), (faces[0][1], faces[1][1])]
    for a, b in pairs:
        for i in range(bays + 1):
            if not (ring and i == bays):
                bars.append(_brace(a[i], b[i], brace))
            if i < bays:
                if bracing == "x" or i % 2 == 0:
                    bars.append(_brace(a[i], b[i + 1], brace))
                if bracing == "x" or i % 2:
                    bars.append(_brace(b[i], a[i + 1], brace))
    return [Surface(np.concatenate(bars))]
