"""
PRIIS Backend API
=================
FastAPI orchestration layer for the Puerto Rico Integrated Intelligence System.
Provides REST endpoints for all PRIIS entities (SQLite-backed), SSE streaming
for pipeline jobs and RAG queries, and GeoJSON endpoints for spatial layers.

The read-only access-point registry routes (``/v1/access-points/*``) live in
``server/backend/access_points_api.py`` and are included below. They are the
only versioned routes in this API; every other route is unversioned.

Start: uvicorn server.backend.main:app --reload --port 8000
(run from the repo root so relative paths resolve correctly)
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sqlite3
import subprocess
import sys
import uuid
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncGenerator, Literal, Optional

import aiosqlite
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field
from sse_starlette.sse import EventSourceResponse

from server.backend.admin_reference import (
    ADMIN_REFERENCE_IDS,
    AdminReferenceUnavailable,
    admin_reference_status,
    load_admin_reference,
)
from server.backend.operator_access import execution_environment, require_write_access
from server.backend.pipeline_job import PipelineJob

log = logging.getLogger("priis.backend")
SERVICE_ID = "spiderweb-priis-api"

# ─── Paths ─────────────────────────────────────────────────────────────────────

# main.py lives at server/backend/main.py → root is two levels up
ROOT = Path(__file__).parent.parent.parent
DB_PATH = Path(__file__).parent.parent / "priis.db"
OUTPUT_DIR = ROOT / "outputs"

# Make sibling ingestion package importable for the startup migration hook.
_INGEST_DIR = Path(__file__).parent.parent / "ingestion"
if str(_INGEST_DIR) not in sys.path:
    sys.path.append(str(_INGEST_DIR))

# ─── Startup migrations ───────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Run idempotent SQLite migrations on boot, then yield to request loop.

    Migrations are synchronous (sqlite3) and one-shot — fine to block startup.
    If priis.db doesn't exist yet we skip silently; seed_demo.py will create it
    and apply the schema (which already includes the migrated columns).
    """
    if DB_PATH.exists():
        try:
            from migrations import run_all as run_migrations  # type: ignore
            conn = sqlite3.connect(DB_PATH)
            try:
                result = run_migrations(conn)
                log.info("startup migrations applied: %s", result)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 — log and continue serving
            log.warning("startup migrations skipped: %s", exc)
    else:
        log.info("priis.db missing at %s; skipping startup migrations", DB_PATH)
    yield

# ─── App setup ─────────────────────────────────────────────────────────────────

app = FastAPI(title="PRIIS API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# NOAA Emergency Response Imagery tiles + footprints (/imagery/eri/*). Mounted
# here rather than in production.py so the dev server, the desktop wrapper and
# production all serve the same imagery routes. Guarded like the YAML registries
# below: a missing optional dependency must not take the rest of the API down.
try:
    from server.backend.eri_imagery import router as _eri_router

    app.include_router(_eri_router)
except Exception as exc:  # noqa: BLE001 — log and keep serving
    log.warning("ERI imagery routes unavailable: %s", exc)

# Base-map tiles through a disk cache (/basemap/{z}/{x}/{y}.png), so a desktop
# install can show areas it has already viewed with no network. Only the
# desktop build points the map at it (desktop/config.py); elsewhere the route
# is simply unused.
try:
    from server.backend.basemap_tiles import router as _basemap_router

    app.include_router(_basemap_router)
except Exception as exc:  # noqa: BLE001 — log and keep serving
    log.warning("Base-map tile routes unavailable: %s", exc)

# Inland and Off-Shore Access Point registries (/v1/access-points/*), read-only.
# Guarded the same way: these routes must never take the rest of the API down.
try:
    from server.backend.access_points_api import router as _access_points_router

    app.include_router(_access_points_router)
except Exception as exc:  # noqa: BLE001 — log and keep serving
    log.warning("access point registry routes unavailable: %s", exc)

# Bounded read-only GEO-SAR pilot catalog.
try:
    from server.backend.geo_sar_api import router as _geo_sar_router

    app.include_router(_geo_sar_router)
except ImportError as exc:
    log.warning("GEO-SAR routes unavailable: %s", exc)

# Geospatial visualization engine (/v1/viz/*). Fixture-certified and off by default:
# the routes exist only when SPIDERWEB_VIZ_ENABLED=1. Guarded like the routers above.
if os.environ.get("SPIDERWEB_VIZ_ENABLED") == "1":
    try:
        from server.backend.viz_api import create_router as _viz_router

        app.include_router(_viz_router())
    except Exception as exc:  # noqa: BLE001 — log and keep serving
        log.warning("visualization engine routes unavailable: %s", exc)

# Transient operator jobs; one active pipeline owns the local work root.
_jobs: dict[str, PipelineJob] = {}
_MAX_RETAINED_JOBS = 16

# ─── Helpers ───────────────────────────────────────────────────────────────────

def _parse_json_fields(row: dict, fields: list[str]) -> dict:
    for f in fields:
        if row.get(f):
            try:
                row[f] = json.loads(row[f])
            except (json.JSONDecodeError, TypeError):
                row[f] = []
    return row


async def _rows(query: str, params: tuple = ()) -> list[dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(query, params) as cur:
            return [dict(r) for r in await cur.fetchall()]

# ─── Health ────────────────────────────────────────────────────────────────────

@app.get("/health")
async def health():
    """Liveness + DB integrity (T10-83).

    Reports the DB path/existence and, when the DB is present, runs
    ``PRAGMA integrity_check`` and counts user tables. ``status`` is ``ok`` only
    when the DB exists and integrity passes; ``degraded`` otherwise. Always
    returns 200 so a load balancer can read the body rather than guessing.
    """
    result: dict[str, Any] = {
        "service": SERVICE_ID,
        "api_version": app.version,
        "status": "ok",
        "db": str(DB_PATH),
        "db_exists": DB_PATH.exists(),
    }
    if not DB_PATH.exists():
        result["status"] = "degraded"
        result["reason"] = "db_missing"
        return result
    try:
        integrity = (await _rows("PRAGMA integrity_check"))
        ok = bool(integrity) and str(
            next(iter(integrity[0].values()))
        ).lower() == "ok"
        tables = await _rows(
            "SELECT COUNT(*) AS n FROM sqlite_master WHERE type='table'"
        )
        result["integrity_ok"] = ok
        result["table_count"] = tables[0]["n"] if tables else 0
        if not ok:
            result["status"] = "degraded"
            result["reason"] = "integrity_check_failed"
    except Exception as exc:  # pragma: no cover - defensive
        result["status"] = "degraded"
        result["reason"] = f"db_error: {exc}"
    return result

# ─── Entity endpoints ──────────────────────────────────────────────────────────

@app.get("/agencies")
async def list_agencies():
    return await _rows("SELECT id, code, name FROM agencies")


@app.get("/vendors")
async def list_vendors():
    return await _rows("SELECT id, name, risk, tier FROM vendors")


@app.get("/sites")
async def list_sites():
    rows = await _rows(
        "SELECT id, name, kind, lat, lng, sensitive, infrastructure_class, "
        "municipio_geoid, tract_geoid, zcta_geoid FROM sites"
    )
    for r in rows:
        r["sensitive"] = bool(r["sensitive"])
    return rows


@app.get("/contracts")
async def list_contracts():
    return await _rows(
        "SELECT id, agency, vendor, site, amount, signed, status, tier, note, "
        "procurement_method FROM contracts"
    )


@app.get("/events")
async def list_events():
    """Spatial/operational event stream (contract, imagery, report, outage, …).

    Aircraft-detail columns and the per-point ADS-B track endpoint were retired
    with the airspace surface; airspace observations are owned by skywatcher-pr
    (see docs/REPO_BOUNDARY.md).
    """
    rows = await _rows(
        "SELECT id, kind, at, site_id, ref_id, label, tier FROM events"
    )
    for r in rows:
        r["siteId"] = r.pop("site_id", None)
        r["refId"] = r.pop("ref_id", None)
    return rows


@app.get("/anomalies")
async def list_anomalies():
    rows = await _rows(
        "SELECT id, title, category, score, band, site_id, summary, "
        "factors, contracts, event_ids, confidence, contradictions FROM anomalies"
    )
    for r in rows:
        r["siteId"] = r.pop("site_id", None)
        r["events"] = json.loads(r.pop("event_ids") or "[]")
        _parse_json_fields(r, ["factors", "contracts", "contradictions"])
    return rows


@app.get("/sources")
async def list_sources():
    return await _rows("SELECT id, name, tier, kind, status FROM sources")


@app.get("/investigations")
async def list_investigations():
    return await _rows("SELECT id, title, active_vector, status FROM investigations")


@app.get("/alerts")
async def list_alerts():
    return await _rows(
        "SELECT id, at, kind, title, tier, investigation FROM alerts"
    )

# ─── Pipeline ──────────────────────────────────────────────────────────────────

class PipelineRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    phase: Literal[2, 3, 4] | None = None


@app.post("/pipeline/run", dependencies=[Depends(require_write_access)])
async def pipeline_run(req: PipelineRunRequest = PipelineRunRequest()):
    # No overlapping local pipeline writers, including after a lost UI stream.
    if any(job.proc.poll() is None for job in _jobs.values()):
        raise HTTPException(409, "A pipeline job is already running")
    while len(_jobs) >= _MAX_RETAINED_JOBS:
        _jobs.pop(next(iter(_jobs)))
    job_id = str(uuid.uuid4())
    cmd = [sys.executable, str(ROOT / "run_all.py")]
    if req.phase is not None:
        cmd += ["--phase", str(req.phase)]
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            cwd=str(ROOT),
            env=execution_environment(),
        )
    except OSError:
        raise HTTPException(503, "Pipeline worker could not start") from None
    _jobs[job_id] = PipelineJob(proc)
    return {"job_id": job_id, "status": "running"}


@app.get("/pipeline/status/{job_id}", dependencies=[Depends(require_write_access)])
async def pipeline_status(job_id: str):
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    rc = job.proc.poll()
    payload = {"job_id": job_id, "status": "running"} if rc is None else {
        "job_id": job_id, "status": "done" if rc == 0 else "error", "returncode": rc,
    }
    return JSONResponse(payload, headers={"Cache-Control": "no-store"})


async def _stream_stdout(job: PipelineJob, request: Request) -> AsyncGenerator[dict, None]:
    cursor = 0
    while True:
        cursor, lines, finished, rc = job.snapshot(cursor)
        for line in lines:
            try:
                require_write_access(request)
            except HTTPException:
                return  # Credential revoked: do not deliver further output.
            yield {"data": line}
        try:
            require_write_access(request)
        except HTTPException:
            return
        if finished:
            if rc is not None:
                yield {"event": "done", "data": json.dumps({"returncode": rc})}
            return  # Missing terminal code is not successful completion.
        await asyncio.sleep(0.1)


@app.get("/pipeline/events/{job_id}", dependencies=[Depends(require_write_access)])
async def pipeline_events(job_id: str, request: Request):
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    return EventSourceResponse(_stream_stdout(job, request), headers={"Cache-Control": "no-store"})


@app.delete("/pipeline/{job_id}", dependencies=[Depends(require_write_access)])
async def pipeline_stop(job_id: str):
    job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "job not found")
    proc = job.proc
    rc = proc.poll()
    if rc is not None:
        return {"job_id": job_id, "status": "done" if rc == 0 else "error", "returncode": rc}
    try:
        proc.terminate()
        rc = await asyncio.to_thread(proc.wait, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        rc = proc.poll()
        if rc is None:
            raise HTTPException(409, "Pipeline termination not confirmed") from None
    # Retain the terminal job for status/log replay. Do not claim exit before wait.
    return {"job_id": job_id, "status": "terminated", "returncode": rc}


# ─── GeoJSON layers ────────────────────────────────────────────────────────────

# The set of servable layers is derived from the Layer Catalog (single source of
# truth, configs/layer_catalog.yaml, built by scripts/build_layer_catalog.py) so the
# allowlist and the catalogued folder tree can't drift. The hardcoded fallback keeps
# the geo API online if the catalog file is missing or unreadable.
CATALOG_PATH = ROOT / "configs" / "layer_catalog.yaml"
_FALLBACK_LAYERS = {
    # Operational overlays
    "flights", "sites", "anomalies", "corridors", "heatmap",
    # PR administrative geographies (TIGER/Line, joined via ingest_tiger_pr.py)
    "municipios", "tracts", "places", "barrios", "puma",
    # PR reference / environmental geographies (via ingest_reference_geo.py)
    "nid_dams", "gazetteer_pr_domestic_names", "wetlands_nwi_prvi",
}


def _load_layer_catalog() -> dict:
    try:
        import yaml
        return yaml.safe_load(CATALOG_PATH.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        log.warning("layer_catalog.yaml not found at %s — using fallback allowlist", CATALOG_PATH)
        return {}
    except Exception as exc:  # malformed YAML, etc. — never take the geo API offline
        log.warning("failed to load layer_catalog.yaml (%s) — using fallback allowlist", exc)
        return {}


_LAYER_CATALOG = _load_layer_catalog()
_ALLOWED_LAYERS = {
    layer["layer_id"]
    for fam in _LAYER_CATALOG.get("families", [])
    for layer in fam.get("layers", [])
} or _FALLBACK_LAYERS
_EMPTY_FC: dict = {"type": "FeatureCollection", "features": []}
_DENSITY_LAYERS = {"gazetteer_pr_domestic_names"}


# Layers whose canonical artifact doesn't live at the generic outputs/data/root
# paths _find_geojson otherwise checks. gazetteer_pr_domestic_names in particular
# is the natural-features gazetteer registry (1,982 points), checked in under
# registry/ rather than named after its own layer_id — without this override,
# GET /geo/gazetteer_pr_domestic_names.geojson silently returned an empty
# FeatureCollection despite the data existing and being production-ready.
_LAYER_PATH_OVERRIDES: dict[str, Path] = {
    "gazetteer_pr_domestic_names": (
        ROOT / "registry" / "natural_features" / "pr_natural_features.geojson"
    ),
}


def _find_geojson(layer: str) -> Optional[Path]:
    if layer in ADMIN_REFERENCE_IDS:
        canonical = ROOT / "data" / f"{layer}.geojson"
        return canonical if canonical.is_file() else None
    override = _LAYER_PATH_OVERRIDES.get(layer)
    if override is not None:
        return override if override.exists() else None
    candidates = [
        OUTPUT_DIR / f"{layer}.geojson",
        ROOT / "data" / f"{layer}.geojson",
        ROOT / f"{layer}.geojson",
    ]
    return next((p for p in candidates if p.exists()), None)


async def _load_geojson_source(path: Optional[Path], expected_path: Path) -> tuple[list[dict], dict]:
    if path is None:
        return [], {
            "path": str(expected_path.relative_to(ROOT)),
            "exists": False,
            "sha256": None,
            "row_count": 0,
        }
    raw = await asyncio.to_thread(path.read_bytes)
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(500, f"invalid GeoJSON source: {path.name}") from exc
    features = document.get("features")
    if document.get("type") != "FeatureCollection" or not isinstance(features, list):
        raise HTTPException(500, f"invalid FeatureCollection source: {path.name}")
    try:
        display_path = str(path.relative_to(ROOT))
    except ValueError:
        display_path = str(path)
    return features, {
        "path": display_path,
        "exists": True,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "row_count": len(features),
    }


def _build_municipio_geoid_index(features: list[dict]) -> dict[str, str]:
    name_to_geoid: dict[str, str] = {}
    geoid_to_name: dict[str, str] = {}
    for feature in features:
        properties = feature.get("properties")
        if not isinstance(properties, dict):
            raise ValueError("municipio feature properties must be an object")
        name = properties.get("NAME") or properties.get("name")
        geoid = properties.get("GEOID") or properties.get("geoid")
        if not isinstance(name, str) or not name or geoid in (None, ""):
            raise ValueError("municipio feature requires non-empty NAME/name and GEOID/geoid")
        geoid = str(geoid)
        if name in name_to_geoid:
            raise ValueError(f"duplicate municipio name: {name}")
        if geoid in geoid_to_name:
            raise ValueError(f"duplicate municipio GEOID: {geoid}")
        name_to_geoid[name] = geoid
        geoid_to_name[geoid] = name
    return name_to_geoid


async def _sites_from_db() -> dict:
    rows = await _rows(
        "SELECT id, name, kind, lat, lng, sensitive, infrastructure_class FROM sites"
    )
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lng"], r["lat"]]},
            "properties": {
                "id": r["id"],
                "name": r["name"],
                "kind": r["kind"],
                "sensitive": bool(r["sensitive"]),
                "infrastructure_class": r.get("infrastructure_class"),
            },
        }
        for r in rows
        if r.get("lat") is not None and r.get("lng") is not None
    ]
    return {"type": "FeatureCollection", "features": features}


async def _anomalies_from_db() -> dict:
    rows = await _rows(
        "SELECT a.id, a.title, a.score, a.band, a.category, "
        "s.lat, s.lng FROM anomalies a LEFT JOIN sites s ON a.site_id = s.id"
    )
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lng"], r["lat"]]},
            "properties": {"id": r["id"], "title": r["title"], "score": r["score"], "band": r["band"]},
        }
        for r in rows
        if r.get("lat") is not None and r.get("lng") is not None
    ]
    return {"type": "FeatureCollection", "features": features}


async def _load_admin_features(layer: str) -> tuple[list[dict], dict]:
    try:
        reference = await asyncio.to_thread(load_admin_reference, ROOT, layer)
    except AdminReferenceUnavailable as exc:
        if not exc.missing:
            raise HTTPException(503, str(exc)) from exc
        return [], {
            "path": f"data/{layer}.geojson",
            "exists": False,
            "sha256": None,
            "row_count": 0,
            "reason": str(exc),
        }
    return reference.features, reference.receipt()


@app.get("/geo/{layer}.geojson")
async def geo_layer(layer: str):
    if layer not in _ALLOWED_LAYERS:
        raise HTTPException(400, f"unknown layer '{layer}'")
    if layer in ADMIN_REFERENCE_IDS:
        try:
            reference = await asyncio.to_thread(load_admin_reference, ROOT, layer)
        except AdminReferenceUnavailable as exc:
            headers = {"X-Spiderweb-Reference-State": "UNAVAILABLE", "Cache-Control": "no-store"}
            if exc.missing:
                # Retain the documented empty-collection transport for absent
                # files; the catalog and header explicitly say unavailable.
                return JSONResponse(_EMPTY_FC, media_type="application/geo+json", headers=headers)
            raise HTTPException(503, str(exc), headers=headers) from exc
        return Response(
            reference.payload,
            media_type="application/geo+json",
            headers={
                "X-Spiderweb-Reference-State": "VERIFIED",
                "X-Spiderweb-Reference-SHA256": reference.sha256,
                "X-Spiderweb-Reference-Count": str(len(reference.features)),
                "X-Spiderweb-Reference-Vintage": "TIGER2025",
                "Cache-Control": "no-store",
            },
        )
    path = _find_geojson(layer)
    if path is not None:
        return FileResponse(str(path), media_type="application/geo+json")
    if layer == "sites":
        return JSONResponse(await _sites_from_db(), media_type="application/geo+json")
    if layer == "anomalies":
        return JSONResponse(await _anomalies_from_db(), media_type="application/geo+json")
    return JSONResponse(_EMPTY_FC, media_type="application/geo+json")

@app.get("/geo/municipios/density")
async def geo_municipios_density(layer: str = "gazetteer_pr_domestic_names"):
    """Feature count of `layer` per municipio, keyed by GEOID.

    Joins on each feature's own `municipality` name property against the
    TIGER municipios boundary file's NAME/GEOID (ingest_tiger_pr.py writes
    data/municipios.geojson by default — the same file _find_geojson's
    generic candidate search already looks for). Name-based, not a spatial
    join: mirrors aguayluz-pr's proven event_density pattern, since every
    layer this endpoint supports already carries a municipality field.
    Degrades to an all-unmatched response if municipios data isn't loaded
    yet, the same graceful-empty contract every other geo endpoint here
    follows.
    """
    if layer not in _DENSITY_LAYERS:
        raise HTTPException(400, f"layer '{layer}' is not eligible for municipio density")
    layer_path = _find_geojson(layer)
    features, layer_manifest = await _load_geojson_source(
        layer_path,
        _LAYER_PATH_OVERRIDES[layer],
    )

    municipio_features, municipio_manifest = await _load_admin_features("municipios")
    try:
        name_to_geoid = _build_municipio_geoid_index(municipio_features)
    except ValueError as exc:
        raise HTTPException(500, str(exc)) from exc

    by_geoid: Counter[str] = Counter()
    unresolved_by_name: Counter[str] = Counter()
    for feature in features:
        properties = feature.get("properties") or {}
        name = properties.get("municipality") if isinstance(properties, dict) else None
        geoid = name_to_geoid.get(name) if name else None
        if geoid is None:
            unresolved_by_name[name if isinstance(name, str) and name else "__NULL__"] += 1
            continue
        by_geoid[geoid] += 1

    matched_count = sum(by_geoid.values())
    unmatched = sum(unresolved_by_name.values())
    total_features = len(features)
    scope_state = (
        "UNRESOLVED"
        if total_features > 0 and matched_count == 0
        else "CANDIDATE_NOT_IDENTITY"
        if unmatched > 0
        else "PASS"
    )
    return {
        "by_geoid": dict(by_geoid),
        "matched_count": matched_count,
        "total_features": total_features,
        "unmatched": unmatched,
        "unresolved_by_name": dict(unresolved_by_name),
        "layer": layer,
        "scope": {
            "aggregation_key": "feature.properties.municipality exact source string",
            "normalization": "NONE",
            "identity_effect": "NONE",
            "geometry_effect": "NONE",
            "state": scope_state,
        },
        "provenance": {
            "layer_source": layer_manifest,
            "municipio_source": municipio_manifest,
            "loaded_at": "request_time",
        },
    }


@app.get("/catalog")
async def layer_catalog():
    """Layer Catalog: the visibility-class → family → layer folder tree (labels only,
    no geometry). Source of truth: configs/layer_catalog.yaml. Nothing in the
    frontend calls this route: its layer tree reads GET /gis/catalog, which joins
    this tree with each layer's data source and query metadata."""
    if not _LAYER_CATALOG:
        raise HTTPException(503, "layer catalog unavailable")
    return _LAYER_CATALOG

# ─── Spatial scene registry ─────────────────────────────────────────────────────
# Read-only exposure of configs/spatial_boundaries.yaml and
# configs/spatial_layer_bindings.yaml — additive to /geo/{layer}.geojson and
# /catalog, neither of which this touches. See schemas/spatial_boundary.schema.json
# and schemas/spatial_layer_binding.schema.json for the shape of each file.

BOUNDARY_REGISTRY_PATH = ROOT / "configs" / "spatial_boundaries.yaml"
LAYER_BINDING_REGISTRY_PATH = ROOT / "configs" / "spatial_layer_bindings.yaml"


def _load_spatial_yaml(path: Path) -> dict:
    try:
        import yaml
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        log.warning("spatial registry not found at %s", path)
        return {}
    except Exception as exc:  # noqa: BLE001 — malformed YAML must never take the API offline
        log.warning("failed to load spatial registry %s (%s)", path, exc)
        return {}


_BOUNDARY_REGISTRY = _load_spatial_yaml(BOUNDARY_REGISTRY_PATH)
_LAYER_BINDING_REGISTRY = _load_spatial_yaml(LAYER_BINDING_REGISTRY_PATH)


@app.get("/spatial/capabilities")
async def spatial_capabilities():
    """What the spatial runtime can actually do right now — not aspirational.

    cesium is True as of Phase 2: server/frontend ships a lazily-loaded
    CesiumRegionalRuntime behind the SpatialRuntime seam. Its base is Google's
    photorealistic 3D tiles when the build has a Cesium ion token, otherwise a
    grid globe with no imagery. Over that base it draws the site markers and,
    while the Municipios layer is on, the municipio outlines; no catalog layer
    is bound to it (every binding stays cesium_enabled: false). There is no
    terrain of its own (Phase 4, gated on the GEBCO vertical-datum work), and
    it falls back to MapLibre when WebGL is unavailable. Note this flag
    describes the frontend build, not this backend process.
    """
    return {
        "runtimes": {"maplibre": True, "cesium": True},
        "boundary_registry_loaded": bool(_BOUNDARY_REGISTRY),
        "layer_binding_registry_loaded": bool(_LAYER_BINDING_REGISTRY),
    }


@app.get("/spatial/scene")
async def spatial_scene():
    """The regional scene descriptor: boundary registry + context-buffer policy.

    Boundary entries carry their own `status` (unresolved/provisional/resolved)
    and `geometry` (null when unresolved) — callers must check `status` rather
    than assume `geometry` is populated. Source: configs/spatial_boundaries.yaml.
    """
    if not _BOUNDARY_REGISTRY:
        raise HTTPException(503, "spatial boundary registry unavailable")
    return _BOUNDARY_REGISTRY


@app.get("/spatial/layers")
async def spatial_layer_bindings():
    """Rendering metadata for layers named in the Layer Catalog.

    Source of truth: configs/spatial_layer_bindings.yaml. Does not replace
    /catalog (labels only) or /geo/{layer}.geojson (actual features).
    """
    if not _LAYER_BINDING_REGISTRY:
        raise HTTPException(503, "spatial layer binding registry unavailable")
    return _LAYER_BINDING_REGISTRY


@app.get("/spatial/boundaries/{boundary_id}.geojson")
async def spatial_boundary_geometry(boundary_id: str):
    """Actual geometry for a resolved/provisional boundary registry entry.

    Looks up boundary_id in configs/spatial_boundaries.yaml, follows its
    geometry_ref (a data/ file, regenerated by
    server/ingestion/ingest_pr_boundaries.py — gitignored, not committed) and
    serves it. 404 for an unknown boundary_id; 503 if geometry_ref is set but
    the file hasn't been generated yet on this deployment.
    """
    # Read defensively, matching _load_spatial_yaml: a hand-edited or partially
    # written registry must degrade to a 404/503 for the affected entry, never a
    # 500. Entries that aren't mappings (or lack boundary_id) are skipped rather
    # than raising, so one malformed entry can't take the whole route down.
    boundaries = _BOUNDARY_REGISTRY.get("boundaries") or []
    if not isinstance(boundaries, list):
        raise HTTPException(503, "spatial boundary registry is malformed")
    entry = next(
        (
            b
            for b in boundaries
            if isinstance(b, dict) and b.get("boundary_id") == boundary_id
        ),
        None,
    )
    if entry is None:
        raise HTTPException(404, f"unknown boundary '{boundary_id}'")
    ref = entry.get("geometry_ref")
    if not ref:
        status = entry.get("status", "unknown")
        raise HTTPException(
            404,
            f"boundary '{boundary_id}' has no geometry_ref (status={status})",
        )
    path = ROOT / ref
    if not path.exists():
        raise HTTPException(
            503,
            f"geometry for '{boundary_id}' not generated yet — "
            f"run server/ingestion/ingest_pr_boundaries.py",
        )
    return FileResponse(str(path), media_type="application/geo+json")

# ─── GIS viewer API (/gis/*) ────────────────────────────────────────────────────
# Identify / search / AOI query / export over the layers this backend already
# serves at /geo/{layer}.geojson. The catalog is derived from the three layer
# registries (configs/layer_catalog.yaml, spatial_layer_bindings.yaml,
# gis_layer_interaction.yaml); see docs/GIS_VIEWER_API.md and
# schemas/gis_layer_catalog_v1.schema.json / gis_query_v1.schema.json.

from server.backend.gis_api import build_gis_router  # noqa: E402
from spiderweb.gis_catalog import build_gis_catalog  # noqa: E402
from spiderweb.gis_location import containing_feature, grid_v2_cursor_lookup  # noqa: E402

GIS_INTERACTION_PATH = ROOT / "configs" / "gis_layer_interaction.yaml"
_GIS_INTERACTION = _load_spatial_yaml(GIS_INTERACTION_PATH)
_GIS_DB_LAYERS = {"sites": _sites_from_db, "anomalies": _anomalies_from_db}


def _gis_data_available(layer_id: str) -> bool:
    if layer_id in ADMIN_REFERENCE_IDS:
        return admin_reference_status(ROOT, layer_id)[0]
    if layer_id in _GIS_DB_LAYERS:
        return DB_PATH.exists()
    return _find_geojson(layer_id) is not None


def _gis_catalog() -> dict:
    if not _LAYER_CATALOG:
        raise HTTPException(503, "layer catalog unavailable")
    public_status = {layer: admin_reference_status(ROOT, layer) for layer in ADMIN_REFERENCE_IDS}

    def availability(layer_id: str) -> bool:
        if layer_id in public_status:
            return public_status[layer_id][0]
        return _gis_data_available(layer_id)

    catalog = build_gis_catalog(
        _LAYER_CATALOG,
        _LAYER_BINDING_REGISTRY,
        _GIS_INTERACTION,
        data_available=availability,
    )
    for layer in catalog["layers"]:
        if layer["layer_id"] in public_status and not layer.get("data_available"):
            layer["blocked_reason"] = public_status[layer["layer_id"]][1]
    return catalog


async def _gis_load_features(layer_id: str) -> tuple[list[dict], dict]:
    if layer_id in ADMIN_REFERENCE_IDS:
        return await _load_admin_features(layer_id)
    db_loader = _GIS_DB_LAYERS.get(layer_id)
    if db_loader is not None:
        try:
            collection = await db_loader()
        except sqlite3.Error as exc:  # table not migrated/seeded on this deployment
            log.warning("gis: %s unavailable from priis.db (%s)", layer_id, exc)
            return [], {"exists": False, "source": "priis.db", "error": str(exc)}
        return collection["features"], {"exists": True, "source": "priis.db"}
    path = _find_geojson(layer_id)
    expected = _LAYER_PATH_OVERRIDES.get(layer_id, ROOT / "data" / f"{layer_id}.geojson")
    return await _load_geojson_source(path, expected)


async def _gis_location_context(lon: float, lat: float, loader) -> dict:
    context: dict = {"grid_v2": grid_v2_cursor_lookup(lon, lat)}
    for layer_id in ("municipios", "barrios"):
        try:
            features, manifest = await loader(layer_id)
        except HTTPException as exc:
            if exc.status_code != 503:
                raise
            context[layer_id[:-1]] = None
            context[f"{layer_id[:-1]}_status"] = "UNAVAILABLE"
            continue
        if not manifest.get("exists"):
            context[f"{layer_id[:-1]}_status"] = "UNAVAILABLE"
        context[layer_id[:-1]] = (
            containing_feature(features, lon, lat) if manifest.get("exists") else None
        )
    return context


app.include_router(
    build_gis_router(
        producer_repo="spiderweb-pr",
        catalog_provider=_gis_catalog,
        feature_loader=_gis_load_features,
        location_context=_gis_location_context,
    )
)

# ─── RAG / Query ───────────────────────────────────────────────────────────────

class RagQueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=1000)
    top_k: int = Field(default=5, ge=1, le=20)
    no_context: bool = False


# The historical CLI is explicitly a PRUAP social-data pipeline, not an
# admitted Spiderweb geographic corpus. The index entrypoint was also wrong.
# Do not repair the path by silently activating cross-domain indexing, model
# downloads, or context-free answers under a GIS evidence claim.
_RAG_UNAVAILABLE = "Live RAG unavailable: no admitted Spiderweb evidence corpus"


@app.post("/rag/query", dependencies=[Depends(require_write_access)])
async def rag_query(req: RagQueryRequest):
    raise HTTPException(503, _RAG_UNAVAILABLE)


@app.post("/rag/index", dependencies=[Depends(require_write_access)])
async def rag_index():
    raise HTTPException(503, _RAG_UNAVAILABLE)
