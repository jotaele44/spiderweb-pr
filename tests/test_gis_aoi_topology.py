"""Cross-ring admission for requested AOIs, not source geometry rewriting."""

from __future__ import annotations

import pytest

from spiderweb import gis_query as gq


def box(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]


def polygon(*rings):
    return {"type": "Polygon", "coordinates": list(rings)}


def multi(*polygons):
    return {"type": "MultiPolygon", "coordinates": [p["coordinates"] for p in polygons]}


SHELL = box(0, 0, 10, 10)
HOLE = box(2, 2, 8, 8)
OUTSIDE = box(11, 11, 12, 12)
CROSSING = box(8, 8, 12, 12)
TOUCHING = box(0, 2, 3, 4)
NESTED = box(3, 3, 4, 4)
OVERLAPPING = box(5, 5, 9, 9)
CONCAVE = [[0, 0], [10, 0], [10, 10], [7, 10], [7, 3], [3, 3], [3, 10], [0, 10], [0, 0]]
# Both ends of a hole can be inside the concave shell, but an edge leaves it.
CONCAVE_CROSS = box(1, 5, 9, 6)
INVALID = [
    ("hole outside", polygon(SHELL, OUTSIDE)),
    ("hole crossing shell", polygon(SHELL, CROSSING)),
    ("hole touching shell", polygon(SHELL, TOUCHING)),
    ("nested holes", polygon(SHELL, HOLE, NESTED)),
    ("overlapping holes", polygon(SHELL, HOLE, OVERLAPPING)),
    ("coincident holes", polygon(SHELL, HOLE, list(reversed(HOLE)))),
    ("touching holes", polygon(SHELL, box(1, 1, 3, 3), box(3, 3, 5, 5))),
    ("concave shell exit", polygon(CONCAVE, CONCAVE_CROSS)),
    ("overlapping components", multi(polygon(SHELL), polygon(CROSSING))),
    ("contained components", multi(polygon(SHELL), polygon(NESTED))),
    ("equal components", multi(polygon(SHELL), polygon(list(reversed(SHELL))))),
    ("shared edge", multi(polygon(SHELL), polygon(box(10, 0, 11, 10)))),
    ("component point touch", multi(polygon(SHELL), polygon(box(10, 10, 11, 11)))),
    ("component crossing hole", multi(polygon(SHELL, HOLE), polygon(box(7, 7, 9, 9)))),
]
VALID = [
    ("separate holes", polygon(SHELL, box(1, 1, 3, 3), box(5, 5, 7, 7))),
    ("disjoint components", multi(polygon(SHELL), polygon(OUTSIDE))),
    ("component inside hole", multi(polygon(SHELL, HOLE), polygon(NESTED))),
    ("reversed winding", polygon(list(reversed(SHELL)), list(reversed(HOLE)))),
    ("concave shell", polygon(CONCAVE, box(1, 5, 2, 6))),
]


def parse(geometry):
    return gq.parse_geometry({"type": "polygon", "geojson": geometry})


@pytest.mark.parametrize(("name", "geometry"), INVALID, ids=[x[0] for x in INVALID])
def test_invalid_cross_ring_topology(name, geometry):
    with pytest.raises(gq.GisQueryError):
        parse(geometry)
    # Legacy producer parser remains untouched: no source data rewrite/admission.
    assert gq.feature_parts({"type": "Feature", "geometry": geometry}) is not None


@pytest.mark.parametrize(("name", "geometry"), VALID, ids=[x[0] for x in VALID])
def test_valid_cross_ring_topology(name, geometry):
    assert parse(geometry).polygons
    # Feature wrapper uses the same AOI validation.
    assert (
        parse({"type": "Feature", "geometry": geometry}).polygons
        == parse(geometry).polygons
    )


def test_island_inside_hole_and_inclusive_boundary_are_distinct():
    area = parse(multi(polygon(SHELL, HOLE), polygon(NESTED)))

    def contains(p):
        f = {"type": "Feature", "geometry": {"type": "Point", "coordinates": p}}
        return gq.intersects(gq.feature_parts(f), area)

    assert contains([1, 1])
    assert not contains([5, 5])
    assert contains([3.5, 3.5])
    assert contains([2, 4])  # established inclusive hole boundary
    assert not contains([11, 11])


def test_request_wide_vertex_budget_still_applies_across_members():
    import math

    def ring(n, offset):
        return [
            [offset + math.cos(i * 2 * math.pi / n), math.sin(i * 2 * math.pi / n)]
            for i in range(n)
        ]

    with pytest.raises(gq.GisQueryError, match="1024"):
        parse(multi(polygon(ring(513, 0)), polygon(ring(512, 4))))
