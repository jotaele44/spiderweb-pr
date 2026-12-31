"""PNG of a finished engine SVG, drawn with matplotlib's Agg backend.

It reads the SVG that was written, so the two images hold the same shapes. It knows only
what ``svg.py`` can write: any other element or attribute raises instead of being dropped.
"""

from __future__ import annotations

import base64
import io
import re
import xml.etree.ElementTree as ET
from typing import Any

SCALE = 2
_NS = "{http://www.w3.org/2000/svg}"
_PAINT = {"fill", "stroke", "stroke-width", "stroke-dasharray", "fill-opacity"}
_KNOWN = {
    "rect": {"x", "y", "width", "height"} | _PAINT,
    "polyline": {"points"} | _PAINT,
    "polygon": {"points"} | _PAINT,
    "path": {"d", "fill-rule"} | _PAINT,
    "circle": {"cx", "cy", "r"} | _PAINT,
    "image": {"x", "y", "width", "height", "preserveAspectRatio", "href"},
    "text": {
        "x", "y", "font-family", "font-size", "fill", "font-weight", "opacity", "text-anchor",
    },
}  # fmt: skip


def _points(text: str) -> list[tuple[float, float]]:
    return [(float(x), float(y)) for x, y in (p.split(",") for p in text.split())]


def _signed_area(ring: list[tuple[float, float]]) -> float:
    return sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(ring, ring[1:] + ring[:1]))


def svg_to_png(svg: str, description: str, scale: int = SCALE) -> bytes:
    import matplotlib as mpl
    import numpy as np
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colors import to_rgba
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Circle, PathPatch, Rectangle
    from matplotlib.path import Path
    from PIL import Image

    root = ET.fromstring(svg)
    width, height = float(root.get("width", 0)), float(root.get("height", 0))

    def paint(a: dict[str, str]) -> dict[str, Any]:
        fill, stroke = a.get("fill", "none"), a.get("stroke", "none")
        dash = a.get("stroke-dasharray")
        return {
            "facecolor": to_rgba(
                fill, float(a.get("fill-opacity", 1)) if fill != "none" else 0
            ),
            "edgecolor": to_rgba(stroke),
            "linewidth": float(a.get("stroke-width", 1)) if stroke != "none" else 0,
            "linestyle": (
                (0, tuple(float(v) for v in dash.split())) if dash else "solid"
            ),
        }

    def outline(rings: list[list[tuple[float, float]]], a: dict[str, str]) -> Any:
        # Agg fills by winding: turn the holes the other way round from the outer ring
        points: list[tuple[float, float]] = []
        codes: list[int] = []
        for i, ring in enumerate(rings):
            if (_signed_area(ring) > 0) == (i > 0):
                ring = ring[::-1]
            points += [*ring, ring[0]]
            codes += [int(Path.MOVETO)] + [int(Path.LINETO)] * (len(ring) - 1)
            codes += [int(Path.CLOSEPOLY)]
        return PathPatch(Path(points, codes), **paint(a))

    settings = {**mpl.rcParamsDefault, "lines.scale_dashes": False}
    settings.pop("backend", None)
    with mpl.rc_context(settings):
        fig = Figure(figsize=(width / 72, height / 72), dpi=72 * scale)
        FigureCanvasAgg(fig)
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_axis_off()

        def draw(el: ET.Element, clip: Any) -> None:
            tag, a = el.tag.removeprefix(_NS), dict(el.attrib)
            if tag in ("metadata", "clipPath"):
                return
            if tag == "g":
                box = root.find(f"{_NS}clipPath/{_NS}rect")
                if a != {"clip-path": "url(#map)"} or box is None:
                    raise ValueError(f"SVG group not supported in PNG: {a}")
                x, y, w, h = (
                    float(box.get(k, 0)) for k in ("x", "y", "width", "height")
                )
                for child in el:
                    draw(child, (x, y, w, h))
                return
            unknown = set(a) - _KNOWN.get(tag, set())
            if tag not in _KNOWN or unknown:
                raise ValueError(f"SVG <{tag}> {sorted(unknown)} not supported in PNG")
            artist: Any
            if tag == "text":
                artist = ax.text(
                    float(a["x"]), float(a["y"]), el.text or "",
                    fontsize=float(a["font-size"]), family="DejaVu Sans Mono", color=a["fill"],
                    weight=a.get("font-weight", "normal"), alpha=float(a.get("opacity", 1)),
                    ha={"start": "left", "end": "right"}[a.get("text-anchor", "start")],
                    va="baseline", parse_math=False,
                )  # fmt: skip
            elif tag == "image":
                x, y, w, h = (float(a[k]) for k in ("x", "y", "width", "height"))
                data = base64.b64decode(a["href"].split(",", 1)[1])
                pixels = np.asarray(Image.open(io.BytesIO(data)).convert("RGBA"))
                artist = ax.imshow(
                    pixels,
                    extent=(x, x + w, y + h, y),
                    interpolation="nearest",
                    aspect="auto",
                )
            elif tag == "polyline":
                pts, p = _points(a["points"]), paint(a)
                artist = Line2D(
                    [q[0] for q in pts], [q[1] for q in pts],
                    color=p["edgecolor"], linewidth=p["linewidth"], linestyle=p["linestyle"],
                    solid_capstyle="butt", dash_capstyle="butt",
                )  # fmt: skip
                ax.add_line(artist)
            elif tag == "circle":
                centre = (float(a["cx"]), float(a["cy"]))
                artist = ax.add_patch(Circle(centre, float(a["r"]), **paint(a)))
            elif tag == "rect":
                corner = (float(a.get("x", 0)), float(a.get("y", 0)))
                size = float(a["width"]), float(a["height"])
                artist = ax.add_patch(Rectangle(corner, *size, **paint(a)))
            else:
                if tag == "polygon":
                    rings = [_points(a["points"])]
                else:
                    rings = [
                        _points(part.replace("L", "").strip())
                        for part in re.findall(r"M([^MZ]+)Z", a["d"])
                    ]
                artist = ax.add_patch(outline(rings, a))
            order[0] += 1
            artist.set_zorder(order[0])  # paint in document order, whatever the kind
            if clip:
                x, y, w, h = clip
                artist.set_clip_path(Rectangle((x, y), w, h, transform=ax.transData))
                artist.set_clip_on(True)  # text starts with clipping switched off

        order = [0]
        for child in root:
            draw(child, None)
        ax.set_xlim(0, width)
        ax.set_ylim(height, 0)
        out = io.BytesIO()
        fig.savefig(
            out, format="png", facecolor="white",
            metadata={"Software": None, "Description": description},
        )  # fmt: skip
    return out.getvalue()
