"""The recipe format as a JSON schema, written out from the same tables the checks use."""

from __future__ import annotations

from .pieces import OPENING_FIELDS, PIECES, Field
from .recipe import CERTAINTIES, FORMAT, NESTED, PATTERNS

LENGTH = {"$ref": "#/$defs/length"}
ID = {"type": "string", "pattern": "^[a-z0-9]+(-[a-z0-9]+)*$"}
TEXT = {"type": "string", "minLength": 1}


def _list(item: dict, least: int, most: int | None = None) -> dict:
    return {"type": "array", "items": item, "minItems": least, **({"maxItems": most} if most else {})}


def _kind(field: Field) -> dict:
    kind = field.kind
    simple = {
        "length": LENGTH, "size": LENGTH, "number": {"type": "number"}, "flag": {"type": "boolean"}, "material": TEXT,
        "count": {"type": "integer", "minimum": 1, "maximum": 400}, "choice": {"enum": list(field.choices)},
        "point2": _list(LENGTH, 2, 2), "point3": _list(LENGTH, 3, 3), "range": _list({"type": "number"}, 2, 2),
        "points2": _list(_list(LENGTH, 2, 2), 2), "points3": _list(_list(LENGTH, 3, 3), 2),
        "rings2": _list(_list(_list(LENGTH, 2, 2), 3), 0),
        "top": {"anyOf": [LENGTH, _list(_list(LENGTH, 2, 2), 2)]}, "openings": _list({"$ref": "#/$defs/opening"}, 0),
    }
    out = simple[kind] if kind in simple else _object(NESTED[kind])
    return {**out, "description": field.help} if field.help else out


def _object(fields: dict[str, Field], extra: dict | None = None) -> dict:
    return {"type": "object", "additionalProperties": False, "required": [k for k, f in fields.items() if f.required],
            "properties": {k: _kind(f) for k, f in fields.items()} | (extra or {})}


COMMON = {
    "material": TEXT,
    "turn": {"type": "number", "description": "degrees anticlockwise, about `about`"},
    "about": _list(LENGTH, 2, 2),
    "move": _list(LENGTH, 3, 3),
    "mirror": {"type": "object", "additionalProperties": False, "properties": {"x": LENGTH, "y": LENGTH, "keep": {"type": "boolean"}}},
    "repeat": {"type": "object", "additionalProperties": False, "required": ["count"], "properties": {
        "count": {"type": "integer", "minimum": 1, "maximum": 400}, "step": _list(LENGTH, 3, 3),
        "around": _list(LENGTH, 2, 2), "angle": {"type": "number"}}},
}


def schema() -> dict:
    kinds = []
    for name, piece in PIECES.items():
        kind = _object(piece.fields, {"piece": {"const": name}, **COMMON})
        kinds.append({"title": name, "description": piece.help, **kind, "required": ["piece", *kind["required"]]})
    kinds.append({"title": "use", "description": "A component drawn here.", "type": "object", "additionalProperties": False,
                  "required": ["piece", "component"], "properties": {"piece": {"const": "use"}, "component": TEXT, **COMMON}})
    pieces = _list({"$ref": "#/$defs/piece"}, 1)
    unit = {"type": "number", "minimum": 0, "maximum": 1}
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "Model recipe",
        "description": "What a 3D model is made of and how each part is known. Written by `python -m model_builder schema`; do not edit.",
        "type": "object", "additionalProperties": False,
        "required": ["schema", "id", "name", "shows", "place", "sources", "materials", "parts"],
        "properties": {
            "schema": {"const": FORMAT}, "id": ID, "name": TEXT, "shows": TEXT, "notes": {},
            "place": {"type": "object", "additionalProperties": False, "required": ["lon", "lat", "heading", "ground"], "properties": {
                "lon": {"type": "number", "minimum": -180, "maximum": 180}, "lat": {"type": "number", "minimum": -90, "maximum": 90},
                "heading": {"type": "number", "description": "degrees clockwise from north that the model's +y points"},
                "ground": {**LENGTH, "description": "altitude of the model's zero height"}}},
            "sources": _list({"type": "object", "additionalProperties": False, "required": ["id", "title", "licence"],
                              "properties": {k: TEXT for k in ("id", "title", "url", "date", "licence")}}, 0),
            "materials": {"type": "object", "additionalProperties": {
                "type": "object", "additionalProperties": False, "required": ["colour"], "properties": {
                    "colour": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"}, "pattern": {"enum": list(PATTERNS)},
                    "scale": LENGTH, "roughness": unit, "metallic": unit}}},
            "components": {"type": "object", "additionalProperties": pieces},
            "parts": _list({"type": "object", "additionalProperties": False, "required": ["id", "name", "certainty", "pieces"], "properties": {
                "id": ID, "name": TEXT, "certainty": {"enum": list(CERTAINTIES)}, "sources": _list(TEXT, 0), "note": TEXT,
                "material": TEXT, "pieces": pieces}}, 1),
        },
        "$defs": {
            "length": {"description": "Metres as a number, or feet and inches as text: 12'-5 1/2", "type": ["number", "string"]},
            "opening": _object(OPENING_FIELDS), "piece": {"oneOf": kinds},
        },
    }
