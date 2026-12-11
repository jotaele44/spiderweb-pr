"""Scene inventory: which dated scenes a catalog lists for a site. Metadata only.

The site timeline (``timeline.py``) needs pixels: every admitted scene is fetched and
checked against a pixel hash before a change is scored. Live pixel acquisition is a
fail-closed stub (hub ADR 0006 moves provider access into the hub), so a catalog
search cannot feed it honestly. This module records the part that is verifiable
without pixels: **which scenes exist, per site, collection and year**, under the same
admission rule the timeline uses, with a ledger that closes.

Nothing here reads a network, a clock, an environment variable or an image, and
nothing is written. The catalog reader is ``catalog_stac.py``; this module only
turns the scenes it returns into a document and validates that document.

A scene listed in a catalog is **not** evidence of waste receipt, operation or closure
at a site, and nothing in the document says what a site is or was used for.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, TypeGuard

from .epoch import parse_acquired_at
from .models import GUARDRAILS, PROHIBITED_OUTPUTS, PROVIDER_SCENE, Site
from .series import DEFAULT_CLOUD_CUTOFF_PCT, exclusion_reason
from .timeline import site_summary, to_json

INVENTORY_SCHEMA = "spiderweb.site_scene_inventory.v1"

# Said in every document, and checked by ``validate_inventory`` so none can be dropped.
INVENTORY_LIMITS = (
    "A scene listed in a catalog is not evidence of waste receipt, operation, "
    "expansion or closure at a site. This document records which scenes exist.",
    "Metadata only: no pixel was fetched or hashed, no asset link was read or signed, "
    "and no scene was compared with another. A pixel hash needs the live acquisition "
    "path, which is a fail-closed stub and interim under hub ADR 0006.",
    "admitted_items counts catalog items, not acquisition dates: overlapping tiles "
    "and repeated tiles of one date are separate items. admitted_dates counts "
    "distinct UTC acquisition dates.",
    "Cloud cover is the catalog's figure for the whole scene, not for the area "
    "around the site. A scene admitted here may still be cloudy over the site.",
    "A catalog item without a cloud-cover figure (the NAIP aerial collection has "
    "none) is excluded as CLOUD_COVER_UNKNOWN, as the timeline's admission rule "
    "requires. The catalog reader reports a figure that is not a finite number from "
    "0 to 100 as unknown, so it is excluded the same way. No special case is made; "
    "whether such imagery should count needs an explicit decision.",
    "A scene's absence from a catalog is not evidence that nothing was imaged: the "
    "catalog holds only what it has ingested. The cloud cutoff is an uncalibrated "
    "heuristic.",
    "A site is a point registered by another producer, with its own stated "
    "precision. A scene covering the point is not shown to cover the whole site.",
    "Coverage is tested against each item's bounding box, which is larger than the "
    "footprint of a tilted scene: a scene admitted here may not cover the point.",
)

# What would carry pixels, asset links or credentials. A document holding a key from
# the first set, or a string value that looks like a URL or a signed query, at any
# depth, is rejected. The one URL a document may hold is ``catalog.endpoint``, which is
# checked on its own. These are names and shapes, not a proof that no secret is
# present: the reader never asks for an asset link or a credential in the first place.
_FORBIDDEN_KEYS = frozenset(
    {
        "assets",
        "asset",
        "href",
        "hrefs",
        "url",
        "signed_url",
        "content_sha256",
        "signed_href",
        "signature",
        "sig",
        "sas",
        "sas_url",
        "token",
        "sas_token",
        "access_token",
        "api_key",
        "authorization",
        "secret",
        "password",
        "credential",
        "credentials",
    }
)
_URLISH = re.compile(
    r"://|[?&;](sig|sv|se|sp|sr|st|sas|token|access_token|key|api_key)=", re.I
)

# The note every inventory document carries. It names both modules that move or retire
# when the hub acquisition runtime ships (the timeline's own note names only one).
INVENTORY_INTERIM_NOTE = (
    "Acquisition by spiderweb-pr is an interim path pending the hub acquisition "
    "runtime (hub ADR 0006). adapters.py is the seam for pixels; catalog_stac.py, "
    "which only lists scenes, is replaced or retired with it. Every statement here "
    "is provisional and is not evidence of record."
)

_ENTITY_ID = re.compile(r"^ent_[a-f0-9]{32}$")
# https, a plain host (no user, no query, no fragment, no space), an optional :443
# and an optional path. Written as a pattern so this module imports no URL library.
_PLAIN_HTTPS = re.compile(
    r"^https://[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:443)?(/[^?#@\s]*)?$"
)
_SHA256 = re.compile(r"^[a-f0-9]{64}$")


def parse_stamp(value: Any) -> datetime | None:
    """``parse_acquired_at``, but a value ``datetime`` cannot hold is unparseable.

    An offset can push a valid-looking year out of range
    (``0001-01-01T00:00:00+05:00``), which the timeline's own parser reports as
    an ``OverflowError``.
    """
    try:
        return parse_acquired_at(value)
    except OverflowError:
        return None


@dataclass(frozen=True)
class CatalogScene:
    """One catalog item's metadata. Never pixels, never an asset link.

    The fields the admission rule reads (``scene_id``, ``provider``, ``acquired_at``,
    ``cloud_cover_pct``, ``bbox``, ``capture_kind``) are those of
    :class:`spiderweb.site_timeline.series.Admissible`.
    """

    scene_id: str
    collection: str
    provider: str
    acquired_at: str | None
    cloud_cover_pct: float | None
    bbox: tuple[float, float, float, float]
    platform: str = "unknown"
    instrument: str = "unknown"
    resolution_m: float | None = None
    source_uri: str | None = None
    capture_kind: str = PROVIDER_SCENE

    def __post_init__(self) -> None:
        cloud = self.cloud_cover_pct
        if cloud is not None and not (
            _is_number(cloud) and math.isfinite(cloud) and 0 <= cloud <= 100
        ):
            raise ValueError(
                f"scene {self.scene_id}: cloud_cover_pct must be None or from 0 to 100"
            )

    @property
    def record_sha256(self) -> str:
        """Digest of the fields below, so a later run can tell whether they changed.

        It covers the scene's id, collection, provider, time, cloud cover, bbox,
        platform, instrument and resolution. A row carries only some of those, so
        ``validate_inventory`` checks that the digest is well formed and cannot
        recompute it. It is not a pixel hash and not a fingerprint of the catalog item
        as served.
        """
        canonical = json.dumps(
            {
                "scene_id": self.scene_id,
                "collection": self.collection,
                "provider": self.provider,
                "acquired_at": self.acquired_at,
                "cloud_cover_pct": self.cloud_cover_pct,
                "bbox": list(self.bbox),
                "platform": self.platform,
                "instrument": self.instrument,
                "resolution_m": self.resolution_m,
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _row(scene: CatalogScene) -> dict[str, Any]:
    return {
        "scene_id": scene.scene_id,
        "acquired_at": scene.acquired_at,
        "cloud_cover_pct": scene.cloud_cover_pct,
        "platform": scene.platform,
        "instrument": scene.instrument,
        "resolution_m": scene.resolution_m,
        "record_sha256": scene.record_sha256,
    }


def _acquired(scene: CatalogScene) -> Any:
    when = parse_stamp(scene.acquired_at)
    if when is None:  # admitted scenes are dated by construction
        raise ValueError(f"admitted scene {scene.scene_id} has no acquisition time")
    return when


def build_collection_inventory(
    site: Site,
    collection: str,
    scenes: Iterable[CatalogScene],
    cloud_cutoff_pct: float = DEFAULT_CLOUD_CUTOFF_PCT,
) -> dict[str, Any]:
    """Admit or exclude every scene, under the timeline's own rule, and count them."""
    admitted: list[CatalogScene] = []
    excluded: list[dict[str, str]] = []
    seen: set[str] = set()
    considered = 0
    # The catalog's page order is its own. Duplicate ids are settled on a fixed
    # order, so the same scenes give the same document in whatever order they arrive.
    ordered = sorted(
        scenes, key=lambda s: (s.scene_id, s.acquired_at or "", s.record_sha256)
    )
    for scene in ordered:
        if scene.collection != collection:
            raise ValueError(
                f"scene {scene.scene_id} is from {scene.collection}, not {collection}"
            )
        considered += 1
        reason = exclusion_reason(scene, site, seen, cloud_cutoff_pct)
        if reason:
            excluded.append({"scene_id": scene.scene_id, "reason": reason})
            continue
        seen.add(scene.scene_id)
        admitted.append(scene)

    admitted.sort(key=lambda s: (_acquired(s), s.scene_id))
    excluded.sort(key=lambda e: (e["reason"], e["scene_id"]))

    items: Counter[str] = Counter()
    dates: defaultdict[str, set[str]] = defaultdict(set)
    best: dict[str, CatalogScene] = {}
    for scene in admitted:
        when = _acquired(scene)
        year = str(when.year)
        items[year] += 1
        dates[year].add(when.date().isoformat())
        held = best.get(year)
        # Clearest scene of the year; ties go to the earlier, then the lower id.
        key = (scene.cloud_cover_pct, _acquired(scene), scene.scene_id)
        if held is None or key < (held.cloud_cover_pct, _acquired(held), held.scene_id):
            best[year] = scene

    return {
        "ledger": {
            "considered": considered,
            "admitted": len(admitted),
            "excluded": len(excluded),
            "by_reason": dict(sorted(Counter(e["reason"] for e in excluded).items())),
        },
        "per_year": {
            year: {"admitted_items": items[year], "admitted_dates": len(dates[year])}
            for year in sorted(items)
        },
        "best_clear_per_year": {year: _row(best[year]) for year in sorted(best)},
        "admitted_scenes": [_row(s) for s in admitted],
        "excluded_scenes": excluded,
    }


def build_site_inventory(
    site: Site,
    scenes_by_collection: Mapping[str, Sequence[CatalogScene]],
    cloud_cutoff_pct: float = DEFAULT_CLOUD_CUTOFF_PCT,
) -> dict[str, Any]:
    if not scenes_by_collection:
        raise ValueError("a site inventory needs at least one collection")
    return {
        "site": site_summary(site),
        "collections": {
            collection: build_collection_inventory(
                site, collection, scenes_by_collection[collection], cloud_cutoff_pct
            )
            for collection in sorted(scenes_by_collection)
        },
    }


def build_inventory(
    site_inventories: list[dict[str, Any]],
    *,
    now: str,
    adapter_name: str,
    catalog_name: str,
    catalog_endpoint: str,
    start: str,
    end: str,
    cloud_cutoff_pct: float = DEFAULT_CLOUD_CUTOFF_PCT,
) -> dict[str, Any]:
    """The inventory document. ``now`` is supplied by the caller: no clock is read."""
    return {
        "schema_version": INVENTORY_SCHEMA,
        "generated_at": now,
        "adapter": adapter_name,
        "catalog": {
            "name": catalog_name,
            "endpoint": catalog_endpoint,
            "access": "anonymous",
        },
        "window": {"start": start, "end": end},
        "cloud_cutoff_pct": cloud_cutoff_pct,
        "provisional": True,
        "metadata_only": True,
        "pixels_fetched": False,
        "assets_requested": False,
        "guardrails": list(GUARDRAILS),
        "prohibited_outputs": list(PROHIBITED_OUTPUTS),
        "interim_acquisition_note": INVENTORY_INTERIM_NOTE,
        "limits": list(INVENTORY_LIMITS),
        "sites": site_inventories,
    }


# --- validation -----------------------------------------------------------------


def _forbidden_keys(value: Any, path: str = "$") -> list[str]:
    found: list[str] = []
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str) and key.lower() in _FORBIDDEN_KEYS:
                found.append(f"{path}.{key}")
            found.extend(_forbidden_keys(child, f"{path}.{key}"))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_forbidden_keys(child, f"{path}[{index}]"))
    return found


def _forbidden_strings(value: Any, path: str = "$") -> list[str]:
    """String values that look like a URL or a signed query, wherever they sit."""
    found: list[str] = []
    if isinstance(value, str):
        if _URLISH.search(value):
            found.append(path)
    elif isinstance(value, dict):
        for key, child in value.items():
            if path == "$.catalog" and key == "endpoint":
                continue  # the one URL a document holds; checked on its own
            found.extend(_forbidden_strings(child, f"{path}.{key}"))
            if isinstance(key, str) and _URLISH.search(key):
                found.append(f"{path}.{key} (key)")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            found.extend(_forbidden_strings(child, f"{path}[{index}]"))
    return found


def _is_number(value: Any) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same(value: Any, expected: Any) -> bool:
    """Equal as JSON: ``True`` and ``1.0`` are not the integer ``1``."""
    try:
        return json.dumps(value, sort_keys=True, allow_nan=False) == json.dumps(
            expected, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError):
        return False


def _plain_https_endpoint(value: Any) -> bool:
    """An https URL with a host, no user, password, query or fragment."""
    return (
        isinstance(value, str)
        and _PLAIN_HTTPS.fullmatch(value) is not None
        and not any(ord(c) <= 0x20 or ord(c) == 0x7F for c in value)
    )


def validate_inventory(doc: Any) -> list[str]:
    """Return every problem found; an empty list means the document is sound.

    Counts, years, dates and best-clear scenes are recomputed from the scene rows, so
    a document cannot carry a ledger that disagrees with its own scenes.
    """
    if not isinstance(doc, dict):
        return ["document is not an object"]
    problems: list[str] = []
    if doc.get("schema_version") != INVENTORY_SCHEMA:
        problems.append(f"schema_version must be {INVENTORY_SCHEMA}")
    for flag, expected in (
        ("provisional", True),
        ("metadata_only", True),
        ("pixels_fetched", False),
        ("assets_requested", False),
    ):
        if doc.get(flag) is not expected:
            problems.append(f"{flag} must be {expected}")
    if doc.get("guardrails") != list(GUARDRAILS):
        problems.append("guardrails are missing or altered")
    if doc.get("prohibited_outputs") != list(PROHIBITED_OUTPUTS):
        problems.append("prohibited_outputs are missing or altered")
    if doc.get("limits") != list(INVENTORY_LIMITS):
        problems.append("limits are missing or altered")
    if doc.get("interim_acquisition_note") != INVENTORY_INTERIM_NOTE:
        problems.append("interim_acquisition_note is missing or altered")
    if parse_stamp(doc.get("generated_at")) is None:
        problems.append("generated_at is not a timestamp")
    window = doc.get("window")
    low = parse_stamp(window.get("start")) if isinstance(window, dict) else None
    high = parse_stamp(window.get("end")) if isinstance(window, dict) else None
    if low is None or high is None or low > high:
        problems.append("window needs a start that is not after its end")
    cutoff = doc.get("cloud_cutoff_pct")
    if not _is_number(cutoff) or not 0 <= cutoff <= 100:
        problems.append("cloud_cutoff_pct must be a number from 0 to 100")
        cutoff = None
    catalog = doc.get("catalog")
    if not (
        isinstance(catalog, dict)
        and catalog.get("access") == "anonymous"
        and _plain_https_endpoint(catalog.get("endpoint"))
        and isinstance(catalog.get("name"), str)
        and catalog["name"].strip()
    ):
        problems.append(
            "catalog needs a name, a plain https endpoint (no user, query or "
            "fragment) and anonymous access"
        )
    problems.extend(f"forbidden key {path}" for path in _forbidden_keys(doc))
    problems.extend(
        f"a string that looks like a URL or a signed query at {path}"
        for path in _forbidden_strings(doc)
    )

    sites = doc.get("sites")
    if not isinstance(sites, list) or not sites:
        problems.append("sites must be a non-empty list")
        return problems
    seen_sites: set[str] = set()
    for entry in sites:
        problems.extend(_validate_site(entry, seen_sites, cutoff))
    return problems


def _validate_site(entry: Any, seen_sites: set[str], cutoff: float | None) -> list[str]:
    if not isinstance(entry, dict) or not isinstance(entry.get("site"), dict):
        return ["a site entry is not an object with a site"]
    site = entry["site"]
    site_id = str(site.get("external_site_id"))
    problems: list[str] = []
    if site_id in seen_sites:
        problems.append(f"{site_id}: site listed twice")
    seen_sites.add(site_id)
    if not _ENTITY_ID.match(str(site.get("producer_entity_id"))):
        problems.append(
            f"{site_id}: producer_entity_id must look like ent_ plus 32 hex"
        )
    collections = entry.get("collections")
    if not isinstance(collections, dict) or not collections:
        return [*problems, f"{site_id}: collections must be a non-empty object"]
    for name, body in collections.items():
        problems.extend(_validate_collection(site_id, name, body, cutoff))
    return problems


def _validate_collection(
    site_id: str, name: str, body: Any, cutoff: float | None
) -> list[str]:
    label = f"{site_id}/{name}"
    if not isinstance(body, dict):
        return [f"{label}: not an object"]
    problems: list[str] = []
    ledger = body.get("ledger")
    admitted = body.get("admitted_scenes")
    excluded = body.get("excluded_scenes")
    if not (
        isinstance(ledger, dict)
        and isinstance(admitted, list)
        and isinstance(excluded, list)
    ):
        return [f"{label}: ledger, admitted_scenes and excluded_scenes are required"]

    if not _same(ledger.get("admitted"), len(admitted)):
        problems.append(f"{label}: ledger admitted does not match the admitted scenes")
    if not _same(ledger.get("excluded"), len(excluded)):
        problems.append(f"{label}: ledger excluded does not match the excluded scenes")
    if not _same(ledger.get("considered"), len(admitted) + len(excluded)):
        problems.append(f"{label}: considered is not admitted plus excluded")
    reasons = Counter(
        str(e.get("reason")) if isinstance(e, dict) else "?" for e in excluded
    )
    if not _same(ledger.get("by_reason"), dict(sorted(reasons.items()))):
        problems.append(f"{label}: by_reason does not match the excluded scenes")
    if any(
        not isinstance(e, dict) or not e.get("scene_id") or not e.get("reason")
        for e in excluded
    ):
        problems.append(f"{label}: an excluded scene lacks a scene_id or a reason")

    items: Counter[str] = Counter()
    dates: defaultdict[str, set[str]] = defaultdict(set)
    ids: set[str] = set()
    clearest: dict[str, tuple[Any, ...]] = {}
    previous: tuple[Any, str] | None = None
    for row in admitted:
        if not isinstance(row, dict):
            problems.append(f"{label}: an admitted scene is not an object")
            continue
        scene_id = str(row.get("scene_id"))
        when = parse_stamp(row.get("acquired_at"))
        cloud = row.get("cloud_cover_pct")
        if scene_id in ids:
            problems.append(f"{label}: scene {scene_id} admitted twice")
        ids.add(scene_id)
        if when is None:
            problems.append(
                f"{label}: admitted scene {scene_id} has no acquisition time"
            )
            continue
        if not _is_number(cloud) or not 0 <= cloud <= 100:
            problems.append(
                f"{label}: admitted scene {scene_id} has no valid cloud cover"
            )
            continue
        if cutoff is not None and cloud > cutoff:
            problems.append(f"{label}: admitted scene {scene_id} is above the cutoff")
        if not _SHA256.match(str(row.get("record_sha256"))):
            problems.append(f"{label}: scene {scene_id} lacks a record_sha256")
        order = (when, scene_id)
        if previous is not None and order < previous:
            problems.append(f"{label}: admitted scenes are not in time order")
        previous = order
        year = str(when.year)
        items[year] += 1
        dates[year].add(when.date().isoformat())
        key = (cloud, when, scene_id)
        if year not in clearest or key < clearest[year]:
            clearest[year] = key

    per_year = body.get("per_year")
    expected_years = {
        year: {"admitted_items": items[year], "admitted_dates": len(dates[year])}
        for year in sorted(items)
    }
    if not _same(per_year, expected_years):
        problems.append(f"{label}: per_year does not match the admitted scenes")
    best = body.get("best_clear_per_year")
    if not isinstance(best, dict) or {
        year: row.get("scene_id") if isinstance(row, dict) else None
        for year, row in best.items()
    } != {year: key[2] for year, key in clearest.items()}:
        problems.append(
            f"{label}: best_clear_per_year does not match the admitted scenes"
        )
    else:
        rows = {r.get("scene_id"): r for r in admitted if isinstance(r, dict)}
        for year, row in best.items():
            if row != rows.get(row.get("scene_id")):
                problems.append(
                    f"{label}: best clear scene {year} differs from its row"
                )
    return problems


__all__ = [
    "INVENTORY_INTERIM_NOTE",
    "INVENTORY_LIMITS",
    "INVENTORY_SCHEMA",
    "CatalogScene",
    "build_collection_inventory",
    "build_inventory",
    "build_site_inventory",
    "parse_stamp",
    "to_json",
    "validate_inventory",
]
