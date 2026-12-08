"""Tests for earthgpt.tiles_provider (imagery provider bridge). No network."""

import io
from types import SimpleNamespace

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from earthgpt import tiles_provider  # noqa: E402
from earthgpt.tile_utils import (  # noqa: E402
    lat_lon_to_tile,
    tile_bbox,
    tile_to_lat_lon,
)


def _png_bytes(color=(10, 200, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


class _FakeProvider:
    calls: list = []

    def fetch(self, bbox, date_range):
        _FakeProvider.calls.append((list(bbox), date_range))
        return SimpleNamespace(image_bytes=_png_bytes())


class _BrokenProvider:
    def fetch(self, bbox, date_range):
        raise RuntimeError("provider down")


@pytest.fixture
def osm_stub(monkeypatch):
    """Replace the OSM path with a stub that records calls."""
    calls = []

    def _osm(x, y, zoom):
        calls.append((x, y, zoom))
        return Image.new("RGB", (8, 8), (1, 2, 3))

    monkeypatch.setattr(tiles_provider, "_fetch_via_osm", _osm)
    return calls


def test_tile_bbox_is_west_south_east_north():
    x, y = lat_lon_to_tile(18.311, -66.747, 16)
    west, south, east, north = tile_bbox(x, y, 16)
    lat_nw, lon_nw = tile_to_lat_lon(x, y, 16)
    assert west == pytest.approx(lon_nw)
    assert north == pytest.approx(lat_nw)
    assert west < -66.747 < east
    assert south < 18.311 < north


def test_real_loaders_resolve_provider_classes():
    # Regression: the GIBS loader used to import a non-existent GIBSProvider
    # and silently fell back to OSM.
    from imagery.providers.gibs import GibsProvider
    from imagery.providers.sentinelhub import SentinelHubProvider

    assert tiles_provider._load_gibs_provider() is GibsProvider
    assert tiles_provider._load_sentinelhub_provider() is SentinelHubProvider


def test_gibs_route_reports_gibs(monkeypatch, osm_stub):
    _FakeProvider.calls = []
    monkeypatch.setattr(tiles_provider, "_load_gibs_provider", lambda: _FakeProvider)
    img, used = tiles_provider.fetch_tile_xy_with_provenance(
        100, 200, 10, provider="gibs", date_range="2024-01-01/2024-01-31"
    )
    assert used == "gibs"
    assert img is not None and img.mode == "RGB"
    assert osm_stub == []
    bbox, date_range = _FakeProvider.calls[0]
    assert bbox == tile_bbox(100, 200, 10)
    assert date_range == "2024-01-01/2024-01-31"


def test_sentinelhub_route_reports_sentinelhub(monkeypatch, osm_stub):
    monkeypatch.setattr(
        tiles_provider, "_load_sentinelhub_provider", lambda: _FakeProvider
    )
    _, used = tiles_provider.fetch_tile_xy_with_provenance(
        1, 2, 3, provider="SentinelHub "
    )
    assert used == "sentinelhub"
    assert osm_stub == []


@pytest.mark.parametrize("loader_result", [None, _BrokenProvider])
def test_failed_provider_falls_back_to_osm(monkeypatch, osm_stub, loader_result):
    monkeypatch.setattr(tiles_provider, "_load_gibs_provider", lambda: loader_result)
    img, used = tiles_provider.fetch_tile_xy_with_provenance(5, 6, 7, provider="gibs")
    assert used == "osm"
    assert img is not None
    assert osm_stub == [(5, 6, 7)]


def test_undecodable_bytes_fall_back_to_osm(monkeypatch, osm_stub):
    class _GarbageProvider:
        def fetch(self, bbox, date_range):
            return SimpleNamespace(image_bytes=b"not an image")

    monkeypatch.setattr(tiles_provider, "_load_gibs_provider", lambda: _GarbageProvider)
    _, used = tiles_provider.fetch_tile_xy_with_provenance(5, 6, 7, provider="gibs")
    assert used == "osm"


def test_unknown_provider_uses_osm(osm_stub):
    _, used = tiles_provider.fetch_tile_xy_with_provenance(1, 1, 1, provider="landsat")
    assert used == "osm"
    assert osm_stub == [(1, 1, 1)]


def test_config_default_and_provider_name(monkeypatch, osm_stub):
    monkeypatch.setattr(tiles_provider.config, "TILE_PROVIDER", "gibs")
    monkeypatch.setattr(tiles_provider, "_load_gibs_provider", lambda: _FakeProvider)
    assert tiles_provider.provider_name() == "gibs"
    assert tiles_provider.fetch_tile_xy_for_analysis(1, 1, 1) is not None
    assert osm_stub == []

    monkeypatch.setattr(tiles_provider.config, "TILE_PROVIDER", "")
    assert tiles_provider.provider_name() == "osm"


def test_fetch_tile_for_analysis_converts_lat_lon(monkeypatch):
    seen = []

    def _osm(x, y, zoom):
        seen.append((x, y, zoom))
        return Image.new("RGB", (8, 8))

    monkeypatch.setattr(tiles_provider, "_fetch_via_osm", _osm)
    tiles_provider.fetch_tile_for_analysis(18.311, -66.747, 16, provider="osm")
    assert seen == [(*lat_lon_to_tile(18.311, -66.747, 16), 16)]
