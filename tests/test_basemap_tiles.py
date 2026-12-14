"""Base-map tile cache route: offline, with a stubbed upstream."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from server.backend import basemap_tiles as bm  # noqa: E402
from server.backend import eri_imagery as eri  # noqa: E402

PNG = eri.PNG_SIGNATURE + b"tile-bytes"
# z/x/y of a tile over San Juan, inside the served region.
SAN_JUAN = (10, 323, 458)


class Upstream:
    """Stands in for the tile server; counts calls and can be switched off."""

    def __init__(self, body: bytes = PNG) -> None:
        self.body = body
        self.urls: list[str] = []
        self.online = True

    def __call__(self, url: str) -> bytes:
        self.urls.append(url)
        if not self.online:
            raise OSError("network unreachable")
        return self.body


def make_client(
    tmp_path, upstream, budget=bm.DEFAULT_CACHE_BYTES, template=bm.DEFAULT_UPSTREAM
):
    service = bm.BasemapTileService(
        eri.DiskTileCache(tmp_path / "cache", budget, label="base-map"),
        template=template,
        fetch=upstream,
    )
    app = FastAPI()
    app.include_router(bm.create_router(service))
    return TestClient(app), service


def tile_url(z, x, y):
    return f"/basemap/{z}/{x}/{y}.png"


def test_san_juan_fixture_is_in_the_region():
    west, south, east, north = eri.tile_bounds_lonlat(*SAN_JUAN)
    assert west < -66.1 < east and south < 18.45 < north


def test_first_request_fetches_then_the_cache_answers_offline(tmp_path):
    upstream = Upstream()
    client, _ = make_client(tmp_path, upstream)

    first = client.get(tile_url(*SAN_JUAN))
    assert first.status_code == 200
    assert first.content == PNG
    assert first.headers["content-type"] == "image/png"
    assert first.headers["x-basemap-cache"] == "miss"
    assert upstream.urls == ["https://tile.openstreetmap.org/10/323/458.png"]

    upstream.online = False
    second = client.get(tile_url(*SAN_JUAN))
    assert second.status_code == 200
    assert second.content == PNG
    assert second.headers["x-basemap-cache"] == "hit"
    assert len(upstream.urls) == 1  # the cache answered; nothing went upstream


def test_cache_survives_a_new_service_on_the_same_directory(tmp_path):
    client, _ = make_client(tmp_path, Upstream())
    assert client.get(tile_url(*SAN_JUAN)).status_code == 200

    offline = Upstream()
    offline.online = False
    restarted, _ = make_client(tmp_path, offline)
    assert restarted.get(tile_url(*SAN_JUAN)).content == PNG
    assert offline.urls == []


def test_upstream_failure_is_502_and_caches_nothing(tmp_path):
    upstream = Upstream()
    upstream.online = False
    client, service = make_client(tmp_path, upstream)

    response = client.get(tile_url(*SAN_JUAN))
    assert response.status_code == 502
    assert "upstream is unavailable" in response.json()["detail"]
    assert service.disk.stats()["entries"] == 0

    upstream.online = True  # back online: the same tile is fetched and kept
    assert client.get(tile_url(*SAN_JUAN)).status_code == 200
    assert service.disk.stats()["entries"] == 1


@pytest.mark.parametrize(
    "body", [b"<html>blocked</html>", b"", eri.PNG_SIGNATURE + b"x" * bm.MAX_TILE_BYTES]
)
def test_a_reply_that_is_not_a_tile_is_refused_and_not_cached(tmp_path, body):
    client, service = make_client(tmp_path, Upstream(body))
    assert client.get(tile_url(*SAN_JUAN)).status_code == 502
    assert service.disk.stats()["entries"] == 0


@pytest.mark.parametrize(
    "z,x,y",
    [
        (20, 0, 0),  # above the maximum zoom
        (-1, 0, 0),
        (3, 8, 0),  # x out of range for the zoom
        (3, 0, 9),
        (10, 512, 340),  # a real tile, but over Europe
        (7, 0, 0),  # just above the world zoom, far from the region
    ],
)
def test_tiles_outside_the_zoom_range_or_region_never_reach_upstream(tmp_path, z, x, y):
    upstream = Upstream()
    client, _ = make_client(tmp_path, upstream)
    assert client.get(tile_url(z, x, y)).status_code == 404
    assert upstream.urls == []


def test_the_service_itself_refuses_to_build_a_url_for_an_unserved_tile(tmp_path):
    upstream = Upstream()
    _, service = make_client(tmp_path, upstream)
    with pytest.raises(bm.UpstreamUnavailable):
        service.tile(10, 512, 340)  # over Europe, reached without the route's check
    assert upstream.urls == []
    with pytest.raises(ValueError):
        bm.upstream_url(bm.DEFAULT_UPSTREAM, 3, -1, 0)
    assert (
        bm.upstream_url(bm.DEFAULT_UPSTREAM, *SAN_JUAN)
        == "https://tile.openstreetmap.org/10/323/458.png"
    )


def test_low_zooms_are_served_worldwide(tmp_path):
    upstream = Upstream()
    client, _ = make_client(tmp_path, upstream)
    assert client.get(tile_url(bm.WORLD_MAX_ZOOM, 0, 0)).status_code == 200
    assert bm.tile_allowed(0, 0, 0)
    assert bm.tile_allowed(*SAN_JUAN)
    assert bm.tile_allowed(bm.MAX_ZOOM, 323 * 2**9, 458 * 2**9)


def test_non_integer_coordinates_are_rejected_before_any_fetch(tmp_path):
    upstream = Upstream()
    client, _ = make_client(tmp_path, upstream)
    assert client.get("/basemap/10/323/..%2f..%2fetc.png").status_code in (404, 422)
    assert client.get("/basemap/10/abc/459.png").status_code == 422
    assert upstream.urls == []


def test_budget_evicts_the_least_recently_used_tiles(tmp_path):
    budget = len(PNG) * 3
    client, service = make_client(tmp_path, Upstream(), budget=budget)
    z, x, y = SAN_JUAN
    for offset in range(6):
        assert client.get(tile_url(z, x + offset, y)).status_code == 200
    stats = service.disk.stats()
    assert stats["bytes"] <= budget
    assert 0 < stats["entries"] < 6


def test_zero_budget_serves_without_storing(tmp_path):
    upstream = Upstream()
    client, service = make_client(tmp_path, upstream, budget=0)
    assert client.get(tile_url(*SAN_JUAN)).status_code == 200
    assert client.get(tile_url(*SAN_JUAN)).headers["x-basemap-cache"] == "miss"
    assert len(upstream.urls) == 2
    assert not (tmp_path / "cache" / "tiles").exists()


def test_a_different_upstream_does_not_reuse_the_other_ones_tiles(tmp_path):
    first, _ = make_client(tmp_path, Upstream())
    assert first.get(tile_url(*SAN_JUAN)).status_code == 200

    other = Upstream(eri.PNG_SIGNATURE + b"other-style")
    second, _ = make_client(
        tmp_path, other, template="https://tiles.example.org/{z}/{x}/{y}.png"
    )
    response = second.get(tile_url(*SAN_JUAN))
    assert response.headers["x-basemap-cache"] == "miss"
    assert other.urls == ["https://tiles.example.org/10/323/458.png"]


def test_cache_report_has_no_local_path(tmp_path):
    client, _ = make_client(tmp_path, Upstream())
    client.get(tile_url(*SAN_JUAN))
    report = client.get("/basemap/cache").json()
    assert report["entries"] == 1
    assert report["bytes"] == len(PNG)
    assert "directory" not in report
    assert report["region_bbox"] == list(bm.REGION_BBOX)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("", bm.DEFAULT_UPSTREAM),
        (
            "https://tiles.example.org/{z}/{x}/{y}.png",
            "https://tiles.example.org/{z}/{x}/{y}.png",
        ),
        ("http://tiles.example.org/{z}/{x}/{y}.png", bm.DEFAULT_UPSTREAM),  # not https
        ("https://tiles.example.org/{z}/{x}.png", bm.DEFAULT_UPSTREAM),  # no {y}
        ("file:///etc/{z}/{x}/{y}", bm.DEFAULT_UPSTREAM),
    ],
)
def test_upstream_template_falls_back_when_unusable(value, expected):
    assert bm.upstream_template({bm.UPSTREAM_ENV: value}) == expected


def test_cache_lives_in_the_desktop_workspace_when_one_is_set(tmp_path):
    assert bm.cache_root({}) == eri.ROOT / "cache" / "basemap"
    assert (
        bm.cache_root({eri.DATA_HOME_ENV: str(tmp_path)})
        == tmp_path / "cache" / "basemap"
    )


def test_budget_variable_is_the_base_maps_own():
    env = {bm.BUDGET_ENV: "1234", eri.TILE_CACHE_BUDGET_ENV: "9"}
    assert (
        eri.tile_cache_budget(env, name=bm.BUDGET_ENV, default=bm.DEFAULT_CACHE_BYTES)
        == 1234
    )
    assert (
        eri.tile_cache_budget({}, name=bm.BUDGET_ENV, default=bm.DEFAULT_CACHE_BYTES)
        == bm.DEFAULT_CACHE_BYTES
    )
    assert eri.tile_cache_budget(env) == 9


def test_route_is_mounted_on_the_main_app():
    from server.backend.main import app

    assert "/basemap/{z}/{x}/{y}.png" in app.openapi()["paths"]


def test_desktop_build_points_the_map_at_the_cache():
    from desktop import config

    assert config.EXTRA_BUILD_ENV["VITE_TILE_URL"] == "/basemap/{z}/{x}/{y}.png"
