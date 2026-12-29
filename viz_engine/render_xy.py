"""Top-down (planimetric) map view."""

from __future__ import annotations

import math
from typing import Any, Iterator

from . import dem as demlib
from .frame import LINK_STYLE
from .png import grey_png
from .snapshot import Snapshot
from .svg import Svg
from .validate import check_extent_coverage, evidence_of

MAX_TERRAIN_CELLS = 1_000_000
LAYER_ORDER = ["terrain", "waterbody", "areas", "hydro_network", "wells", "connections"]


def default_layers(snap: Snapshot) -> list[str]:
    """Every layer kind present in the snapshot; terrain only when there is a DEM."""
    kinds = {d.get("kind") for d in snap.layers.values()}
    return [
        k
        for k in LAYER_ORDER
        if k == "terrain" and "raster_dem" in kinds or k != "terrain" and k in kinds
    ]


UNKNOWN_STYLE = ("#ffffff", "#888888")


def _vertices(coords: Any) -> Iterator[Any]:
    if isinstance(coords[0], (int, float)):
        yield coords
    else:
        for part in coords:
            yield from _vertices(part)


def visible(feature: dict[str, Any], date: str | None) -> bool:
    obs = (feature.get("properties") or {}).get("observation_date")
    return date is None or obs is None or obs == date


def render_xy(
    snap: Snapshot, config: dict[str, Any], render_id: str, issues: list[dict[str, Any]]
):
    w, s, e, n = config.get("extent") or snap.manifest["extent"]
    layers = config.get("layers") or default_layers(snap)
    date = config.get("date")
    width = int(config.get("width", 800))
    net = snap.layer("hydro_network")
    line_width = 2.0 if len((net or {}).get("features", [])) <= 500 else 0.7
    lat0 = (s + n) / 2
    map_h = round(width * (n - s) / ((e - w) * math.cos(math.radians(lat0))))
    top, left, bottom = 30, 10, 130
    svg = Svg(width + 2 * left, map_h + top + bottom)
    svg.map_area = ((left, top, width, map_h), [w, s, e, n])
    steps = [
        "load snapshot (layer hashes verified)",
        "validate reference frames, identities, network, connections",
        f"project to equirectangular plane scaled by cos(lat0={lat0:.3f}); display only",
    ]

    def px(lon: float, lat: float) -> tuple[float, float]:
        return left + (lon - w) / (e - w) * width, top + (n - lat) / (n - s) * map_h

    def outside(coords: Any) -> bool:
        pts = list(_vertices(coords))
        lons, lats = [p[0] for p in pts], [p[1] for p in pts]
        return max(lons) < w or min(lons) > e or max(lats) < s or min(lats) > n

    extra: list[dict[str, Any]] = []
    svg.open_clip(left, top, width, map_h)
    dem = snap.layer("raster_dem")
    if "terrain" in layers:
        grid = [
            (w + (e - w) * i / 8, s + (n - s) * j / 8)
            for i in range(9)
            for j in range(9)
        ]
        extra += check_extent_coverage(snap, grid, "map extent")
    if "terrain" in layers and dem is not None:
        nr, nc = dem["nrows"], dem["ncols"]
        if nr * nc > MAX_TERRAIN_CELLS:
            raise ValueError(
                f"terrain is bounded to {MAX_TERRAIN_CELLS} cells; raster has {nr * nc}"
            )
        shade = demlib.hillshade(dem)
        # the outermost nodes have no 3x3 window; repeat their inner neighbour
        rows = [
            [shade[min(max(r, 1), nr - 2)][min(max(c, 1), nc - 2)] for c in range(nc)]
            for r in range(nr)
        ]
        dw, ds, de, dn = dem["bbox"]
        hx, hy = (de - dw) / (nc - 1) / 2, (dn - ds) / (nr - 1) / 2
        x0, y0 = px(dw - hx, dn + hy)  # a pixel is centred on its node
        x1, y1 = px(de + hx, ds - hy)
        svg.image(x0, y0, x1 - x0, y1 - y0, grey_png(rows))
        steps.append("hillshade: Horn method, azimuth 315, altitude 45")
    drawn: list[dict[str, Any]] = []

    def note(f: dict[str, Any], layer: dict[str, Any], style: str) -> None:
        drawn.append(
            {
                "id": f["id"],
                "layer_id": layer["layer_id"],
                "evidence": evidence_of(f),
                "style": style,
                "observation_date": (f.get("properties") or {}).get("observation_date"),
            }
        )

    beyond = 0
    for layer in snap.feature_layers():
        kind = layer["kind"]
        if kind not in layers:
            continue
        for f in layer["features"]:
            if not visible(f, date):
                continue
            ev, geom = evidence_of(f), f["geometry"]
            if outside(geom["coordinates"]):
                beyond += 1
                continue
            if kind == "waterbody":
                fill, stroke = (
                    UNKNOWN_STYLE if ev == "unknown" else ("#9ecae1", "#08519c")
                )
                parts = (
                    geom["coordinates"]
                    if geom["type"] == "MultiPolygon"
                    else [geom["coordinates"]]
                )
                for part in parts:
                    svg.rings(
                        [[px(*c) for c in ring] for ring in part],
                        fill,
                        stroke,
                        'fill-opacity="0.8" stroke-width="0.5"',
                    )
                note(f, layer, "polygon")
            elif kind == "areas":
                ring = [px(*c) for c in geom["coordinates"][0]]
                fill, stroke = (
                    UNKNOWN_STYLE if ev == "unknown" else ("#fdd0a2", "#c77700")
                )
                svg.polygon(
                    ring, fill, stroke, 'fill-opacity="0.35" stroke-dasharray="3 4"'
                )
                note(f, layer, "polygon")
            elif kind == "hydro_network":
                colour = "#888888" if ev == "unknown" else "#1f78b4"
                dash = None if ev in ("observed", "unknown") else LINK_STYLE[ev][1]
                svg.polyline(
                    [px(*c) for c in geom["coordinates"]], colour, line_width, dash
                )
                note(f, layer, "line")
            elif kind == "wells":
                x, y = px(*geom["coordinates"])
                fill, stroke = (
                    UNKNOWN_STYLE if ev == "unknown" else ("#fdae6b", "#7f2704")
                )
                svg.circle(x, y, 4, fill, stroke)
                svg.text(x + 6, y + 3, f["id"], 9)
                note(f, layer, "point")
            elif kind == "connections":
                colour, dash, shown = LINK_STYLE[ev]
                if shown:
                    svg.polyline([px(*c) for c in geom["coordinates"]], colour, 2, dash)
                note(f, layer, "link" if shown else "not_drawn")
    svg.close_clip()
    if beyond:
        steps.append(f"{beyond} feature(s) entirely outside the map extent not drawn")
    svg.footer_y = top + map_h + 20
    svg.title = config.get("title", "Top-down map")
    return svg, drawn, steps, extra
