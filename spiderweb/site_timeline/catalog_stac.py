"""Anonymous, metadata-only STAC search of the Microsoft Planetary Computer catalog.

This is the only module in the package that can reach a network, and only through
:func:`urllib_transport`, which imports the standard library's HTTP client when it is
called and not before. No other module imports this one.

What it does: POST one search per site and collection, follow the catalog's own
``next`` links, and turn each returned item into a :class:`CatalogScene`.

What it never does: read a credential, request or sign an asset link, download a
pixel, or write a file, and its own code reads no environment variable. (The standard
library's opener honours the proxy and CA settings of the environment it runs in, which
a sandboxed network needs; this module does not set or read them.) Every URL it would
contact is checked first (https, the catalog's own host, the search path only, no
embedded credentials, no redirect), and any failure raises
:class:`AcquisitionUnavailable`. A partial result is never returned: a search that
cannot finish is an error.

Interim: hub ADR 0006 moves satellite-provider access into the hub. This reader is a
catalog listing, not provider acquisition, and is replaced or retired with the seam in
``adapters.py`` when the hub runtime ships.
"""

from __future__ import annotations

import copy
import json
import math
import time
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import quote, urlsplit

from .adapters import AcquisitionUnavailable
from .inventory import CatalogScene, parse_stamp
from .models import PROVIDER_SCENE, Site

CATALOG_NAME = "microsoft-planetary-computer-stac"
CATALOG_HOST = "planetarycomputer.microsoft.com"
STAC_BASE = f"https://{CATALOG_HOST}/api/stac/v1"
SEARCH_PATH = "/api/stac/v1/search"
SEARCH_URL = f"https://{CATALOG_HOST}{SEARCH_PATH}"
# The catalog that served an item, not the body that produced the imagery.
PROVIDER = "microsoft-planetary-computer"

COLLECTIONS = ("sentinel-2-l2a", "landsat-c2-l2", "naip")
PAGE_LIMIT = 200
MAX_PAGES = 100
MAX_ITEMS = 50_000
TIMEOUT_S = 30  # per socket operation, not for a whole response
MAX_SEARCH_S = 900  # wall clock for one site and collection, checked between pages
MAX_RESPONSE_BYTES = 8_000_000
PAUSE_S = 0.2

RECORDING_SCHEMA = "spiderweb.catalog_exchange_recording.v1"

# ``(url, body)`` -> the parsed JSON response. ``body`` is ``None`` for a GET.
Transport = Callable[[str, "Mapping[str, Any] | None"], dict[str, Any]]


def _check_url(url: Any) -> None:
    """Refuse anything but an https URL to the catalog's search path on its own host.

    The path is pinned so a ``next`` link cannot lead to another endpoint of the same
    host, such as one that signs asset links.
    """
    if not isinstance(url, str) or any(ord(c) <= 0x20 or ord(c) == 0x7F for c in url):
        raise AcquisitionUnavailable("refusing a malformed catalog URL")
    try:
        parts = urlsplit(url)
        host, port = parts.hostname, parts.port
    except (AttributeError, TypeError, ValueError) as exc:
        raise AcquisitionUnavailable("refusing a malformed catalog URL") from exc
    if (
        parts.scheme != "https"
        or host != CATALOG_HOST
        or port not in (None, 443)
        or parts.username is not None
        or parts.password is not None
        or parts.path != SEARCH_PATH
        or parts.fragment
    ):
        raise AcquisitionUnavailable(
            f"refusing to contact {host or 'an unnamed host'}: only https to the "
            f"search path on {CATALOG_HOST} is allowed"
        )


def urllib_transport(url: str, body: Mapping[str, Any] | None) -> dict[str, Any]:
    """The default transport. Imports the HTTP client here, not at module load."""
    import http.client
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: Any, **kwargs: Any) -> None:
            return None  # a redirect becomes an HTTPError: it may leave the host

    _check_url(url)
    data = None if body is None else json.dumps(body, sort_keys=True).encode("utf-8")
    request = urllib.request.Request(  # https and host checked above
        url,
        data=data,
        method="GET" if body is None else "POST",
        headers={
            "Accept": "application/geo+json, application/json",
            "Content-Type": "application/json",
            "User-Agent": "site-scene-inventory/1 (metadata only)",
        },
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=TIMEOUT_S) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except (
        urllib.error.URLError,
        http.client.HTTPException,  # not an OSError: IncompleteRead, BadStatusLine
        OSError,
        TimeoutError,
        ValueError,
    ) as exc:
        raise AcquisitionUnavailable(
            f"catalog request failed: {type(exc).__name__}"
        ) from exc
    time.sleep(PAUSE_S)
    if len(raw) > MAX_RESPONSE_BYTES:
        raise AcquisitionUnavailable("catalog response is larger than the limit")
    try:
        parsed = json.loads(raw)
    except (
        ValueError,
        RecursionError,
    ) as exc:  # deeply nested input is not JSON we read
        raise AcquisitionUnavailable("catalog response is not JSON") from exc
    if not isinstance(parsed, dict):
        raise AcquisitionUnavailable("catalog response is not an object")
    return parsed


def _canonical(body: Mapping[str, Any] | None) -> str:
    return "null" if body is None else json.dumps(body, sort_keys=True)


class RecordedTransport:
    """Replay of a recorded set of exchanges. Offline, deterministic, no network.

    An exchange that was not recorded is an error, never an empty answer.
    """

    def __init__(self, exchanges: list[dict[str, Any]]):
        self._responses: dict[tuple[str, str], dict[str, Any]] = {}
        self.used: set[tuple[str, str]] = set()
        for exchange in exchanges:
            if not isinstance(exchange, dict) or not {"url", "response"} <= set(
                exchange
            ):
                raise AcquisitionUnavailable("a recorded exchange needs url, response")
            if not isinstance(exchange["response"], dict):
                raise AcquisitionUnavailable("a recorded response is not an object")
            key = (str(exchange["url"]), _canonical(exchange.get("body")))
            if key in self._responses:
                raise AcquisitionUnavailable("an exchange is recorded twice")
            self._responses[key] = exchange["response"]

    @classmethod
    def from_document(cls, doc: Any) -> RecordedTransport:
        if not isinstance(doc, dict) or doc.get("schema_version") != RECORDING_SCHEMA:
            raise AcquisitionUnavailable(f"recording schema must be {RECORDING_SCHEMA}")
        if doc.get("catalog") != CATALOG_NAME:
            raise AcquisitionUnavailable("recording is for a different catalog")
        exchanges = doc.get("exchanges")
        if not isinstance(exchanges, list) or not exchanges:
            raise AcquisitionUnavailable("recording holds no exchanges")
        return cls(exchanges)

    def __call__(self, url: str, body: Mapping[str, Any] | None) -> dict[str, Any]:
        key = (url, _canonical(body))
        if key not in self._responses:
            raise AcquisitionUnavailable("no recorded exchange for this request")
        self.used.add(key)
        return copy.deepcopy(self._responses[key])

    def unused(self) -> int:
        return len(self._responses) - len(self.used)


def _number(value: Any) -> float | None:
    """A finite number, else ``None``. JSON ``NaN`` and ``Infinity`` are not numbers."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:  # an integer too large for a float is not a usable number
        return None
    return number if math.isfinite(number) else None


def _cloud(value: Any) -> float | None:
    """A cloud-cover percentage from 0 to 100, else unknown. Never read as clear sky."""
    number = _number(value)
    return number if number is not None and 0 <= number <= 100 else None


def _scene_from_item(item: Any, collection: str) -> CatalogScene:
    """One item to one scene. A malformed item fails the search; it is not dropped."""
    if not isinstance(item, dict):
        raise AcquisitionUnavailable("a catalog item is not an object")
    scene_id = item.get("id")
    if not isinstance(scene_id, str) or not scene_id.strip():
        raise AcquisitionUnavailable("a catalog item has no id")
    if item.get("collection") != collection:
        raise AcquisitionUnavailable(
            f"item {scene_id} is not in the {collection} collection"
        )
    raw_box = item.get("bbox")
    box = (
        [_number(v) for v in raw_box]
        if isinstance(raw_box, list) and len(raw_box) == 4
        else None
    )
    if box is None or any(v is None for v in box):
        raise AcquisitionUnavailable(f"item {scene_id} has no usable bbox")
    west, south, east, north = (float(v) for v in box if v is not None)
    if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
        raise AcquisitionUnavailable(f"item {scene_id} has an out-of-range bbox")
    props = item.get("properties")
    if not isinstance(props, dict):
        raise AcquisitionUnavailable(f"item {scene_id} has no properties")

    stamp = props.get("datetime") or props.get("start_datetime")
    acquired_at = stamp if isinstance(stamp, str) and stamp.strip() else None
    if acquired_at is not None and parse_stamp(acquired_at) is None:
        acquired_at = None  # unparseable is undated, and is excluded as such
    platform = props.get("platform")
    instruments = props.get("instruments")
    return CatalogScene(
        scene_id=scene_id,
        collection=collection,
        provider=PROVIDER,
        acquired_at=acquired_at,
        # Absent, not finite or outside 0..100 stays unknown, never clear sky.
        cloud_cover_pct=_cloud(props.get("eo:cloud_cover")),
        bbox=(west, south, east, north),
        platform=platform if isinstance(platform, str) and platform else "unknown",
        instrument=(
            ",".join(sorted(str(i) for i in instruments))
            if isinstance(instruments, list) and instruments
            else "unknown"
        ),
        resolution_m=_number(props.get("gsd")),
        source_uri=f"{STAC_BASE}/collections/{collection}/items/"
        f"{quote(scene_id, safe='')}",
        capture_kind=PROVIDER_SCENE,
    )


def search_body(
    site: Site, collection: str, start: str, end: str, page_limit: int
) -> dict[str, Any]:
    """The first-page request. Dates are whole UTC days, both ends inclusive."""
    low, high = parse_stamp(start), parse_stamp(end)
    if low is None or high is None or low > high:
        raise ValueError("start and end must be ISO dates, start not after end")
    if collection not in COLLECTIONS:
        raise ValueError(f"unknown collection {collection!r}")
    if not 1 <= page_limit <= 1000:
        raise ValueError("page_limit must be from 1 to 1000")
    return {
        "collections": [collection],
        "bbox": [round(v, 6) for v in site.chip_bbox()],
        "datetime": f"{low.date().isoformat()}T00:00:00Z/"
        f"{high.date().isoformat()}T23:59:59Z",
        "limit": page_limit,
    }


def _next_request(
    response: dict[str, Any], current: Mapping[str, Any] | None
) -> tuple[str, dict[str, Any] | None] | None:
    links = response.get("links", [])
    if not isinstance(links, list):
        raise AcquisitionUnavailable("catalog links are not a list")
    found = [
        link for link in links if isinstance(link, dict) and link.get("rel") == "next"
    ]
    if not found:
        return None
    link = found[0]
    href = link.get("href")
    if not isinstance(href, str):
        raise AcquisitionUnavailable("a next link has no href")
    method = str(link.get("method", "GET")).upper()
    if method == "GET":
        return href, None
    if method != "POST" or not isinstance(link.get("body"), dict):
        raise AcquisitionUnavailable("a next link is neither a GET nor a POST body")
    body: dict[str, Any] = dict(link["body"])
    if link.get("merge") is True and current is not None:
        body = {**current, **body}
    return href, body


def search_site(
    site: Site,
    collection: str,
    start: str,
    end: str,
    *,
    transport: Transport | None = None,
    page_limit: int = PAGE_LIMIT,
    max_pages: int = MAX_PAGES,
    max_items: int = MAX_ITEMS,
) -> list[CatalogScene]:
    """Every catalog item for the site's chip in the window, or an error."""
    fetch: Transport = transport or urllib_transport
    url: str = SEARCH_URL
    body: dict[str, Any] | None = search_body(site, collection, start, end, page_limit)
    scenes: list[CatalogScene] = []
    visited: set[tuple[str, str]] = set()
    deadline = time.monotonic() + MAX_SEARCH_S
    for _ in range(max_pages):
        if time.monotonic() > deadline:
            raise AcquisitionUnavailable(
                f"the search took longer than {MAX_SEARCH_S} s: a partial result is "
                "not reported"
            )
        _check_url(url)
        step = (url, _canonical(body))
        if step in visited:
            raise AcquisitionUnavailable("the catalog repeated a page")
        visited.add(step)
        response = fetch(url, body)
        features = response.get("features")
        if not isinstance(features, list):
            raise AcquisitionUnavailable("catalog response has no feature list")
        scenes.extend(_scene_from_item(item, collection) for item in features)
        if len(scenes) > max_items:
            raise AcquisitionUnavailable("more items than the limit: not partial")
        following = _next_request(response, body)
        if following is None:
            return scenes
        url, body = following
    raise AcquisitionUnavailable(
        f"more than {max_pages} pages: a partial result is not reported"
    )


__all__ = [
    "CATALOG_HOST",
    "CATALOG_NAME",
    "COLLECTIONS",
    "PROVIDER",
    "RECORDING_SCHEMA",
    "SEARCH_PATH",
    "SEARCH_URL",
    "STAC_BASE",
    "RecordedTransport",
    "search_body",
    "search_site",
    "urllib_transport",
]
