"""AOI request admission uses only synthetic records; never producer data."""

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.backend.gis_api import build_gis_router
from tests.test_gis_aoi_topology import INVALID, VALID


@pytest.fixture
def routed():
    calls = []

    async def load(layer):
        calls.append(layer)
        return (
            [
                {
                    "type": "Feature",
                    "id": "same-id",
                    "geometry": {"type": "Point", "coordinates": [1, 1]},
                    "properties": {},
                }
            ],
            {"exists": True},
        )

    app = FastAPI()
    app.include_router(
        build_gis_router(
            producer_repo="synthetic",
            catalog_provider=lambda: {
                "layers": [
                    {"layer_id": x, "query_modes": ["polygon"], "exportable": True}
                    for x in ("a", "b")
                ]
            },
            feature_loader=load,
        )
    )
    return TestClient(app), calls


def body(coords, layers):
    return {
        "geometry": {
            "type": "polygon",
            "geojson": {"type": "Polygon", "coordinates": [coords]},
        },
        "layers": layers,
    }


@pytest.mark.parametrize("route", ["/gis/query", "/gis/export"])
@pytest.mark.parametrize(
    "coords",
    [
        [[0, 0], [2, 2], [0, 2], [2, 0]],
        [[0, 0], [1, 0], [2, 0]],
        [[0, 0], [2, 0], [2, 2], [2, 0]],
    ],
)
def test_invalid_aoi_refused_before_loading(route, coords, routed):
    client, calls = routed
    assert client.post(route, json=body(coords, ["a"])).status_code == 422
    assert calls == []


@pytest.mark.parametrize("route", ["/gis/query", "/gis/export"])
def test_duplicate_layer_refused_before_loading(route, routed):
    client, calls = routed
    assert (
        client.post(
            route, json=body([[0, 0], [2, 0], [2, 2], [0, 2]], ["a", "a"])
        ).status_code
        == 422
    )
    assert calls == []


def test_distinct_layer_matches_not_distinct_identities(routed):
    client, calls = routed
    response = client.post(
        "/gis/query", json=body([[0, 0], [2, 0], [2, 2], [0, 2]], ["a", "b"])
    )
    assert response.status_code == 200
    assert calls == ["a", "b"]
    data = response.json()
    assert data["total_matched"] == 2
    assert [layer["matched_count"] for layer in data["layers"]] == [1, 1]
    assert (
        len({record["id"] for layer in data["layers"] for record in layer["features"]})
        == 1
    )


@pytest.mark.parametrize("route", ["/gis/query", "/gis/export"])
@pytest.mark.parametrize(("name", "geometry"), INVALID, ids=[x[0] for x in INVALID])
def test_cross_ring_aoi_rejected_before_loader(route, name, geometry, routed):
    client, calls = routed
    response = client.post(
        route,
        json={"geometry": {"type": "polygon", "geojson": geometry}, "layers": ["a"]},
    )
    assert response.status_code == 422
    assert calls == []


@pytest.mark.parametrize("route", ["/gis/query", "/gis/export"])
@pytest.mark.parametrize(("name", "geometry"), VALID, ids=[x[0] for x in VALID])
def test_valid_cross_ring_aoi_reaches_loader(route, name, geometry, routed):
    client, calls = routed
    response = client.post(
        route,
        json={"geometry": {"type": "polygon", "geojson": geometry}, "layers": ["a"]},
    )
    assert response.status_code == 200
    assert calls == ["a"]
