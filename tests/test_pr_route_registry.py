"""Committed Puerto Rico route registry (registry/roads/) and its builder."""

import csv
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")

REPO = Path(__file__).resolve().parents[1]
BUILDER = REPO / "spiderweb_pr_road_name_gazetteer_ingest" / "pipeline" / "build_route_registry.py"

# Loaded by path: the repo root's own ``pipeline`` package shadows the gazetteer's.
_spec = importlib.util.spec_from_file_location("_spiderweb_build_route_registry", BUILDER)
_builder = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _builder
_spec.loader.exec_module(_builder)
build = _builder.build
load_municipio_names = _builder.load_municipio_names
repair_name = _builder.repair_name
wkt_bbox = _builder.wkt_bbox

REGISTRY = REPO / "registry" / "roads" / "pr_routes.json"
MANIFEST = REPO / "registry" / "roads" / "pr_routes_manifest.json"
SCHEMA = json.loads((REPO / "schemas" / "pr_route.schema.json").read_text(encoding="utf-8"))
# Puerto Rico incl. Mona, Desecheo, Vieques and Culebra.
PR_EXTENT = (-68.0, 17.8, -65.2, 18.6)


@pytest.fixture(scope="module")
def routes():
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


def _by_number(routes):
    return {r["route_number"]: r for r in routes}


# ── builder ──────────────────────────────────────────────────────────────────

def test_wkt_bbox():
    assert wkt_bbox("LINESTRING (-66.1 18.2, -66.0 18.4)") == (-66.1, 18.2, -66.0, 18.4)
    assert wkt_bbox("MULTILINESTRING ((-66 18, -65.5 18.1), (-66.2 17.9, -66.1 18))") == (-66.2, 17.9, -65.5, 18.1)
    assert wkt_bbox("") is None


def test_repair_name_restores_lost_accents():
    known = {"Río Grande", "Manatí", "Juana Díaz", "Sabana Grande"}
    assert repair_name("R o Grande", known) == "Río Grande"
    assert repair_name("Manat", known) == "Manatí"
    assert repair_name("Juana D az", known) == "Juana Díaz"
    assert repair_name("Sabana Grande", known) == "Sabana Grande"
    assert repair_name("Nowhere", known) == "Nowhere"


def test_all_78_municipio_names_resolve():
    names = load_municipio_names()
    assert len(names) == 78
    assert names["72119"] == "Río Grande"
    assert names["72097"] == "Mayagüez"
    assert names["72091"] == "Manatí"


def test_build_groups_by_route_and_municipio(tmp_path):
    src = tmp_path / "road_canonical_features.csv"
    rows = [
        {"route_number": "3R", "canonical_name": "Pr- 3R", "municipio_geoid": "72119", "geometry_wkt": "LINESTRING (-65.8 18.3, -65.7 18.35)"},
        {"route_number": "3R", "canonical_name": "Pr- 3R", "municipio_geoid": "72119", "geometry_wkt": "LINESTRING (-65.75 18.32, -65.6 18.4)"},
        {"route_number": "191", "canonical_name": "Pr- 191", "municipio_geoid": "72103", "geometry_wkt": "LINESTRING (-65.8 18.2, -65.78 18.29)"},
        {"route_number": "191", "canonical_name": "Carr 191", "municipio_geoid": "72119", "geometry_wkt": "LINESTRING (-65.79 18.29, -65.76 18.37)"},
        {"route_number": "", "canonical_name": "Calle Luna", "municipio_geoid": "72119", "geometry_wkt": "LINESTRING (-65 18, -65 18)"},
    ]
    with src.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    names = {"72119": "Río Grande", "72103": "Naguabo"}
    m1 = build(src, tmp_path / "out", names=names)
    first = (tmp_path / "out" / "pr_routes.json").read_bytes()
    build(src, tmp_path / "out", names=names)
    assert (tmp_path / "out" / "pr_routes.json").read_bytes() == first, "build must be deterministic"

    recs = _by_number(json.loads(first))
    assert list(recs) == ["3R", "191"]
    ramal = recs["3R"]
    assert (ramal["is_ramal"], ramal["base_number"], ramal["route_number_band"]) == (True, "3", "primary_band")
    assert ramal["segment_count"] == 2 and ramal["bbox"] == [-65.8, 18.3, -65.6, 18.4]
    r191 = recs["191"]
    assert [m["municipio_name"] for m in r191["municipios"]] == ["Naguabo", "Río Grande"]
    assert r191["route_number_band"] == "secondary_band"
    assert r191["name_variants"] == ["Carr 191", "Pr- 191"]
    assert m1["record_count"] == 2 and m1["segment_count"] == 4
    validator = jsonschema.Draft7Validator(SCHEMA)
    for rec in recs.values():
        assert not list(validator.iter_errors(rec))


# ── committed registry ───────────────────────────────────────────────────────

def test_manifest_matches_registry():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert hashlib.sha256(REGISTRY.read_bytes()).hexdigest() == manifest["registry_sha256"]
    assert manifest["schema"] == "schemas/pr_route.schema.json"
    assert manifest["source_file_count"] == 78 == len(manifest["source_files"])


def test_registry_validates_and_counts(routes):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    validator = jsonschema.Draft7Validator(SCHEMA)
    assert [r["route_number"] for r in routes if list(validator.iter_errors(r))] == []
    assert len(routes) == manifest["record_count"]
    assert sum(r["segment_count"] for r in routes) == manifest["segment_count"]
    assert len({r["route_number"] for r in routes}) == len(routes)


def test_registry_spot_checks(routes):
    recs = _by_number(routes)
    geoids_52 = {m["municipio_geoid"] for m in recs["52"]["municipios"]}
    assert {"72127", "72113"} <= geoids_52, "PR-52 runs San Juan to Ponce"
    assert recs["3R"]["is_ramal"] is True
    assert {m["municipio_name"] for m in recs["191"]["municipios"]} >= {"Río Grande"}


def test_every_bbox_is_inside_puerto_rico(routes):
    lo_x, lo_y, hi_x, hi_y = PR_EXTENT
    for r in routes:
        for box in [r["bbox"]] + [m["bbox"] for m in r["municipios"]]:
            if box is None:
                continue
            assert lo_x <= box[0] <= box[2] <= hi_x and lo_y <= box[1] <= box[3] <= hi_y, r["route_ref"]
