"""
EarthGPT — Imagery provider bridge.

Routes tile fetches through Spiderweb's imagery provider layer (GIBS, Sentinel Hub)
when EARTHGPT_TILE_PROVIDER is set, with fallback to OSM tiles.py.

Provider selection (env var EARTHGPT_TILE_PROVIDER):
  "osm"          — Use legacy tiles.py (default, no auth required)
  "gibs"         — NASA GIBS WMS (no auth, global coverage). The layer is set by
                   the imagery package's IMAGERY_GIBS_LAYER env var.
  "sentinelhub"  — Sentinel Hub Process API (requires SENTINELHUB_CLIENT_ID/SECRET)

Usage inside EarthGPT:
    from earthgpt.tiles_provider import fetch_tile_for_analysis

    img = fetch_tile_for_analysis(lat=18.311, lon=-66.747, zoom=16)
    # Returns PIL RGB Image or None — same contract as tiles.fetch_tile_rgb_xy.

When the caller needs to know which provider actually served the tile (for
provenance), use fetch_tile_xy_with_provenance(), which returns
(image, provider_used). A failed GIBS / Sentinel Hub fetch falls back to OSM and
reports "osm".

The imagery package is imported lazily so this module stays iOS-safe even when
the full provider stack is unavailable.
"""

from __future__ import annotations

import io
from typing import Any, Optional

from . import config
from .log_utils import error, warn
from .tile_utils import lat_lon_to_tile, tile_bbox

try:
    from PIL import Image as _PilImage

    _PIL_AVAILABLE = True
except ImportError:
    _PIL_AVAILABLE = False


# ── Provider import (optional — degrades to OSM if unavailable) ───────────────


def _load_gibs_provider() -> Optional[type]:
    """Return imagery.providers.gibs.GibsProvider, or None if unavailable."""
    try:
        from imagery.providers.gibs import GibsProvider
    except ImportError as exc:
        warn(f"tiles_provider: imagery.providers.gibs unavailable: {exc}")
        return None
    return GibsProvider


def _load_sentinelhub_provider() -> Optional[type]:
    """Return imagery.providers.sentinelhub.SentinelHubProvider, or None."""
    try:
        from imagery.providers.sentinelhub import SentinelHubProvider
    except ImportError as exc:
        warn(f"tiles_provider: imagery.providers.sentinelhub unavailable: {exc}")
        return None
    return SentinelHubProvider


# ── Helpers ───────────────────────────────────────────────────────────────────


def _bytes_to_pil(data: bytes) -> Any:
    """Convert raw image bytes to a PIL RGB Image, or None."""
    if not _PIL_AVAILABLE or not data:
        return None
    try:
        return _PilImage.open(io.BytesIO(data)).convert("RGB")
    except Exception as exc:
        error(f"tiles_provider: failed to decode image bytes: {exc}")
        return None


_IMAGERY_LABELS = {"gibs": "GIBS", "sentinelhub": "Sentinel Hub"}


def _imagery_provider_class(prov: str) -> Optional[type]:
    """Return the imagery provider class for ``prov``, or None.

    The loaders are looked up when called, not stored in a table, so tests can
    monkeypatch ``_load_gibs_provider`` / ``_load_sentinelhub_provider``.
    """
    if prov == "gibs":
        return _load_gibs_provider()
    if prov == "sentinelhub":
        return _load_sentinelhub_provider()
    return None


def _fetch_via_imagery(
    prov: str,
    x: int,
    y: int,
    zoom: int,
    date_range: str,
) -> Any:
    """Fetch a tile through an imagery provider and return a PIL image."""
    label = _IMAGERY_LABELS[prov]
    provider_cls = _imagery_provider_class(prov)
    if provider_cls is None:
        return None
    try:
        result = provider_cls().fetch(tile_bbox(x, y, zoom), date_range)
    except Exception as exc:
        warn(f"tiles_provider: {label} fetch failed for {zoom}/{x}/{y}: {exc}")
        return None
    return _bytes_to_pil(result.image_bytes)


def _fetch_via_osm(x: int, y: int, zoom: int) -> Any:
    """Fetch tile via OSM (legacy tiles.py path)."""
    try:
        from .tiles import fetch_tile_rgb_xy

        return fetch_tile_rgb_xy(x, y, zoom)
    except Exception as exc:
        error(f"tiles_provider: OSM fetch failed for {zoom}/{x}/{y}: {exc}")
        return None


# ── Public API ────────────────────────────────────────────────────────────────


def resolve_provider(provider: Optional[str] = None) -> str:
    """Resolve the requested provider: explicit arg, then config, then "osm"."""
    return (provider or config.TILE_PROVIDER or "osm").lower().strip()


def fetch_tile_xy_with_provenance(
    x: int,
    y: int,
    zoom: int,
    *,
    provider: Optional[str] = None,
    date_range: Optional[str] = None,
) -> tuple[Any, str]:
    """
    Fetch a tile by XYZ coordinate and report which provider served it.

    Returns (image, provider_used). image is a PIL RGB Image or None.
    provider_used is "gibs", "sentinelhub" or "osm"; it is "osm" whenever the
    requested provider failed and the OSM fallback was used.
    """
    prov = resolve_provider(provider)
    dr = date_range or config.IMAGERY_DATE_RANGE

    if prov in _IMAGERY_LABELS:
        img = _fetch_via_imagery(prov, x, y, zoom, dr)
        if img is not None:
            return img, prov
        warn(
            f"tiles_provider: {_IMAGERY_LABELS[prov]} failed, "
            f"falling back to OSM for {zoom}/{x}/{y}"
        )
    elif prov != "osm":
        warn(f"tiles_provider: unknown provider {prov!r}; using OSM")

    return _fetch_via_osm(x, y, zoom), "osm"


def fetch_tile_xy_for_analysis(
    x: int,
    y: int,
    zoom: int,
    *,
    provider: Optional[str] = None,
    date_range: Optional[str] = None,
) -> Any:
    """Fetch a tile image by XYZ coordinate. Returns a PIL RGB Image or None."""
    img, _ = fetch_tile_xy_with_provenance(
        x, y, zoom, provider=provider, date_range=date_range
    )
    return img


def fetch_tile_for_analysis(
    lat: float,
    lon: float,
    zoom: int,
    *,
    provider: Optional[str] = None,
    date_range: Optional[str] = None,
) -> Any:
    """
    Fetch a tile image for anomaly analysis at a given lat/lon + zoom.

    Provider resolution order: ``provider`` argument, then
    ``config.TILE_PROVIDER`` (EARTHGPT_TILE_PROVIDER), then "osm". On any
    provider error, falls back to OSM automatically.

    Returns:
        PIL RGB Image or None if all fetch attempts fail.
    """
    x, y = lat_lon_to_tile(lat, lon, zoom)
    return fetch_tile_xy_for_analysis(
        x, y, zoom, provider=provider, date_range=date_range
    )


def provider_name() -> str:
    """Return the configured provider name (for logging/provenance)."""
    return resolve_provider()
