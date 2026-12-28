"""Isolated real public TIGER municipios API; compare admitted AOIs independently."""

import csv
import hashlib
import io
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from shapely.geometry import shape

from tests.fixtures.public_admin_fixture import ROOT, app
from tests.test_gis_aoi_topology import INVALID, VALID

client = TestClient(app)
raw = client.get("/geo/municipios.geojson")
assert raw.status_code == 200
digest = hashlib.sha256(raw.content).hexdigest()
manifest = json.loads((ROOT / "data/tiger/2025/manifest.json").read_text())
assert digest == next(
    x["output"]["sha256"] for x in manifest["layers"] if x["layer"] == "municipios"
)
features = [
    (f["properties"]["GEOID"], shape(f["geometry"])) for f in raw.json()["features"]
]
assert len(features) == 78


# Keep the synthetic topology intact while scaling it to the public PR region.
def shift(v):
    if isinstance(v[0], (int, float)):
        return [-67.2 + v[0] * 0.15, 17.85 + v[1] * 0.065]
    return [shift(x) for x in v]


results = []
for name, geom in VALID:
    mapped = {"type": geom["type"], "coordinates": shift(geom["coordinates"])}
    aoi = shape(mapped)
    assert aoi.is_valid
    expected = {key for key, g in features if aoi.intersects(g)}
    request = {
        "geometry": {"type": "polygon", "geojson": mapped},
        "layers": ["municipios"],
        "limit_per_layer": 500,
    }
    response = client.post("/gis/query", json=request)
    assert response.status_code == 200, response.text[:250]
    layer = response.json()["layers"][0]
    assert {f["id"] for f in layer["features"]} == expected, (
        name,
        layer["matched_count"],
        len(expected),
    )
    assert (
        layer["matched_count"] == len(expected)
        and layer["excluded_count"] == 0
        and not layer["truncated"]
    )
    geo = client.post("/gis/export", json={**request, "format": "geojson"})
    assert geo.status_code == 200
    assert {f["id"] for f in geo.json()["features"]} == expected
    csv_response = client.post("/gis/export", json={**request, "format": "csv"})
    assert csv_response.status_code == 200
    assert {
        r["feature_id"] for r in csv.DictReader(io.StringIO(csv_response.text))
    } == expected
    results.append(
        {"scenario": name, "matched": len(expected), "query_geojson_csv_exact": True}
    )
negatives = []
for name, geom in INVALID:
    mapped = {"type": geom["type"], "coordinates": shift(geom["coordinates"])}
    request = {
        "geometry": {"type": "polygon", "geojson": mapped},
        "layers": ["municipios"],
    }
    responses = [
        client.post("/gis/query", json=request),
        client.post("/gis/export", json=request),
    ]
    # Point touches can be OGC-valid; the documented conservative AOI subset refuses them.
    negatives.append(
        {
            "scenario": name,
            "ogc_valid": shape(mapped).is_valid,
            "status": [r.status_code for r in responses],
        }
    )
    assert all(r.status_code == 422 for r in responses), (
        name,
        [r.status_code for r in responses],
    )
assert client.get("/geo/municipios.geojson").content == raw.content
output = {
    "source_sha256": digest,
    "public_source_denominator": 78,
    "valid": results,
    "negative": negatives,
    "source_unchanged": True,
}
path = Path(os.environ["EVIDENCE"])
path.mkdir(parents=True, exist_ok=True)
(path / "public-topology-replay.json").write_text(json.dumps(output, indent=2))
print(json.dumps(output, indent=2))
