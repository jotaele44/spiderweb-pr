"""HTTP API for the geospatial visualization engine (``viz_engine``).

Off by default: ``server/backend/main.py`` mounts this router only when
``SPIDERWEB_VIZ_ENABLED=1``.  The engine is fixture-certified and nothing in
production calls it yet.

Routes::

    GET  /v1/viz/snapshots
    POST /v1/viz/render
    GET  /v1/viz/renders/{render_id}/artifact
    GET  /v1/viz/renders/{render_id}/receipt
    GET  /v1/viz/renders/{render_id}/export

Boundaries that are deliberate:

* A client names a snapshot by id.  Ids are matched against ``^[a-z0-9_-]+$`` and
  looked up as immediate children of one configured directory; no client-supplied
  path is ever opened.
* A render is stored under its ``render_id`` (a hash of the snapshot manifest, view,
  config and renderer version), so the same request always lands in the same place
  and a different request can never overwrite it.  Extra formats do not change the id:
  asking again keeps the formats already made and adds the new ones.
* A render that fails validation is still returned, watermarked, with its receipt, so
  the failure can be seen.  It is never exportable: ``export`` answers 409 unless the
  receipt is PASS and the files on disk still match it.
* The artifact is served with ``Content-Security-Policy: sandbox`` and no scripts, and
  the front end shows it as an image.

Errors follow the backend convention: ``HTTPException`` with a plain-string ``detail``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from server.backend.operator_access import require_write_access
from viz_engine.engine import (
    PublicationBlocked,
    RenderResult,
    render,
    validated_publication_bytes,
)
from viz_engine.exports import MEDIA_TYPES as FORMAT_MEDIA_TYPES
from viz_engine.receipt import render_id_for
from viz_engine.snapshot import SnapshotIntegrityError, load_snapshot

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT_ID = re.compile(r"^[a-z0-9_\-]+$")
RENDER_ID = re.compile(r"^[0-9a-f]{64}$")
MEDIA_TYPES = {".svg": "image/svg+xml", ".gltf": "model/gltf+json"}
ARTIFACT_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
    "X-Content-Type-Options": "nosniff",
}


class RenderRequest(BaseModel):
    snapshot: str = Field(min_length=1, max_length=80)
    view: Literal["xy", "section", "3d"]
    config: dict[str, Any] = Field(default_factory=dict)
    formats: list[str] = Field(default_factory=list, max_length=8)


def _contained(root: Path, name: str) -> Path:
    """``root/name`` as a real path, refused unless it stays inside ``root``.

    The id regexes already exclude separators and ``..``; this also resolves symlinks,
    so a link inside ``root`` that points elsewhere is refused too.
    """
    base = os.path.realpath(root)
    full = os.path.realpath(os.path.join(base, name))
    if not full.startswith(base + os.sep):
        raise HTTPException(status_code=422, detail="path escapes its directory")
    return Path(full)


def default_snapshots_dir() -> Path:
    return Path(
        os.environ.get("SPIDERWEB_VIZ_SNAPSHOTS") or ROOT / "registry" / "viz_snapshots"
    )


def default_outputs_dir() -> Path:
    return Path(os.environ.get("SPIDERWEB_VIZ_OUTPUTS") or ROOT / "outputs" / "viz")


def _scene_validator(schema_path: Path) -> Any:
    import jsonschema

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


def create_router(
    snapshots_dir: Path | None = None,
    outputs_dir: Path | None = None,
    scene_schema: Path = ROOT / "schemas" / "viz_scene_v1.schema.json",
) -> APIRouter:
    """Build the router.  Paths are arguments so a test can use temporary ones."""

    snapshots = Path(snapshots_dir) if snapshots_dir else default_snapshots_dir()
    outputs = Path(outputs_dir) if outputs_dir else default_outputs_dir()
    validator = _scene_validator(scene_schema)
    router = APIRouter(prefix="/v1/viz", tags=["viz"])
    writing = threading.Lock()  # one render at a time reads and replaces a receipt

    def snapshot_dir(snapshot_id: str) -> Path:
        if not SNAPSHOT_ID.fullmatch(snapshot_id):
            raise HTTPException(status_code=422, detail="invalid snapshot id")
        path = _contained(snapshots, snapshot_id)
        if not (path / "snapshot.json").is_file():
            raise HTTPException(status_code=404, detail="unknown snapshot")
        return path

    def render_dir(render_id: str) -> Path:
        if not RENDER_ID.fullmatch(render_id):
            raise HTTPException(status_code=422, detail="invalid render id")
        path = _contained(outputs, render_id)
        if not (path / "receipt.json").is_file():
            raise HTTPException(status_code=404, detail="unknown render")
        return path

    def stored(render_id: str) -> RenderResult:
        path = render_dir(render_id)
        receipt = json.loads((path / "receipt.json").read_text(encoding="utf-8"))
        name = str(receipt["output"]["file"])
        files = [name, *(str(entry["file"]) for entry in receipt.get("outputs", []))]
        if any(Path(file).name != file for file in files):
            raise HTTPException(
                status_code=409, detail="stored receipt names a file outside its render"
            )
        return RenderResult(
            artifact=path / name,
            receipt_path=path / f"{name}.receipt.json",
            receipt=receipt,
        )

    def formats_made(out: Path) -> list[str]:
        """Formats an earlier request for the same render already stored in *out*."""
        try:
            receipt = json.loads((out / "receipt.json").read_text(encoding="utf-8"))
            made = {entry["format"] for entry in receipt.get("outputs", [])}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return []  # nothing stored, or unreadable: this render replaces it
        return [fmt for fmt in FORMAT_MEDIA_TYPES if fmt in made]

    def chosen(result: RenderResult, fmt: str | None) -> tuple[Path, str]:
        """File and media type of a format the receipt lists; the artifact by default."""
        try:
            path, _ = result.output(fmt)
        except KeyError as exc:
            raise HTTPException(
                status_code=404, detail="this render has no such format"
            ) from exc
        fallback = "application/octet-stream"
        if fmt is None:
            return path, MEDIA_TYPES.get(path.suffix, fallback)
        return path, FORMAT_MEDIA_TYPES.get(fmt, fallback)

    @router.get("/snapshots")
    def list_snapshots() -> dict[str, Any]:
        found = []
        if snapshots.is_dir():
            for child in sorted(snapshots.iterdir()):
                manifest_path = child / "snapshot.json"
                if not SNAPSHOT_ID.fullmatch(child.name) or not manifest_path.is_file():
                    continue
                try:
                    m = json.loads(manifest_path.read_text(encoding="utf-8"))
                    found.append(
                        {
                            "id": child.name,
                            "snapshot_id": m["snapshot_id"],
                            "version": m["version"],
                            "crs": m["crs"],
                            "vertical_datum": m["vertical_datum"],
                            "extent": m["extent"],
                            "layers": [
                                {"layer_id": e["layer_id"], "kind": e["kind"]}
                                for e in m["layers"]
                            ],
                        }
                    )
                except (OSError, ValueError, KeyError) as exc:
                    log.warning("viz snapshot %s unreadable: %s", child.name, exc)
        return {"snapshots": found}

    @router.post("/render", dependencies=[Depends(require_write_access)])
    def render_view(body: RenderRequest) -> dict[str, Any]:
        src = snapshot_dir(body.snapshot)
        errors = sorted(validator.iter_errors(body.config), key=lambda e: list(e.path))
        if errors:
            where = ".".join(str(p) for p in errors[0].path) or "config"
            raise HTTPException(status_code=422, detail=f"{where}: {errors[0].message}")
        if body.view == "section" and not body.config.get("transect"):
            raise HTTPException(status_code=422, detail="section view needs a transect")
        try:
            snap = load_snapshot(src)  # verifies every layer hash
            render_id = render_id_for(snap, body.view, body.config)
            out = _contained(outputs, render_id)
            with writing:
                formats = sorted({*body.formats, *formats_made(out)})
                result = render(src, body.view, body.config, out, formats)
                (out / "receipt.json").write_text(
                    json.dumps(result.receipt, sort_keys=True), encoding="utf-8"
                )
        except SnapshotIntegrityError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        base = f"/v1/viz/renders/{render_id}"
        return {
            "render_id": render_id,
            "status": result.status,
            "publication_ready": result.receipt["publication_ready"],
            "receipt": result.receipt,
            "artifact_url": f"{base}/artifact",
            "receipt_url": f"{base}/receipt",
            "export_url": f"{base}/export",
        }

    @router.get("/renders/{render_id}/artifact")
    def artifact(render_id: str, format: str | None = None) -> FileResponse:
        path, media_type = chosen(stored(render_id), format)
        return FileResponse(
            path,
            media_type=media_type,
            headers=ARTIFACT_HEADERS,
        )

    @router.get("/renders/{render_id}/receipt")
    def receipt(render_id: str) -> dict[str, Any]:
        return stored(render_id).receipt

    @router.get("/renders/{render_id}/export")
    def export(render_id: str, format: str | None = None) -> Response:
        result = stored(render_id)
        if (
            result.status == "PASS"
        ):  # a FAIL render is refused below, whatever the format
            path, media_type = chosen(result, format)
        else:
            path, media_type, format = result.artifact, "", None
        try:
            data, _ = validated_publication_bytes(result, format)
        except PublicationBlocked as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return Response(
            data,
            media_type=media_type,
            headers={
                **ARTIFACT_HEADERS,
                "Content-Disposition": "attachment; filename*=UTF-8''"
                + quote(path.name, safe=""),
            },
        )

    return router
