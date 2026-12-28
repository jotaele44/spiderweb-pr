"""Admission of the five frozen, public TIGER2025 administrative boundaries.

Raw geometry is served byte-for-byte. Computed GIS responses use the admitted
source GEOID instead of the serialization row index. No other producer data
or alternate output paths are consulted by this adapter.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path

ADMIN_REFERENCE_IDS = frozenset({"municipios", "tracts", "places", "barrios", "puma"})
_GEOID_LENGTH = {"municipios": 5, "tracts": 11, "places": 7, "barrios": 10, "puma": 7}
_HASH = re.compile(r"[0-9a-f]{64}")
_MAX_BYTES = 32_000_000


class AdminReferenceUnavailable(ValueError):
    def __init__(self, reason: str, *, missing: bool = False):
        super().__init__(reason)
        self.missing = missing


@dataclass(frozen=True)
class AdminReference:
    layer: str
    payload: bytes
    features: list[dict]
    sha256: str

    def receipt(self) -> dict:
        return {
            "path": f"data/{self.layer}.geojson",
            "exists": True,
            "sha256": self.sha256,
            "row_count": len(self.features),
            "source_snapshot": "TIGER2025",
            "crs": "EPSG:4326",
            "identity_field": "GEOID",
        }


def _expected(root: Path, layer: str) -> dict:
    if layer not in ADMIN_REFERENCE_IDS:
        raise AdminReferenceUnavailable("Not an admitted public administrative layer")
    try:
        manifest = json.loads((root / "data/tiger/2025/manifest.json").read_bytes())
        rows = [row for row in manifest["layers"] if row["layer"] == layer]
        if manifest["year"] != 2025 or len(rows) != 1:
            raise ValueError("wrong manifest or duplicate layer")
        expected = rows[0]["output"]
        if (
            expected["path"] != f"{layer}.geojson"
            or expected["crs"] != "EPSG:4326"
            or not isinstance(expected["sha256"], str)
            or not _HASH.fullmatch(expected["sha256"])
            or type(expected["bytes"]) is not int
            or not 0 < expected["bytes"] <= _MAX_BYTES
            or type(expected["feature_count"]) is not int
            or expected["feature_count"] <= 0
        ):
            raise ValueError("invalid manifest expectation")
        return expected
    except (OSError, ValueError, KeyError, TypeError):
        raise AdminReferenceUnavailable("Frozen TIGER2025 manifest unavailable or invalid") from None


def _verified_bytes(root: Path, layer: str) -> tuple[bytes, dict]:
    expected = _expected(root, layer)
    # Read only the fixed canonical path, never the alternate outputs/root
    # candidate paths used by non-reference layers. Hash the same bytes served.
    try:
        with (root / "data" / f"{layer}.geojson").open("rb") as stream:
            payload = stream.read(expected["bytes"] + 1)
    except FileNotFoundError:
        raise AdminReferenceUnavailable("Frozen TIGER2025 artifact missing", missing=True) from None
    except OSError:
        raise AdminReferenceUnavailable("Frozen TIGER2025 artifact unreadable") from None
    if (
        len(payload) != expected["bytes"]
        or hashlib.sha256(payload).hexdigest() != expected["sha256"]
    ):
        raise AdminReferenceUnavailable("Frozen TIGER2025 artifact fingerprint mismatch")
    return payload, expected


def admin_reference_status(root: Path, layer: str) -> tuple[bool, str | None]:
    """Request-time availability, not a stat-only claim or a cached success."""
    try:
        _verified_bytes(root, layer)
        return True, None
    except AdminReferenceUnavailable as exc:
        return False, str(exc)


def load_admin_reference(root: Path, layer: str) -> AdminReference:
    payload, expected = _verified_bytes(root, layer)
    try:
        document = json.loads(payload)
        features = document["features"]
        if document["type"] != "FeatureCollection" or not isinstance(features, list):
            raise ValueError("not a FeatureCollection")
        if len(features) != expected["feature_count"]:
            raise ValueError("feature count differs")
        normalized: list[dict] = []
        seen: set[str] = set()
        for feature in features:
            props = feature["properties"]
            geoid = props["GEOID"]
            if (
                feature["type"] != "Feature"
                or not isinstance(geoid, str)
                or not geoid.startswith("72")
                or not geoid.isascii()
                or not geoid.isdigit()
                or len(geoid) != _GEOID_LENGTH[layer]
                or geoid in seen
                or not isinstance(props["NAME"], str)
                or not props["NAME"].strip()
                or feature["geometry"]["type"] not in ("Polygon", "MultiPolygon")
            ):
                raise ValueError("invalid public feature identity")
            seen.add(geoid)
            # Preserve the original GeoJSON file; only the response-level
            # feature identifier in computed search/query/identify is normalized.
            normalized.append({**feature, "id": geoid})
    except (ValueError, KeyError, TypeError):
        raise AdminReferenceUnavailable("Frozen TIGER2025 artifact geometry/identity invalid") from None
    return AdminReference(layer, payload, normalized, expected["sha256"])
