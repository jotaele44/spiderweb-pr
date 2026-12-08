#!/usr/bin/env python3
"""Build the committed Puerto Rico route registry from a gazetteer ingest run.

Input: ``road_canonical_features.csv`` written by ``road_gazetteer_ingest.py``.
Output (under ``registry/roads/`` at the repo root):
  - ``pr_routes.json``           one record per route number (no geometry beyond bboxes)
  - ``pr_routes_manifest.json``  provenance, counts and the registry's SHA-256

Coverage: only road segments the source labels with a route number. A route missing
from the registry is unknown, not proof that it does not exist.

Stdlib only, so the build and its tests need no geospatial stack. Bounding boxes are
read from the WKT coordinate pairs (TIGER/OSM roads are (MULTI)LINESTRINGs in lon/lat).
The output is deterministic: records, municipios and keys are sorted and coordinates
rounded, so a rebuild from the same input is byte-identical.

Usage:
  python3 pipeline/build_route_registry.py --input data/reference/roads/processed/road_canonical_features.csv \\
      [--tiger-dir data/reference/roads/raw/tiger2025]
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

PKG = Path(__file__).resolve().parents[1]
REPO = PKG.parent


def _load_ingest_module():
    """Load the ingest module by path: the repo root has its own ``pipeline`` package,
    so ``import pipeline.road_gazetteer_ingest`` can resolve to the wrong one."""
    name = "_spiderweb_road_gazetteer_ingest"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, PKG / "pipeline" / "road_gazetteer_ingest.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


parse_route_ref = _load_ingest_module().parse_route_ref

SCHEMA_VERSION = "pr_route_v0_1"
OUT_DIR = REPO / "registry" / "roads"
MUNICIPIO_TABLE = REPO / "manifests" / "census_partnership_pr" / "municipio_universe.csv"
# The table above lost its accents (each non-ASCII letter became a space, and a trailing
# one was trimmed: "R o Grande", "Manat"). Names are repaired against the correctly
# encoded GNIS municipality names in the committed natural-features registry.
GNIS_NAMES_SOURCE = REPO / "registry" / "natural_features" / "pr_natural_features.json"
COORD_DECIMALS = 5  # ~1 m; bboxes are for "is this route near here", not survey work
MAX_NAME_VARIANTS = 5

_NUM = re.compile(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")

BBox = Tuple[float, float, float, float]


def wkt_bbox(wkt: str) -> Optional[BBox]:
    """Bounding box (min_lon, min_lat, max_lon, max_lat) of a 2-D WKT geometry."""
    nums = [float(n) for n in _NUM.findall(wkt or "")]
    if len(nums) < 2 or len(nums) % 2:
        return None
    xs, ys = nums[0::2], nums[1::2]
    return (min(xs), min(ys), max(xs), max(ys))


def merge_bbox(a: Optional[BBox], b: Optional[BBox]) -> Optional[BBox]:
    if a is None:
        return b
    if b is None:
        return a
    return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


def _round(b: Optional[BBox]) -> Optional[List[float]]:
    return None if b is None else [round(v, COORD_DECIMALS) for v in b]


def repair_name(lossy: str, known: Iterable[str]) -> str:
    """Restore accents lost as spaces ("R o Grande" -> "Río Grande"); unchanged if not unique."""
    pat = re.compile("^" + "(?: |.)".join(re.escape(p) for p in lossy.split(" ")) + ".?$")
    hits = sorted({k for k in known if pat.match(k)})
    return hits[0] if len(hits) == 1 else lossy


def load_municipio_names(path: Path = MUNICIPIO_TABLE, gnis_path: Path = GNIS_NAMES_SOURCE) -> Dict[str, str]:
    if not path.exists():
        return {}
    known: set = set()
    if gnis_path.exists():
        known = {f.get("municipality") for f in json.loads(gnis_path.read_text(encoding="utf-8"))["features"]} - {None, ""}
    with path.open(encoding="utf-8", newline="") as fh:
        return {row["code"]: repair_name(row["name"].replace(" Municipio", "").strip(), known)
                for row in csv.DictReader(fh)}


def build_records(rows: Iterable[Dict[str, str]], names: Dict[str, str]) -> List[Dict[str, object]]:
    by_route: Dict[str, Dict[str, object]] = {}
    for row in rows:
        rn = (row.get("route_number") or "").strip().upper()
        if not rn:
            continue
        rec = by_route.setdefault(rn, {"segments": 0, "bbox": None, "names": collections.Counter(), "munis": {}})
        bbox = wkt_bbox(row.get("geometry_wkt", ""))
        rec["segments"] += 1
        rec["bbox"] = merge_bbox(rec["bbox"], bbox)
        name = (row.get("canonical_name") or "").strip()
        if name:
            rec["names"][name] += 1
        geoid = (row.get("municipio_geoid") or "").strip()
        if geoid:
            m = rec["munis"].setdefault(geoid, {"segments": 0, "bbox": None})
            m["segments"] += 1
            m["bbox"] = merge_bbox(m["bbox"], bbox)

    def _sort_key(r: str) -> Tuple[int, str]:
        head = re.match(r"\d+", r)
        return (int(head.group()) if head else 0, r)

    out = []
    for rn in sorted(by_route, key=_sort_key):
        rec = by_route[rn]
        ref = parse_route_ref(f"PR-{rn}")
        out.append({
            "route_number": rn,
            "route_ref": f"PR-{rn}",
            "base_number": ref["base_number"],
            "suffix": ref["suffix"],
            "is_ramal": ref["is_ramal"],
            "route_number_band": ref["route_number_band"],
            "segment_count": rec["segments"],
            "bbox": _round(rec["bbox"]),
            "municipios": [
                {
                    "municipio_geoid": geoid,
                    "municipio_name": names.get(geoid, ""),
                    "segment_count": m["segments"],
                    "bbox": _round(m["bbox"]),
                }
                for geoid, m in sorted(rec["munis"].items())
            ],
            "name_variants": [n for n, _ in sorted(rec["names"].items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_NAME_VARIANTS]],
        })
    return out


def _dumps(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def _dumps_records(records: List[Dict[str, object]]) -> str:
    """One compact record per line: small, and diffs stay one line per changed route."""
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True, separators=(",", ":")) for r in records]
    return "[\n" + ",\n".join(lines) + "\n]\n"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_manifest(records: List[Dict[str, object]], registry_text: str, tiger_dir: Optional[Path]) -> Dict[str, object]:
    bands = collections.Counter(r["route_number_band"] for r in records)
    inputs = sorted(tiger_dir.glob("tl_2025_72*_roads.zip")) if tiger_dir and tiger_dir.exists() else []
    return {
        "dataset": "pr_routes",
        "version": SCHEMA_VERSION,
        "schema": "schemas/pr_route.schema.json",
        "source": "US Census Bureau TIGER/Line 2025 roads, Puerto Rico (public domain)",
        "source_files": {p.name: _sha256(p) for p in inputs},
        "source_file_count": len(inputs),
        "builder": "spiderweb_pr_road_name_gazetteer_ingest/pipeline/build_route_registry.py",
        "builder_sha256": _sha256(Path(__file__)),
        "parser": "spiderweb_pr_road_name_gazetteer_ingest/pipeline/road_gazetteer_ingest.py",
        "parser_sha256": _sha256(PKG / "pipeline" / "road_gazetteer_ingest.py"),
        "record_count": len(records),
        "segment_count": sum(r["segment_count"] for r in records),
        "multi_municipio_routes": sum(1 for r in records if len(r["municipios"]) > 1),
        "ramal_count": sum(1 for r in records if r["is_ramal"]),
        "by_band": dict(sorted(bands.items())),
        "coverage": "Only segments the source labels with a route number; not the complete DTOP network. "
                    "A route missing here is unknown, not proof that it does not exist.",
        "registry_path": "registry/roads/pr_routes.json",
        "registry_sha256": hashlib.sha256(registry_text.encode("utf-8")).hexdigest(),
    }


def build(input_csv: Path, out_dir: Path = OUT_DIR, tiger_dir: Optional[Path] = None,
          names: Optional[Dict[str, str]] = None) -> Dict[str, object]:
    with input_csv.open(encoding="utf-8", newline="") as fh:
        records = build_records(csv.DictReader(fh), load_municipio_names() if names is None else names)
    registry_text = _dumps_records(records)
    manifest = build_manifest(records, registry_text, tiger_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "pr_routes.json").write_text(registry_text, encoding="utf-8")
    (out_dir / "pr_routes_manifest.json").write_text(_dumps(manifest), encoding="utf-8")
    return manifest


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--input", required=True, help="road_canonical_features.csv from an ingest run")
    ap.add_argument("--out-dir", default=str(OUT_DIR))
    ap.add_argument("--tiger-dir", default=None, help="raw TIGER zips, to record their SHA-256 in the manifest")
    args = ap.parse_args(argv)
    m = build(Path(args.input), Path(args.out_dir), Path(args.tiger_dir) if args.tiger_dir else None)
    print(f"{m['record_count']} routes, {m['segment_count']} segments, {m['multi_municipio_routes']} multi-municipio -> {args.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
