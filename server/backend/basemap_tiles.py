"""Base-map tiles through the backend, kept on disk for offline use.

``GET /basemap/{z}/{x}/{y}.png`` answers from a disk cache and, on a miss,
fetches the tile once from the configured upstream (OpenStreetMap by default)
and stores it. A desktop install that has viewed an area while online can show
that area's base map again with no network.

It is a cache, not a downloader: there is no bulk pre-fetch, because the
OpenStreetMap tile usage policy forbids it. Tiles arrive only as someone looks
at the map.

It is also not an open proxy. The upstream is a fixed template from the
environment, never from the request; the only request-derived values are three
integers, and they must name a tile that exists and, above a low zoom, one that
lies in the Puerto Rico / USVI region.

Configuration (environment):

- ``BASEMAP_TILE_UPSTREAM``: ``https://`` template with ``{z}``, ``{x}``,
  ``{y}``. Default: the public OpenStreetMap tiles.
- ``BASEMAP_TILE_CACHE_MAX_BYTES``: disk budget (bytes, ``0`` to disable,
  ``unlimited``). Default 300 MiB.
- ``BASEMAP_TILE_USER_AGENT``: the ``User-Agent`` sent upstream.
- ``SPIDERWEB_DATA_HOME``: where the cache lives (the desktop workspace).
"""

from __future__ import annotations

import hashlib
import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException, Response

from server.backend.eri_imagery import (
    DATA_HOME_ENV,
    PNG_SIGNATURE,
    ROOT,
    DiskTileCache,
    TileNamespace,
    tile_bounds_lonlat,
    tile_cache_budget,
)

log = logging.getLogger(__name__)

UPSTREAM_ENV = "BASEMAP_TILE_UPSTREAM"
BUDGET_ENV = "BASEMAP_TILE_CACHE_MAX_BYTES"
USER_AGENT_ENV = "BASEMAP_TILE_USER_AGENT"
DEFAULT_UPSTREAM = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
DEFAULT_CACHE_BYTES = 300 * 1024 * 1024
DEFAULT_USER_AGENT = "spiderweb-pr-basemap-cache/1.0"
MAX_ZOOM = 19
# Through this zoom the whole world is served (5,461 tiles in all), so the map
# has context when zoomed out. Above it, only tiles touching REGION_BBOX.
WORLD_MAX_ZOOM = 6
# Puerto Rico and the US Virgin Islands with a wide margin (west, south, east, north).
REGION_BBOX = (-70.0, 15.5, -62.0, 21.0)
MAX_TILE_BYTES = 1024 * 1024
FETCH_TIMEOUT_S = 10

Fetcher = Callable[[str], bytes]


class UpstreamUnavailable(RuntimeError):
    """The upstream did not return a usable tile."""


def cache_root(environ: dict[str, str] | None = None) -> Path:
    """Writable cache directory, beside the ERI imagery cache."""
    env = os.environ if environ is None else environ
    home = env.get(DATA_HOME_ENV, "").strip()
    base = Path(home) if home else ROOT
    return base / "cache" / "basemap"


def upstream_template(environ: dict[str, str] | None = None) -> str:
    """The configured upstream, or the default when it is not a usable template."""
    env = os.environ if environ is None else environ
    raw = env.get(UPSTREAM_ENV, "").strip()
    if not raw:
        return DEFAULT_UPSTREAM
    parts = urlsplit(raw)
    usable = (
        parts.scheme == "https"
        and bool(parts.netloc)
        and all(token in raw for token in ("{z}", "{x}", "{y}"))
    )
    if not usable:
        log.warning(
            "%s must be an https URL with {z}, {x} and {y}; using the default",
            UPSTREAM_ENV,
        )
        return DEFAULT_UPSTREAM
    return raw


def tile_allowed(z: int, x: int, y: int) -> bool:
    """True for a real tile that this route serves (see the module docstring)."""
    if not 0 <= z <= MAX_ZOOM:
        return False
    if not (0 <= x < 2**z and 0 <= y < 2**z):
        return False
    if z <= WORLD_MAX_ZOOM:
        return True
    west, south, east, north = tile_bounds_lonlat(z, x, y)
    r_west, r_south, r_east, r_north = REGION_BBOX
    return west < r_east and east > r_west and south < r_north and north > r_south


def upstream_url(template: str, z: int, x: int, y: int) -> str:
    """The upstream URL of one tile, from the fixed template and three numbers.

    Checked here as well as in the route, so no caller can build a request for
    a tile this module does not serve. The numbers are written as plain decimal
    digits: nothing from a request can reach the host or add a path segment.
    """
    if not tile_allowed(z, x, y):
        raise ValueError("tile outside the served zoom range or region")
    digits = [str(int(value)) for value in (z, x, y)]
    if not all(part.isdecimal() for part in digits):
        raise ValueError("tile coordinates must be non-negative integers")
    return template.format(z=digits[0], x=digits[1], y=digits[2])


def fetch_upstream(url: str, user_agent: str = DEFAULT_USER_AGENT) -> bytes:
    """One tile from the upstream. Raises on anything but a PNG of sane size."""
    request = Request(
        url, headers={"User-Agent": user_agent}
    )  # noqa: S310 - https template
    with urlopen(request, timeout=FETCH_TIMEOUT_S) as response:  # noqa: S310
        data = response.read(MAX_TILE_BYTES + 1)
    if len(data) > MAX_TILE_BYTES:
        raise ValueError("upstream tile is larger than a tile should be")
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("upstream did not return a PNG")
    return data


class BasemapTileService:
    """Disk first, then one upstream fetch per tile, stored on success only."""

    def __init__(
        self,
        disk: DiskTileCache,
        template: str = DEFAULT_UPSTREAM,
        fetch: Fetcher | None = None,
    ) -> None:
        self.disk = disk
        self.template = template
        # A different upstream is a different set of tiles: its own folder.
        self.namespace = TileNamespace(
            "basemap", hashlib.sha256(template.encode("utf-8")).hexdigest()[:8]
        )
        self._fetch = fetch or fetch_upstream
        self._guard = threading.Lock()
        self._inflight: dict[tuple[int, int, int], list] = {}

    def tile(self, z: int, x: int, y: int) -> tuple[bytes, bool]:
        """The tile and whether it came from the cache."""
        cached = self.disk.get(self.namespace, z, x, y)
        if cached is not None:
            return cached, True
        key = (z, x, y)
        # Concurrent requests for one tile share a single upstream fetch.
        with self._guard:
            slot = self._inflight.setdefault(key, [threading.Lock(), 0])
            slot[1] += 1
        try:
            with slot[0]:
                cached = self.disk.get(self.namespace, z, x, y)
                if cached is not None:
                    return cached, True
                try:
                    data = self._fetch(upstream_url(self.template, z, x, y))
                except Exception as exc:  # noqa: BLE001 - offline, refused, not a tile
                    # Coordinates are not logged: they come from the request.
                    log.info("base-map upstream unavailable (%s)", type(exc).__name__)
                    raise UpstreamUnavailable(type(exc).__name__) from exc
                if not data.startswith(PNG_SIGNATURE) or len(data) > MAX_TILE_BYTES:
                    raise UpstreamUnavailable("not a tile")
                self.disk.put(self.namespace, z, x, y, data)
                return data, False
        finally:
            with self._guard:
                slot[1] -= 1
                if slot[1] == 0:
                    self._inflight.pop(key, None)


def create_router(service: BasemapTileService | None = None) -> APIRouter:
    if service is None:
        user_agent = os.environ.get(USER_AGENT_ENV, "").strip() or DEFAULT_USER_AGENT
        service = BasemapTileService(
            DiskTileCache(
                cache_root(),
                tile_cache_budget(name=BUDGET_ENV, default=DEFAULT_CACHE_BYTES),
                label="base-map",
            ),
            template=upstream_template(),
            fetch=lambda url: fetch_upstream(url, user_agent),
        )
    tiles = service
    router = APIRouter(prefix="/basemap", tags=["basemap"])

    @router.get("/{z}/{x}/{y}.png")
    def basemap_tile(z: int, x: int, y: int):
        """A base-map tile from the disk cache, fetched upstream once on a miss."""
        if not tile_allowed(z, x, y):
            raise HTTPException(404, "tile outside the served zoom range or region")
        try:
            data, from_cache = tiles.tile(z, x, y)
        except UpstreamUnavailable as exc:
            raise HTTPException(
                502, "base-map tile is not cached and the upstream is unavailable"
            ) from exc
        return Response(
            content=data,
            media_type="image/png",
            headers={
                "Cache-Control": "public, max-age=604800",
                "X-Basemap-Cache": "hit" if from_cache else "miss",
            },
        )

    @router.get("/cache")
    def basemap_cache():
        """Size of the base-map cache and what it is configured to hold."""
        stats = tiles.disk.stats()
        stats.pop("directory", None)  # a local path is not for API responses
        return {
            **stats,
            "max_zoom": MAX_ZOOM,
            "world_max_zoom": WORLD_MAX_ZOOM,
            "region_bbox": list(REGION_BBOX),
        }

    return router


router = create_router()
