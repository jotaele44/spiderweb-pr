"""Adapter protocol and shared helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from provenance_utils import compute_sha256

from ..snapshot import UNLIMITED, freeze_snapshot

ADAPTER_VERSION = "1"
NO_VERTICAL_REFERENCE = (
    "NOT_APPLICABLE"  # planimetric snapshot: no DEM, no datum claimed
)
EXTENT_PAD_DEG = 0.01


class AdapterError(ValueError):
    """The source holds nothing the engine can honestly render."""


class SnapshotAdapter(Protocol):
    name: str

    def build(
        self, out_dir: str | Path, *, snapshot_id: str, version: str
    ) -> dict[str, Any]:
        """Write and freeze a snapshot under *out_dir*; return its manifest."""


def fingerprint(path: Path) -> dict[str, Any]:
    return {
        "file": path.name,
        "sha256": compute_sha256(str(path), max_bytes=UNLIMITED),
        "bytes": path.stat().st_size,
    }


def write_layer(out_dir: Path, filename: str, layer: dict[str, Any]) -> None:
    target = out_dir / "layers"
    target.mkdir(parents=True, exist_ok=True)
    (target / filename).write_text(
        json.dumps(layer, indent=1, sort_keys=True) + "\n", encoding="utf-8"
    )


def _points(coords: Any) -> list[tuple[float, float]]:
    if coords and isinstance(coords[0], (int, float)):
        return [(float(coords[0]), float(coords[1]))]
    return [pt for part in coords for pt in _points(part)]


def extent_of(features: list[dict[str, Any]]) -> list[float]:
    pts = [pt for f in features for pt in _points(f["geometry"]["coordinates"])]
    lons, lats = [p[0] for p in pts], [p[1] for p in pts]
    pad = EXTENT_PAD_DEG
    return [
        round(min(lons) - pad, 6),
        round(min(lats) - pad, 6),
        round(max(lons) + pad, 6),
        round(max(lats) + pad, 6),
    ]


def finish(
    out_dir: Path,
    *,
    snapshot_id: str,
    version: str,
    features: list[dict[str, Any]],
    vertical_datum: str = NO_VERTICAL_REFERENCE,
) -> dict[str, Any]:
    return freeze_snapshot(
        out_dir,
        snapshot_id=snapshot_id,
        version=version,
        crs="EPSG:4326",
        vertical_datum=vertical_datum,
        extent=extent_of(features),
    )
