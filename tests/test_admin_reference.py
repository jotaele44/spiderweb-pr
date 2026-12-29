"""Frozen public admin source admission, using only synthetic public polygons."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.backend import main
from server.backend.admin_reference import admin_reference_status, load_admin_reference

LAYER = "municipios"
RAW = json.dumps({
    "type": "FeatureCollection",
    "features": [{
        "type": "Feature",
        "id": "951",
        "properties": {"GEOID": "72127", "NAME": "Synthetic fixture A"},
        "geometry": {"type": "Polygon", "coordinates": [[
            [-66.36, 17.74], [-66.34, 17.74], [-66.34, 17.76],
            [-66.36, 17.76], [-66.36, 17.74],
        ]]},
    }],
}).encode()
SHA = hashlib.sha256(RAW).hexdigest()
BBOX = {"type": "bbox", "west": -66.4, "east": -66.3, "south": 17.7, "north": 17.8}


@pytest.fixture
def public_fixture(tmp_path, monkeypatch):
    data = tmp_path / "data"
    manifest_dir = data / "tiger/2025"
    manifest_dir.mkdir(parents=True)
    (manifest_dir / "manifest.json").write_text(json.dumps({
        "year": 2025, "layers": [{
            "layer": LAYER,
            "output": {"path": f"{LAYER}.geojson", "crs": "EPSG:4326", "sha256": SHA,
                       "bytes": len(RAW), "feature_count": 1},
        }],
    }))
    artifact = data / f"{LAYER}.geojson"
    artifact.write_bytes(RAW)
    outputs = tmp_path / "outputs"
    outputs.mkdir()
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "OUTPUT_DIR", outputs)
    monkeypatch.setattr(main, "DB_PATH", tmp_path / "never-open.db")
    monkeypatch.setattr(main, "_LAYER_PATH_OVERRIDES", {})
    monkeypatch.setattr(main, "_GIS_DB_LAYERS", {})
    monkeypatch.setattr(main, "_ALLOWED_LAYERS", {LAYER})
    # Actual registered metadata, isolated public-only scope. No other
    # producer files or records are opened.
    families = [
        {**f, "layers": [l for l in f["layers"] if l["layer_id"] == LAYER]}
        for f in main._LAYER_CATALOG["families"] if f["id"] == "admin_geographies"
    ]
    monkeypatch.setattr(main, "_LAYER_CATALOG", {**main._LAYER_CATALOG, "families": families})
    monkeypatch.setattr(main, "_GIS_INTERACTION", {
        **main._GIS_INTERACTION, "layers": {LAYER: main._GIS_INTERACTION["layers"][LAYER]},
    })
    app = FastAPI()
    app.include_router(main.app.router)
    return TestClient(app), artifact, outputs


def test_exact_raw_response_and_canonical_computed_identity(public_fixture):
    client, artifact, outputs = public_fixture
    (outputs / artifact.name).write_text('{"type":"FeatureCollection","features":[]}')
    response = client.get(f"/geo/{LAYER}.geojson")
    assert response.status_code == 200 and response.content == RAW
    assert response.headers["x-spiderweb-reference-sha256"] == SHA
    assert response.headers["x-spiderweb-reference-count"] == "1"
    assert response.json()["features"][0]["id"] == "951"  # raw bytes preserved
    assert client.get("/gis/catalog").json()["layers"][0]["data_available"] is True
    search = client.get("/gis/search", params={"q":"Synthetic fixture A","layers": LAYER}).json()
    assert search["hits"][0]["feature_id"] == "72127"
    identify = client.get("/gis/identify", params={"lon": -66.35, "lat":17.75, "layers": LAYER}).json()
    assert identify["hits"][0]["feature_id"] == "72127"
    assert identify["location"]["municipio"]["id"] == "72127"
    body = {"geometry": BBOX, "layers":[LAYER]}
    query = client.post("/gis/query", json=body).json()
    assert query["layers"][0]["features"][0]["id"] == "72127"
    exported = client.post("/gis/export", json={**body,"format":"geojson"}).json()
    assert exported["features"][0]["id"] == "72127"
    assert exported["features"][0]["properties"]["GEOID"] == "72127"
    assert artifact.read_bytes() == RAW


def test_missing_canonical_does_not_fallback_to_shadow(public_fixture):
    client, artifact, outputs = public_fixture
    (outputs / artifact.name).write_bytes(RAW)
    artifact.unlink()
    cat = client.get("/gis/catalog").json()["layers"][0]
    assert cat["data_available"] is False
    assert "missing" in cat["blocked_reason"]
    response = client.get(f"/geo/{LAYER}.geojson")
    assert response.status_code == 200
    assert response.headers["x-spiderweb-reference-state"] == "UNAVAILABLE"
    assert response.json()["features"] == []
    query = client.post("/gis/query", json={"geometry": BBOX,"layers":[LAYER]}).json()
    assert query["layers"][0]["matched_count"] == 0 and query["layers"][0]["error"]


def test_same_length_altered_canonical_fails_closed_on_every_read(public_fixture):
    client, artifact, outputs = public_fixture
    (outputs / artifact.name).write_bytes(RAW)
    artifact.write_bytes(RAW.replace(b"fixture A",b"fixture B"))
    assert artifact.stat().st_size == len(RAW)
    assert client.get("/gis/catalog").json()["layers"][0]["data_available"] is False
    response = client.get(f"/geo/{LAYER}.geojson")
    assert response.status_code == 503 and "fingerprint mismatch" in response.json()["detail"]
    assert client.get("/gis/search",params={"q":"Synthetic", "layers":LAYER}).status_code == 503
    assert client.post("/gis/query",json={"geometry": BBOX,"layers":[LAYER]}).status_code == 503
    assert client.post("/gis/export",json={"geometry": BBOX,"layers":[LAYER],"format":"geojson"}).status_code == 503
    artifact.write_bytes(RAW)
    assert client.get(f"/geo/{LAYER}.geojson").content == RAW


def test_manifest_mismatch_and_unknown_layer_rejected(public_fixture):
    _client, artifact, _outputs = public_fixture
    root = artifact.parent.parent
    manifest = root / "data/tiger/2025/manifest.json"
    obj = json.loads(manifest.read_text())
    obj["layers"][0]["output"]["path"] = "../alternate.geojson"
    manifest.write_text(json.dumps(obj))
    assert not admin_reference_status(root,LAYER)[0]
    assert not admin_reference_status(root,"sites")[0]
    from server.backend.admin_reference import AdminReferenceUnavailable
    with pytest.raises(AdminReferenceUnavailable):
        load_admin_reference(root,LAYER)
