"""Where a flat local scene sits on the globe.

A scene uses flat local metres (x east, y north, z up) from the south-west corner of its
DEM. This gives the 4x4 matrix that puts it in earth-centred coordinates, on the plane that
touches the ellipsoid at the middle of the DEM, and how far that flat plane is off.

Heights above PRVD02 or NAVD88 are used as if they were ellipsoidal: no geoid offset is
applied, so the scene is a visual aid and not a survey position.
"""

from __future__ import annotations

import math
from typing import Any

WGS84_A = 6378137.0
WGS84_E2 = 6.69437999014e-3
GEOID_OFFSET = "not_applied"
Vec = tuple[float, float, float]


def ecef(lon: float, lat: float) -> Vec:
    """Earth-centred position of a point on the WGS84 ellipsoid."""
    lam, phi = math.radians(lon), math.radians(lat)
    nu = WGS84_A / math.sqrt(1 - WGS84_E2 * math.sin(phi) ** 2)
    return (
        nu * math.cos(phi) * math.cos(lam),
        nu * math.cos(phi) * math.sin(lam),
        nu * (1 - WGS84_E2) * math.sin(phi),
    )


def place(bbox: list[float], mx: float, my: float) -> dict[str, Any]:
    """Matrix (column-major, as glTF and 3D Tiles use) for local metres ``mx``/``my`` per degree."""
    w, s, e, n = bbox
    lon, lat = (w + e) / 2, (s + n) / 2
    lam, phi = math.radians(lon), math.radians(lat)
    east = (-math.sin(lam), math.cos(lam), 0.0)
    north = (
        -math.sin(phi) * math.cos(lam),
        -math.sin(phi) * math.sin(lam),
        math.cos(phi),
    )
    up = (math.cos(phi) * math.cos(lam), math.cos(phi) * math.sin(lam), math.sin(phi))
    centre = ecef(lon, lat)
    cx, cy = (lon - w) * mx, (lat - s) * my
    origin = [centre[i] - east[i] * cx - north[i] * cy for i in range(3)]
    error = 0.0
    for a in (w, lon, e):
        for b in (s, lat, n):
            x, y = (a - w) * mx, (b - s) * my
            flat = [origin[i] + east[i] * x + north[i] * y for i in range(3)]
            error = max(error, math.dist(flat, ecef(a, b)))
    return {
        "center": [lon, lat],
        "transform": [*east, 0.0, *north, 0.0, *up, 0.0, *origin, 1.0],
        "flat_plane_error_m": round(error, 2),
        "geoid_offset": GEOID_OFFSET,
    }
