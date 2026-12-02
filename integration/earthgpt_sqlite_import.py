"""
integration/earthgpt_sqlite_import.py — EarthGPT → priis.db import pipeline.

Reads EarthGPT output JSONL and upserts it into the PRIIS SQLite database
(server/priis.db, schema in server/database/schema_sqlite.sql). This module is
the single implementation of that import; llm/earthgpt_tool.py reuses it.

Supported row shapes (detected per row):
  - tile      — analyze_node() / grid-sweep rows: ``lat``, ``lon``,
                ``risk_final_v2_0_100`` (0–100), ``score`` (0–1), ``decision``.
  - corridor  — ranked targets (run_target_ranker over build_corridor_candidates):
                ``centroid_lat``, ``centroid_lon``, ``max_risk`` / ``mean_risk``
                (0–100), ``max_score`` (0–1), ``corridor_id``, ``node_count``.

Rows without coordinates (seam chains, for example) are skipped and counted;
they are never placed at (0, 0). Tile rows whose fetch or scoring failed
(``status`` other than "ok") are skipped too: they carry no evidence.

PROVENANCE RULE (enforced, not optional):
  All imported sites are tagged infrastructure_class="earthgpt_predicted".
  Predicted data is never merged with confirmed records. Site and anomaly IDs
  are deterministic UUIDv5s of the row shape and coordinates, so re-runs update
  the same rows instead of adding duplicates.

Usage:
    # Import ranked targets (default path, requires an existing priis.db):
    python -m integration.earthgpt_sqlite_import

    # Explicit paths:
    python -m integration.earthgpt_sqlite_import \\
        --input outputs/phase2_quarter_results.jsonl \\
        --db server/priis.db \\
        --min-risk 30

    # Dry-run (parse + validate, no DB writes):
    python -m integration.earthgpt_sqlite_import --dry-run

Exit codes: 0 = success, 1 = input file not found, 2 = DB error,
3 = no importable rows.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Optional

# ── Constants ─────────────────────────────────────────────────────────────────

SOURCE_TAG = "earthgpt_predicted"  # sites.infrastructure_class — PREDICTED data
EVIDENCE_TIER = "T1"  # EarthGPT pixel-level = Tier 1 instrumented
ANOMALY_MIN_RISK = 30.0  # rows at or above this risk also get an anomaly row
DECISION_THRESHOLD = 50.0  # mirrors earthgpt.config.ANOMALY_THRESHOLD (0.5) on 0–100

SITE_KINDS = {"tile": "earthgpt_tile", "corridor": "earthgpt_corridor"}

# Anomaly rows must satisfy the PRIIS API contract that the frontend validates
# (server/frontend/src/schemas/priis.ts, AnomalySchema): category from its enum,
# band "lo" | "md" | "hi", score on 0–1, factors as {tag, note}, and JSON arrays
# (never NULL) for contracts / event_ids / contradictions.
ANOMALY_CATEGORIES = {"tile": "imagery", "corridor": "spatial"}

# Risk fields, in precedence order. All are on a 0–100 scale.
_RISK_FIELDS = ("risk_final_v2_0_100", "risk_final_v3_0_100", "max_risk", "mean_risk")
# Score fields (0–1 scale), used only when no risk field is present.
_SCORE_FIELDS = ("score", "max_score")

_STAT_KEYS = (
    "rows_read",
    "sites_upserted",
    "anomalies_upserted",
    "anomalies_removed",
    "skipped_no_coords",
    "skipped_failed",
    "skipped_min_risk",
    "errors",
)


def empty_stats() -> dict[str, int]:
    return {key: 0 for key in _STAT_KEYS}


def risk_to_band(risk: float) -> str:
    """Map a 0–100 risk score to a PRIIS anomaly band ("lo" | "md" | "hi")."""
    if risk >= 75:
        return "hi"
    if risk >= 50:
        return "md"
    return "lo"


# ── Row normalisation ─────────────────────────────────────────────────────────


def _first_number(raw: dict, keys: Iterable[str]) -> Optional[float]:
    """Return the first value among ``keys`` that is present and numeric.

    Uses ``is None`` rather than truthiness, so a genuine 0 is kept.
    """
    for key in keys:
        value = raw.get(key)
        if value is None:
            continue
        try:
            return float(value)
        except (TypeError, ValueError):
            continue
    return None


def detect_shape(raw: dict) -> Optional[str]:
    """Return "tile", "corridor", or None when the row has no coordinates."""
    if (
        _first_number(raw, ("lat", "latitude")) is not None
        and _first_number(raw, ("lon", "longitude")) is not None
    ):
        return "tile"
    if (
        _first_number(raw, ("centroid_lat",)) is not None
        and _first_number(raw, ("centroid_lon",)) is not None
    ):
        return "corridor"
    return None


def normalise_row(raw: dict) -> Optional[dict[str, Any]]:
    """
    Normalise one EarthGPT output row to the import schema.

    Returns None when the row has no usable coordinates.
    """
    shape = detect_shape(raw)
    if shape is None:
        return None

    if shape == "tile":
        lat = _first_number(raw, ("lat", "latitude"))
        lon = _first_number(raw, ("lon", "longitude"))
    else:
        lat = _first_number(raw, ("centroid_lat",))
        lon = _first_number(raw, ("centroid_lon",))
    assert lat is not None and lon is not None  # guaranteed by detect_shape

    risk = _first_number(raw, _RISK_FIELDS)
    if risk is None:
        score = _first_number(raw, _SCORE_FIELDS)
        risk = score * 100.0 if score is not None else 0.0

    if shape == "tile":
        node_id = raw.get("node_id") or f"eg_{lat:.5f}_{lon:.5f}"
    else:
        node_id = raw.get("corridor_id") or f"corridor_{lat:.5f}_{lon:.5f}"

    decision = raw.get("decision") or (
        "anomaly" if risk >= DECISION_THRESHOLD else "normal"
    )

    return {
        "shape": shape,
        "node_id": str(node_id),
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "zoom": raw.get("zoom"),
        "status": raw.get("status", "ok"),
        "decision": decision,
        "risk_score": round(risk, 2),
        "score": round(risk / 100.0, 4),
        "band": risk_to_band(risk),
        "entropy": _first_number(raw, ("entropy", "entropy_mean_0_100")),
        "edge_density": _first_number(raw, ("edge_density", "edge_density_mean")),
        "banding": _first_number(raw, ("banding", "banding_mean_0_100")),
        "axis_coherence": _first_number(
            raw, ("axis_coherence", "axis_persistence_0_100")
        ),
        "node_count": raw.get("node_count"),
        "rank": raw.get("rank"),
        "rank_score": raw.get("rank_score"),
        "ts_epoch": raw.get("ts_epoch", int(time.time())),
    }


# ── DB writes ─────────────────────────────────────────────────────────────────


def ensure_schema(con: sqlite3.Connection) -> None:
    """Fail clearly if ``sites`` is missing; add infrastructure_class if absent."""
    columns = {row[1] for row in con.execute("PRAGMA table_info(sites)").fetchall()}
    if not columns:
        raise sqlite3.OperationalError(
            "sites table not found — run the backend once to create priis.db"
        )
    if "infrastructure_class" not in columns:
        con.execute("ALTER TABLE sites ADD COLUMN infrastructure_class TEXT")


def _ids_for(node: dict) -> tuple[str, str]:
    """Deterministic (site_id, anomaly_id) for a normalised node.

    Keyed on shape + coordinates (+ zoom for tiles). corridor_id is not used:
    build_corridor_candidates numbers corridors from 0 on every run.
    """
    key = f"{node['shape']}.{node['lat']:.6f}.{node['lon']:.6f}"
    if node["shape"] == "tile" and node.get("zoom") is not None:
        key += f".z{node['zoom']}"
    site_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"earthgpt.site.{key}"))
    anomaly_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"earthgpt.anomaly.{key}"))
    return site_id, anomaly_id


def _site_name(node: dict) -> str:
    if node["shape"] == "tile":
        return node["node_id"]
    return f"corridor_{node['lat']:.5f}_{node['lon']:.5f}"


def _factors(node: dict) -> str:
    """Anomaly factors as PRIIS AnomalyFactor objects: {tag, note}."""
    factors = [
        {"tag": "imagery", "note": f"EarthGPT risk {node['risk_score']:.1f}/100"}
    ]

    metrics = [
        (label, node.get(key))
        for label, key in (
            ("entropy", "entropy"),
            ("edge density", "edge_density"),
            ("banding", "banding"),
            ("axis coherence", "axis_coherence"),
        )
        if node.get(key) is not None
    ]
    if node["shape"] == "tile" and node.get("zoom") is not None:
        metrics.append(("zoom", node["zoom"]))
    if metrics:
        note = "; ".join(f"{label} {value:g}" for label, value in metrics)
        factors.append({"tag": "imagery", "note": note})

    if node["shape"] == "corridor":
        parts = [f"corridor of {node.get('node_count') or '?'} tiles"]
        if node.get("rank") is not None:
            parts.append(f"rank {node['rank']}")
        if node.get("rank_score") is not None:
            parts.append(f"rank score {node['rank_score']:g}")
        factors.append({"tag": "spatial", "note": ", ".join(parts)})

    factors.append(
        {
            "tag": "source",
            "note": f"{SOURCE_TAG} (evidence tier {EVIDENCE_TIER}): "
            "predicted, not confirmed",
        }
    )
    return json.dumps(factors)


def _summary(node: dict) -> str:
    risk, band = node["risk_score"], node["band"]
    if node["shape"] == "corridor":
        what = f"Corridor of {node.get('node_count') or '?'} tiles"
    else:
        what = f"Satellite tile (zoom={node.get('zoom') or '?'})"
    return (
        f"{what} scored {risk:.1f}/100 (decision={node['decision']}, band={band}). "
        f"Source: EarthGPT predicted — requires confirmation."
    )


def upsert_nodes(
    nodes: Iterable[dict],
    con: Optional[sqlite3.Connection],
    *,
    min_risk: float = 0.0,
    dry_run: bool = False,
    stats: Optional[dict[str, int]] = None,
) -> dict[str, int]:
    """
    Upsert normalised nodes into ``sites`` (+ ``anomalies`` when warranted).

    IDs are deterministic, so rows hold the latest result for a location, not
    a history. When a location is rescored below the anomaly threshold, the
    importer-owned anomaly row from an earlier import is removed. Failed tiles
    and rows under ``min_risk`` are skipped and leave existing rows untouched.

    The caller owns the transaction: commit or roll back ``con`` afterwards.
    With ``dry_run`` the counts are what would be written and ``con`` is unused.
    """
    stats = stats if stats is not None else empty_stats()
    for node in nodes:
        if node.get("status", "ok") != "ok":
            stats["skipped_failed"] += 1
            continue
        risk = node["risk_score"]
        if risk < min_risk:
            stats["skipped_min_risk"] += 1
            continue

        wants_anomaly = risk >= ANOMALY_MIN_RISK or node["decision"] == "anomaly"
        if dry_run:
            stats["sites_upserted"] += 1
            stats["anomalies_upserted"] += int(wants_anomaly)
            continue
        if con is None:
            raise ValueError("a connection is required unless dry_run=True")

        site_id, anomaly_id = _ids_for(node)
        try:
            con.execute(
                """
                INSERT INTO sites
                    (id, name, kind, lat, lng, sensitive, infrastructure_class)
                VALUES (?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    infrastructure_class=excluded.infrastructure_class
                """,
                (
                    site_id,
                    _site_name(node),
                    SITE_KINDS[node["shape"]],
                    node["lat"],
                    node["lon"],
                    SOURCE_TAG,
                ),
            )
            stats["sites_upserted"] += 1
            if wants_anomaly:
                con.execute(
                    """
                    INSERT INTO anomalies
                        (id, title, category, score, band, site_id, summary,
                         factors, contracts, event_ids, confidence, contradictions)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, '[]', '[]', ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                        score=excluded.score, band=excluded.band,
                        summary=excluded.summary, factors=excluded.factors
                    """,
                    (
                        anomaly_id,
                        f"EarthGPT {node['shape']} anomaly — {_site_name(node)}",
                        ANOMALY_CATEGORIES[node["shape"]],
                        node["score"],  # 0–1, as the PRIIS UI expects
                        node["band"],
                        site_id,
                        _summary(node),
                        _factors(node),
                        1,  # confidence=1: predicted, unconfirmed
                        json.dumps(["Predicted data — not confirmed by ground truth"]),
                    ),
                )
                stats["anomalies_upserted"] += 1
            else:
                # Rescored below the threshold: drop the anomaly an earlier
                # import wrote for this location, so it does not go stale.
                removed = con.execute(
                    "DELETE FROM anomalies WHERE id = ? AND category = ?",
                    (anomaly_id, ANOMALY_CATEGORIES[node["shape"]]),
                ).rowcount
                stats["anomalies_removed"] += max(removed, 0)
        except sqlite3.Error as exc:
            stats["errors"] += 1
            print(f"  WARN upsert failed for {node['node_id']}: {exc}", file=sys.stderr)
    return stats


def import_rows(
    rows: Iterable[dict],
    con: Optional[sqlite3.Connection],
    *,
    min_risk: float = 0.0,
    dry_run: bool = False,
) -> dict[str, int]:
    """Normalise raw EarthGPT rows and upsert them. The caller commits ``con``."""
    stats = empty_stats()
    nodes = []
    for raw in rows:
        stats["rows_read"] += 1
        node = normalise_row(raw) if isinstance(raw, dict) else None
        if node is None:
            stats["skipped_no_coords"] += 1
            continue
        nodes.append(node)
    return upsert_nodes(nodes, con, min_risk=min_risk, dry_run=dry_run, stats=stats)


# ── JSONL reader ──────────────────────────────────────────────────────────────


def read_jsonl(path: Path) -> list[dict]:
    """Read a JSONL file, skipping blank and invalid lines (with a warning)."""
    rows = []
    with path.open("r", encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                print(
                    f"  WARN line {lineno} skipped (invalid JSON): {exc}",
                    file=sys.stderr,
                )
    return rows


# ── Main ──────────────────────────────────────────────────────────────────────


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Import EarthGPT output JSONL (tile rows or ranked corridor targets) "
            "into priis.db sites + anomalies tables."
        ),
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "--input",
        "-i",
        default="outputs/ranked_targets.jsonl",
        help="EarthGPT JSONL input file",
    )
    parser.add_argument("--db", default="server/priis.db", help="Path to priis.db")
    parser.add_argument(
        "--min-risk",
        type=float,
        default=0.0,
        help="Minimum risk score (0–100); rows below this are skipped",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate without writing to the DB",
    )
    args = parser.parse_args(argv)

    input_path = Path(args.input)
    db_path = Path(args.db)

    if not input_path.exists():
        print(f"ERROR input file not found: {input_path}", file=sys.stderr)
        return 1

    print("EarthGPT → priis.db import")
    print(f"  input   : {input_path}")
    print(f"  db      : {db_path}")
    print(f"  min-risk: {args.min_risk}")
    print(f"  dry-run : {args.dry_run}")

    rows = read_jsonl(input_path)
    if not rows:
        print("ERROR no rows read from input file.", file=sys.stderr)
        return 3
    if not any(isinstance(r, dict) and detect_shape(r) for r in rows):
        print(
            "ERROR no row has coordinates (lat/lon or centroid_lat/centroid_lon).",
            file=sys.stderr,
        )
        return 3

    if args.dry_run:
        stats = import_rows(rows, None, min_risk=args.min_risk, dry_run=True)
    else:
        if not db_path.exists():
            print(
                f"ERROR priis.db not found at {db_path}. "
                "Run the backend first to create it.",
                file=sys.stderr,
            )
            return 2
        con = sqlite3.connect(str(db_path))
        try:
            ensure_schema(con)
            stats = import_rows(rows, con, min_risk=args.min_risk)
            con.commit()
        except sqlite3.Error as exc:
            con.rollback()
            print(f"ERROR DB write failed: {exc}", file=sys.stderr)
            return 2
        finally:
            con.close()

    verb = "would upsert" if args.dry_run else "upserted"
    prefix = "[DRY-RUN] " if args.dry_run else ""
    print(
        f"\n{prefix}Import complete:"
        f"\n  rows read: {stats['rows_read']}"
        f"\n  sites {verb}: {stats['sites_upserted']}"
        f"\n  anomalies {verb}: {stats['anomalies_upserted']}"
        f"\n  stale anomalies removed: {stats['anomalies_removed']}"
        f"\n  skipped (no coordinates): {stats['skipped_no_coords']}"
        f"\n  skipped (failed tiles): {stats['skipped_failed']}"
        f"\n  skipped (below min-risk): {stats['skipped_min_risk']}"
        f"\n  errors: {stats['errors']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
