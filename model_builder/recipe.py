"""Reads a model recipe: the JSON file that says what a model is made of and how each part is known.

A recipe is accepted or refused whole, with every problem listed. The format is
described in docs/MODEL_BUILDER.md.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .geometry import Surface, snap
from .pieces import OPENING_FIELDS, PIECES, Field, PieceError, may, need

FORMAT = "model_recipe_v1"
CERTAINTIES = ("measured", "sourced", "guessed")
PATTERNS = ("plain", "brick", "stone", "tile", "planks", "metal", "plaster", "weathered")
MAX_TRIANGLES = 60_000

FT = 0.3048
_TERM = re.compile(r"""^(?:(\d+(?:\.\d+)?)')?-?\s*(?:(\d+(?:\.\d+)?)?\s*(?:(\d+)/(\d+))?\s*"?)?$""")


class RecipeError(ValueError):
    """A recipe that was refused. `problems` lists every reason."""

    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems))
        self.problems = problems


def length(value: Any) -> float:
    """Metres from a number, or from feet and inches as drawings give them: 12'-5 1/2, 0'-9, 16'-8 + 4'."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"{value!r} is not a length")
    if not isinstance(value, str):
        if not math.isfinite(value):
            raise ValueError(f"{value!r} is not a length")
        return float(value)
    if not value.strip():
        raise ValueError("an empty text is not a length")
    total = 0.0
    for sign, term in re.findall(r"(^-?|\s[+-]\s)\s*((?:(?!\s[+-]\s).)+)", value.strip()):
        match = _TERM.match(term.strip())
        if not match or not any(match.groups()) or "'" not in term and '"' not in term:
            raise ValueError(f"{value!r} is not a length; write metres as a number, or feet and inches as 12'-5 1/2")
        feet, inches, top, bottom = match.groups()
        if bottom and int(bottom) == 0:
            raise ValueError(f"{value!r} divides by zero")
        size = float(feet or 0) * 12 + float(inches or 0) + (int(top) / int(bottom) if top else 0)
        total += (-1 if "-" in sign else 1) * size * FT / 12
    return total


# -- field kinds -------------------------------------------------------------------

FILL_FIELDS = {"material": need("material", ""), "recess": may("length", ""), "thickness": may("size", "")}
FRAME_FIELDS = {"material": may("material", ""), "width": need("size", ""), "project": may("size", "")}
TILE_FIELDS = {"spacing": may("size", ""), "material": may("material", "")}
NESTED = {"fill": FILL_FIELDS, "frame": FRAME_FIELDS, "tiles": TILE_FIELDS}


def _point(value, count: int) -> list[float]:
    if not isinstance(value, list) or len(value) != count:
        raise ValueError(f"needs {count} numbers")
    return [length(v) for v in value]


def _points(value, count: int, least: int) -> list[list[float]]:
    if not isinstance(value, list) or len(value) < least:
        raise ValueError(f"needs {least} or more points")
    return [_point(v, count) for v in value]


def _read(kind: str, value, choices, materials) -> Any:
    if kind == "length":
        return length(value)
    if kind == "size":
        size = length(value)
        if size <= 0:
            raise ValueError("must be greater than 0")
        return size
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("must be a number")
        return float(value)
    if kind == "count":
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 400:
            raise ValueError("must be a whole number from 1 to 400")
        return value
    if kind == "flag":
        if not isinstance(value, bool):
            raise ValueError("must be true or false")
        return value
    if kind == "choice":
        if value not in choices:
            raise ValueError(f"must be one of {', '.join(choices)}")
        return value
    if kind == "material":
        if value not in materials:
            raise ValueError(f"unknown material {value!r}")
        return value
    if kind in ("point2", "point3"):
        return _point(value, int(kind[-1]))
    if kind == "range":
        if not isinstance(value, list) or len(value) != 2:
            raise ValueError("needs two numbers")
        return [_read("number", v, (), materials) for v in value]
    if kind == "points3":
        return _points(value, 3, 2)
    if kind == "points2":
        return _points(value, 2, 2)
    if kind == "rings2":
        return [_points(ring, 2, 3) for ring in value]
    if kind == "top":
        return _points(value, 2, 2) if isinstance(value, list) else length(value)
    if kind == "openings":
        if not isinstance(value, list):
            raise ValueError("must be a list")
        return [read_fields(item, OPENING_FIELDS, materials, f"opening {i + 1}") for i, item in enumerate(value)]
    return read_fields(value, NESTED[kind], materials, kind)


def read_fields(raw, fields: dict[str, Field], materials, owner: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError(f"{owner} must be an object")
    problems = [f"unknown field {key!r}" for key in raw if key not in fields]
    problems += [f"needs {key!r}" for key, spec in fields.items() if spec.required and key not in raw]
    out = {}
    for key, value in raw.items():
        if key in fields:
            try:
                out[key] = _read(fields[key].kind, value, fields[key].choices, materials)
            except (ValueError, TypeError) as error:
                problems.append(f"{key}: {error}")
    if problems:
        raise ValueError(f"{owner}: " + ", ".join(problems))
    return out


# -- placing -----------------------------------------------------------------------

COMMON = ("material", "move", "turn", "about", "mirror", "repeat")
Matrix = np.ndarray


def _shift(x, y, z) -> Matrix:
    m = np.eye(4)
    m[:3, 3] = x, y, z
    return m


def _rotation(degrees: float, about) -> Matrix:
    a = math.radians(degrees)
    m = np.eye(4)
    m[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
    return _shift(*about, 0) @ m @ _shift(-about[0], -about[1], 0)


def placements(raw: dict) -> list[Matrix]:
    """Where copies go: turned, moved, mirrored, then repeated."""
    base = _shift(*_point(raw.get("move", [0, 0, 0]), 3)) @ _rotation(
        _read("number", raw.get("turn", 0), (), ()), _point(raw.get("about", [0, 0]), 2))
    copies = [base]
    if "mirror" in raw:
        spec = read_fields(raw["mirror"], {"x": may("length", ""), "y": may("length", ""), "keep": may("flag", "")}, (), "mirror")
        axes = [k for k in ("x", "y") if k in spec]
        if len(axes) != 1:
            raise ValueError("mirror: give x or y, the line to mirror across")
        axis = "xy".index(axes[0])
        flip = np.eye(4)
        flip[axis, axis] = -1
        flip[axis, 3] = 2 * spec[axes[0]]
        copies = ([base] if spec.get("keep", True) else []) + [flip @ base]
    if "repeat" in raw:
        spec = read_fields(raw["repeat"], {"count": need("count", ""), "step": may("point3", ""), "around": may("point2", ""),
                                          "angle": may("number", "")}, (), "repeat")
        if ("step" in spec) == ("around" in spec):
            raise ValueError("repeat: give either step, or around with an optional angle")
        if "step" in spec:
            moves = [_shift(*(np.array(spec["step"]) * i)) for i in range(spec["count"])]
        else:
            angle = spec.get("angle", 360 / spec["count"])
            moves = [_rotation(angle * i, spec["around"]) for i in range(spec["count"])]
        copies = [m @ c for m in moves for c in copies]
    return copies


def _place(surface: Surface, matrix: Matrix) -> Surface:
    tris = surface.tris @ matrix[:3, :3].T + matrix[:3, 3]
    if np.linalg.det(matrix[:3, :3]) < 0:
        tris = tris[:, ::-1]
    return Surface(snap(tris), surface.material)


# -- the recipe --------------------------------------------------------------------

@dataclass(frozen=True)
class Material:
    colour: tuple[float, float, float]
    pattern: str = "plain"
    #: Metres one repeat of the pattern covers.
    scale: float = 1.0
    roughness: float = 0.9
    metallic: float = 0.0


@dataclass
class Part:
    id: str
    name: str
    certainty: str
    sources: list[str]
    note: str
    surfaces: dict[str, np.ndarray]


@dataclass
class Model:
    raw: dict
    materials: dict[str, Material]
    parts: list[Part]

    @property
    def id(self) -> str:
        return self.raw["id"]

    def triangles(self) -> np.ndarray:
        return np.concatenate([t for part in self.parts for t in part.surfaces.values()])


PATTERN_SCALE = {"brick": 0.5, "stone": 1.6, "tile": 0.8, "planks": 0.8, "metal": 2.0, "plaster": 6.0}
_COLOUR = re.compile(r"^#[0-9a-fA-F]{6}$")
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TOP_FIELDS = {"schema", "id", "name", "shows", "place", "sources", "materials", "components", "parts", "notes"}


def _material(raw) -> Material:
    known = {"colour", "pattern", "scale", "roughness", "metallic"}
    if not isinstance(raw, dict) or set(raw) - known:
        raise ValueError(f"takes only {', '.join(sorted(known))}")
    colour = raw.get("colour")
    if not isinstance(colour, str) or not _COLOUR.match(colour):
        raise ValueError("colour must look like #d9c7a3")
    pattern = _read("choice", raw.get("pattern", "plain"), PATTERNS, ())
    unit = {k: _read("number", raw.get(k, d), (), ()) for k, d in (("roughness", 0.9), ("metallic", 0.0))}
    if any(not 0 <= v <= 1 for v in unit.values()):
        raise ValueError("roughness and metallic run from 0 to 1")
    rgb = tuple(int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return Material(rgb, pattern, _read("size", raw.get("scale", PATTERN_SCALE.get(pattern, 1.0)), (), ()), **unit)


def _text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_header(raw: dict) -> list[str]:
    problems = [f"unknown field {key!r}" for key in raw if key not in TOP_FIELDS]
    if raw.get("schema") != FORMAT:
        problems.append(f"schema must be {FORMAT!r}")
    if not isinstance(raw.get("id"), str) or not _ID.match(raw["id"]):
        problems.append("id must be lower-case words joined by hyphens")
    for key in ("name", "shows"):
        if not _text(raw.get(key)):
            problems.append(f"needs {key!r}")
    try:
        place = read_fields(raw.get("place"), {
            "lon": need("number", ""), "lat": need("number", ""), "heading": need("number", ""),
            "ground": need("length", "")}, (), "place")
        if not (-180 <= place["lon"] <= 180 and -90 <= place["lat"] <= 90):
            problems.append("place: lon or lat is out of range")
    except ValueError as error:
        problems.append(str(error))
    return problems


def build(raw: dict) -> Model:
    """Check a recipe and make its triangles. Raises RecipeError listing every problem."""
    if not isinstance(raw, dict):
        raise RecipeError(["a recipe must be a JSON object"])
    problems = _check_header(raw)

    known: set[str] = set()
    for i, source in enumerate(raw.get("sources") or []):
        extra = set(source) - {"id", "title", "url", "date", "licence"} if isinstance(source, dict) else {"?"}
        if extra or not all(_text(source.get(k)) for k in ("id", "title", "licence")):
            problems.append(f"source {i + 1} needs id, title and licence, and may have url and date")
        elif source["id"] in known:
            problems.append(f"source id {source['id']!r} is used twice")
        else:
            known.add(source["id"])

    materials: dict[str, Material] = {}
    for name, item in (raw.get("materials") or {}).items():
        try:
            materials[name] = _material(item)
        except ValueError as error:
            problems.append(f"material {name!r}: {error}")

    components = raw.get("components") or {}

    def make(item, owner: str, inherited: str | None, inside: tuple[str, ...] = ()) -> list[Surface]:
        if not isinstance(item, dict):
            raise ValueError(f"{owner}: must be an object")
        kind = item.get("piece")
        body = {k: v for k, v in item.items() if k not in COMMON and k != "piece"}
        material = item.get("material", inherited)
        if material is not None and material not in materials:
            raise ValueError(f"{owner}: unknown material {material!r}")
        if kind == "use":
            name = body.get("component")
            if set(body) != {"component"} or name not in components:
                raise ValueError(f"{owner}: `use` needs the name of a component")
            if name in inside:
                raise ValueError(f"{owner}: component {name!r} uses itself")
            surfaces = [s for i, part in enumerate(components[name])
                        for s in make(part, f"{owner} > {name} {i + 1}", material, (*inside, name))]
        elif kind in PIECES:
            fields = read_fields(body, PIECES[kind].fields, materials, f"{owner} ({kind})")
            if "from" in fields:
                fields["from_"] = fields.pop("from")
            surfaces = [Surface(s.tris, s.material or material) for s in PIECES[kind].build(**fields)]
        else:
            raise ValueError(f"{owner}: unknown piece {kind!r}; choose from {', '.join(PIECES)}, use")
        if any(s.material is None for s in surfaces):
            raise ValueError(f"{owner}: needs a material")
        try:
            return [_place(s, m) for m in placements(item) for s in surfaces]
        except (ValueError, TypeError) as error:
            raise ValueError(f"{owner}: {error}") from None

    parts: list[Part] = []
    used: set[str] = set()
    for i, item in enumerate(raw.get("parts") or []):
        owner = f"part {item.get('id', i + 1)!r}" if isinstance(item, dict) else f"part {i + 1}"
        extra = set(item) - {"id", "name", "certainty", "sources", "note", "material", "pieces"} if isinstance(item, dict) else {"?"}
        if extra:
            problems.append(f"{owner}: unknown field {', '.join(sorted(extra))}")
            continue
        if not isinstance(item.get("id"), str) or not _ID.match(item["id"]) or item["id"] in {p.id for p in parts}:
            problems.append(f"{owner}: needs its own id, in lower-case words joined by hyphens")
        if not _text(item.get("name")):
            problems.append(f"{owner}: needs a name")
        certainty, sources, note = item.get("certainty"), item.get("sources", []), item.get("note", "")
        if certainty not in CERTAINTIES:
            problems.append(f"{owner}: certainty must be one of {', '.join(CERTAINTIES)}")
        elif certainty == "guessed" and not _text(note):
            problems.append(f"{owner}: a guessed part needs a note saying what the guess rests on")
        elif certainty != "guessed" and not sources:
            problems.append(f"{owner}: a {certainty} part needs at least one source")
        problems += [f"{owner}: unknown source {s!r}" for s in sources if s not in known]
        used.update(sources)
        surfaces: dict[str, list[np.ndarray]] = {}
        if not item.get("pieces"):
            problems.append(f"{owner}: has no pieces")
        for j, entry in enumerate(item.get("pieces") or []):
            try:
                for surface in make(entry, f"{owner}, piece {j + 1}", item.get("material")):
                    surfaces.setdefault(surface.material, []).append(surface.tris)
            except (ValueError, TypeError) as error:
                text = str(error)
                problems.append(text if text.startswith("part") else f"{owner}, piece {j + 1} ({entry.get('piece')}): {text}")
        parts.append(Part(str(item.get("id")), str(item.get("name")), str(certainty), list(sources), note,
                          {name: np.concatenate(t) for name, t in surfaces.items()}))
    if not parts:
        problems.append("needs at least one part")
    problems += [f"source {s!r} is not used by any part" for s in sorted(known - used)]
    count = sum(len(t) for p in parts for t in p.surfaces.values())
    if count > MAX_TRIANGLES:
        problems.append(f"{count} triangles; the most is {MAX_TRIANGLES}")
    if problems:
        raise RecipeError(problems)
    return Model(raw, materials, parts)


def load(path: str | Path) -> Model:
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RecipeError([f"not valid JSON: {error}"]) from None
    return build(raw)


__all__ = ["Material", "Model", "Part", "PieceError", "RecipeError", "build", "length", "load"]
