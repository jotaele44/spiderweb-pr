"""
llm/earthgpt_tool.py — EarthGPT as a Spiderweb LLM tool.

Exposes two callable interfaces consumed by the LLM layer and the FastAPI backend:

  1. analyze_location()     Spot query: score a single lat/lon via EarthGPT's
                            tile pipeline, fetching imagery through the
                            configured provider. Optionally upserts the result
                            into priis.db.

  2. import_results_to_db() Sidecar batch import: reads EarthGPT tile rows or
                            ranked corridor targets (JSONL) and upserts them into
                            priis.db sites + anomalies tables.

The DB mapping (row shapes, IDs, provenance tags, bands) lives in
integration/earthgpt_sqlite_import.py; this module reuses it. EarthGPT output is
PREDICTED data — every site is tagged infrastructure_class="earthgpt_predicted".

Usage (spot query from FastAPI or LLM context):
    from llm.earthgpt_tool import analyze_location

    result = analyze_location(lat=18.311, lon=-66.747, zoom=16, provider="gibs")
    # result["decision"]           -> "anomaly" | "normal" | "no_data" | "error"
    # result["risk_score"]         -> float 0–100
    # result["provider"]           -> provider that actually served the tile
    # result["provider_requested"] -> provider asked for (may differ on fallback)

Usage (sidecar batch import):
    from llm.earthgpt_tool import import_results_to_db

    stats = import_results_to_db(
        jsonl_path="outputs/ranked_targets.jsonl",
        db_path="server/priis.db",
    )
    # stats -> {"rows_read": N, "sites_upserted": N, "anomalies_upserted": N, ...}
"""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any, Optional

from integration.earthgpt_sqlite_import import (
    ensure_schema,
    import_rows,
    normalise_row,
    read_jsonl,
    risk_to_band,
    upsert_nodes,
)


def _load_earthgpt():
    """Return (analyze_node, fetch_tile_xy_with_provenance, lat_lon_to_tile).

    Imported lazily so this module stays importable when EarthGPT's optional
    dependencies (requests, Pillow) are not installed.
    """
    from earthgpt.pipeline import analyze_node
    from earthgpt.tile_utils import lat_lon_to_tile
    from earthgpt.tiles_provider import fetch_tile_xy_with_provenance

    return analyze_node, fetch_tile_xy_with_provenance, lat_lon_to_tile


def _error_result(result: dict[str, Any], message: str) -> dict[str, Any]:
    result.update(
        {
            "status": "error",
            "error": message,
            "decision": "error",
            "risk_score": 0.0,
            "score": 0.0,
            "band": "lo",
        }
    )
    return result


# ── Spot-query mode ───────────────────────────────────────────────────────────


def analyze_location(
    lat: float,
    lon: float,
    zoom: int = 16,
    *,
    provider: Optional[str] = None,
    date_range: Optional[str] = None,
    db_path: Optional[str | Path] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """
    Score a single lat/lon coordinate via EarthGPT's tile pipeline.

    The tile is fetched through ``provider`` ("osm" | "gibs" | "sentinelhub",
    default from EARTHGPT_TILE_PROVIDER). If that provider fails, the OSM
    fallback is used and ``provider`` in the result says "osm".

    If ``db_path`` is given and ``dry_run`` is False, a successful result is
    upserted into priis.db (sites, plus anomalies when risk warrants).

    Returns a dict with: node_id, lat, lon, x, y, zoom, decision, risk_score
    (0–100), score (0–1), band ("lo" | "md" | "hi"), provider,
    provider_requested, ts_epoch, site_written, anomaly_written,
    status ("ok" | "error"), error.
    """
    result: dict[str, Any] = {
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "zoom": zoom,
        "provider_requested": provider,
        "provider": None,
        "ts_epoch": int(time.time()),
        "site_written": False,
        "anomaly_written": False,
        "status": "ok",
        "error": None,
    }

    try:
        analyze_node, fetch_with_provenance, lat_lon_to_tile = _load_earthgpt()
    except ImportError as exc:
        return _error_result(result, f"earthgpt not available: {exc}")

    served_by: dict[str, str] = {}

    def _fetch(x: int, y: int, z: int) -> Any:
        img, used = fetch_with_provenance(
            x, y, z, provider=provider, date_range=date_range
        )
        served_by["provider"] = used
        return img

    x, y = lat_lon_to_tile(lat, lon, zoom)
    node = analyze_node(x, y, zoom, lat=lat, lon=lon, fetch=_fetch)
    result["provider"] = served_by.get("provider")

    risk = float(node.get("risk_final_v2_0_100", 0.0))
    result.update(
        {
            "node_id": node.get("node_id"),
            "x": x,
            "y": y,
            "decision": node.get("decision", "error"),
            "risk_score": round(risk, 2),
            "score": round(risk / 100.0, 4),
            "band": risk_to_band(risk),
            "entropy": node.get("entropy"),
            "edge_density": node.get("edge_density"),
            "banding": node.get("banding"),
            "axis_coherence": node.get("axis_coherence"),
        }
    )
    if node.get("status") != "ok":
        result["status"] = "error"
        result["error"] = (
            node.get("error") or f"tile analysis status: {node.get('status')}"
        )
        return result

    if db_path and not dry_run:
        try:
            stats = _write_nodes([normalise_row(node)], db_path)
            result["site_written"] = stats["sites_upserted"] > 0
            result["anomaly_written"] = stats["anomalies_upserted"] > 0
        except sqlite3.Error as exc:
            # DB write failure is non-fatal — return the analysis result anyway
            result["db_error"] = str(exc)

    return result


# ── Sidecar batch-import mode ─────────────────────────────────────────────────


def import_results_to_db(
    jsonl_path: str | Path,
    db_path: str | Path,
    *,
    min_risk: float = 0.0,
    dry_run: bool = False,
) -> dict[str, int]:
    """
    Read EarthGPT output JSONL and upsert it into priis.db.

    Accepts tile rows (analyze_node / grid sweep) and ranked corridor targets
    (run_target_ranker). Rows without coordinates are skipped and counted.

    Returns the stats dict from integration.earthgpt_sqlite_import.import_rows.
    """
    path = Path(jsonl_path)
    if not path.exists():
        raise FileNotFoundError(f"EarthGPT JSONL not found: {path}")

    rows = read_jsonl(path)
    if dry_run:
        return import_rows(rows, None, min_risk=min_risk, dry_run=True)

    con = sqlite3.connect(str(db_path))
    try:
        ensure_schema(con)
        stats = import_rows(rows, con, min_risk=min_risk)
        con.commit()
        return stats
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()


def _write_nodes(nodes: list[Optional[dict]], db_path: str | Path) -> dict[str, int]:
    con = sqlite3.connect(str(db_path))
    try:
        ensure_schema(con)
        stats = upsert_nodes([n for n in nodes if n is not None], con)
        con.commit()
        return stats
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()
