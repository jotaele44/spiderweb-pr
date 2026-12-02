"""
EarthGPT — Spiderweb satellite anomaly detection engine.

v5.1.0: 5-layer pipeline (tile-local scoring + neighbor-aware seam scoring +
seam chain building + corridor graph + terrain-filtered ranked targets)
with the Spiderweb imagery provider bridge.

Every sub-module import below is guarded, so one failure (requests, numpy or
Pillow missing on iOS, provider stack unavailable) does not poison the whole
package. ``__all__`` lists only the names that actually imported, and
``IMPORT_ERRORS`` records why any sub-module did not.

Public API surface:
  analyze_node()                  Core tile analysis
  fetch_tile_for_analysis()       Provider-routed tile fetch (osm | gibs | sentinelhub)
  fetch_tile_xy_with_provenance() Same, returning (image, provider_used)
  build_seam_graph()              Neighbor-aware seam detection (alias: detect_seams)
  build_seam_chains()             Seam chain building (alias: build_chains)
  build_corridor_graph()          Corridor candidates (= build_corridor_candidates)
  run_target_ranker()             Multi-layer ranked target list
"""

# The imports below are re-exports; __all__ is computed at the bottom from the
# names that actually imported, which ruff cannot see statically.
# ruff: noqa: F401

from __future__ import annotations

__version__ = "5.1.0"
__author__ = "Spiderweb-PR / EarthGPT"

# ── Always-available helpers (stdlib only) ────────────────────────────────────
from .log_utils import error, log, warn
from .tile_utils import lat_lon_to_tile, node_id_for, tile_bbox, tile_center

#: Optional sub-modules that failed to import, mapped to the error. requests,
#: Pillow and numpy may be absent (e.g. on iOS), so these imports must not
#: break the package; the names they would provide are left out of __all__.
#: Look here first when an expected name is missing from ``earthgpt``.
IMPORT_ERRORS: dict[str, str] = {}


def _import_failed(module: str, exc: Exception) -> None:
    IMPORT_ERRORS[module] = f"{type(exc).__name__}: {exc}"


# ── Core pipeline (needs requests via tiles.py) ───────────────────────────────
try:
    from .pipeline import analyze_node
except Exception as exc:
    _import_failed("pipeline", exc)

# ── Metrics ───────────────────────────────────────────────────────────────────
try:
    from .metrics import compute_node_metrics, compute_single_metrics
except Exception as exc:
    _import_failed("metrics", exc)

# ── Imagery provider bridge ───────────────────────────────────────────────────
# Routes fetches through GIBS / Sentinel Hub when EARTHGPT_TILE_PROVIDER is set.
try:
    from .tiles_provider import (
        fetch_tile_for_analysis,
        fetch_tile_xy_for_analysis,
        fetch_tile_xy_with_provenance,
        provider_name,
    )
except Exception as exc:
    _import_failed("tiles_provider", exc)

# ── OSM tile fetch (legacy / iOS fallback) ────────────────────────────────────
try:
    from .tiles import fetch_tile_rgb, fetch_tile_rgb_xy
except Exception as exc:
    _import_failed("tiles", exc)

# ── Seam detection (Layer 2) ──────────────────────────────────────────────────
try:
    from .seam_graph import build_seam_graph

    detect_seams = build_seam_graph  # vNext compat alias
except Exception as exc:
    _import_failed("seam_graph", exc)

# ── Seam chain building (Layer 3) ─────────────────────────────────────────────
try:
    from .seam_chain import build_seam_chains

    build_chains = build_seam_chains  # compat alias
except Exception as exc:
    _import_failed("seam_chain", exc)

# ── Corridor graph (Layer 4) ──────────────────────────────────────────────────
try:
    from .corridor_graph import build_corridor_candidates

    build_corridor_graph = build_corridor_candidates  # compat aliases
    extract_corridors = build_corridor_candidates
except Exception as exc:
    _import_failed("corridor_graph", exc)

# ── Target ranking (Layer 5) ──────────────────────────────────────────────────
try:
    from .target_ranker import run_target_ranker
except Exception as exc:
    _import_failed("target_ranker", exc)

try:
    from .ranking import rank_candidates
except Exception as exc:
    _import_failed("ranking", exc)

# ── Propagation / refinement ──────────────────────────────────────────────────
try:
    from .propagation import propagate_scores
except Exception as exc:
    _import_failed("propagation", exc)

# ── I/O utilities ─────────────────────────────────────────────────────────────
try:
    from .io_utils import read_jsonl, write_jsonl
except Exception as exc:
    _import_failed("io_utils", exc)

_PUBLIC_NAMES = (
    "__version__",
    "analyze_node",
    "compute_node_metrics",
    "compute_single_metrics",
    "fetch_tile_for_analysis",
    "fetch_tile_xy_for_analysis",
    "fetch_tile_xy_with_provenance",
    "provider_name",
    "fetch_tile_rgb_xy",
    "fetch_tile_rgb",
    "build_seam_graph",
    "detect_seams",
    "build_seam_chains",
    "build_chains",
    "build_corridor_candidates",
    "build_corridor_graph",
    "extract_corridors",
    "run_target_ranker",
    "rank_candidates",
    "propagate_scores",
    "lat_lon_to_tile",
    "tile_center",
    "tile_bbox",
    "node_id_for",
    "read_jsonl",
    "write_jsonl",
    "log",
    "warn",
    "error",
)

# Only export what actually imported, so `from earthgpt import *` never raises.
__all__ = [name for name in _PUBLIC_NAMES if name in globals()]
