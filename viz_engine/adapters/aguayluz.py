"""AguaYLuz aquifer-band adapter.

Source: a frozen copy of AguaYLuz's ``data/aquifer_band_registry.jsonl`` (and
optionally ``aquifer_band_receipt.json``).  AguaYLuz owns this data; the adapter
only reads it.

The registry carries the PRDNER/USGS condition bands for five observation wells but
**no coordinates and no hole depth** (``axis_max_ft`` is a chart axis, not a depth).
A well is therefore drawn only when the caller supplies a locations file, e.g.::

    {"schema": "viz_well_locations/v1",
     "source": {"authority": "USGS NWIS site service", "retrieved": "2026-11-20"},
     "wells": {"175934066364800": {"lon": -66.61, "lat": 17.99, "evidence": "observed",
                                   "depth_ft": 150.0}}}

or points *sites* at AguaYLuz's own USGS site inventory
(``data/hydro/claims_usgs_sites.jsonl``), joined on the USGS site number and nothing
else.  That file publishes position, finished depth (feet below land surface) and
land-surface altitude (feet, with its vertical datum).

Wells without an entry are skipped and listed in ``source.skipped``.  An entry that
does not declare ``evidence`` is recorded as ``unknown``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import base
from .base import AdapterError

NAME = "aguayluz_aquifer_bands"
SUPPORTED_DEPTH_CONVENTION_PREFIX = "feet below land surface"
LOCATIONS_SCHEMA = "viz_well_locations/v1"
SITES_FORMAT = "aguayluz.hydro-claims/v1"


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def _current(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Latest revision per asset; superseded revisions are history, not wells."""
    latest: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["asset_id"]
        if key not in latest or row.get("revision", 0) >= latest[key].get(
            "revision", 0
        ):
            latest[key] = row
    return [latest[k] for k in sorted(latest)]


class AguaYLuzAquiferAdapter:
    name = NAME

    def __init__(
        self,
        registry: str | Path,
        *,
        locations: str | Path | None = None,
        receipt: str | Path | None = None,
        sites: str | Path | None = None,
        bbox: list[float] | None = None,
    ) -> None:
        if locations and sites:
            raise AdapterError("give either a locations file or a site inventory")
        self.registry = Path(registry)
        self.locations = Path(locations) if locations else None
        self.receipt = Path(receipt) if receipt else None
        self.sites = Path(sites) if sites else None
        self.bbox = bbox

    def _load_sites(
        self, path: Path, wanted: set[str]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        rows = _read_jsonl(path)
        header = rows[0] if rows else {}
        if header.get("_header") != SITES_FORMAT:
            raise AdapterError(f"site inventory must declare {SITES_FORMAT!r}")
        wells: dict[str, Any] = {}
        for row in rows:
            if row.get("id") not in wanted or "ll" not in row or row.get("x"):
                continue
            a = row.get("a", {})
            wells[row["id"]] = {
                "lat": row["ll"][0],
                "lon": row["ll"][1],
                "evidence": "observed",
                "depth_ft": a.get("well_constructed_depth"),
                "altitude_ft": a.get("altitude"),
                "altitude_datum": a.get("vertical_datum"),
                "position_accuracy_code": a.get("horizontal_positional_accuracy_code"),
            }
        return wells, {
            k: header.get(k)
            for k in ("authority", "source_key", "evidence_tier", "retrieved_utc")
        }

    def _load_locations(self) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.locations is None:
            return {}, {}
        doc = json.loads(self.locations.read_text(encoding="utf-8"))
        if doc.get("schema") != LOCATIONS_SCHEMA:
            raise AdapterError(
                f"locations file must declare schema {LOCATIONS_SCHEMA!r}"
            )
        return doc.get("wells", {}), doc.get("source", {})

    def build(
        self, out_dir: str | Path, *, snapshot_id: str, version: str
    ) -> dict[str, Any]:
        out = Path(out_dir)
        rows = _current(_read_jsonl(self.registry))
        wells, loc_source = (
            self._load_sites(self.sites, {r["site_no"] for r in rows})
            if self.sites
            else self._load_locations()
        )
        inputs = [base.fingerprint(self.registry)]
        if self.sites:
            inputs.append(base.fingerprint(self.sites))
        if self.locations:
            inputs.append(base.fingerprint(self.locations))
        source_receipt: dict[str, Any] = {}
        if self.receipt:
            inputs.append(base.fingerprint(self.receipt))
            doc = json.loads(self.receipt.read_text(encoding="utf-8"))
            source_receipt = {
                "last_status": doc.get("last_status"),
                "last_success_utc": doc.get("last_success_utc"),
                "source_byte_sha256": (doc.get("last_success") or {}).get(
                    "byte_sha256"
                ),
            }

        features: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        for row in rows:
            loc = wells.get(row["site_no"])
            if not loc or "lon" not in loc or "lat" not in loc:
                skipped.append(
                    {"id": row["asset_id"], "reason": "no_coordinates_supplied"}
                )
                continue
            if self.bbox and not base.in_bbox(self.bbox, loc["lon"], loc["lat"]):
                skipped.append({"id": row["asset_id"], "reason": "outside_bbox"})
                continue
            convention = str(row.get("depth_convention", ""))
            props: dict[str, Any] = {
                "evidence": loc.get("evidence", "unknown"),
                "site_no": row["site_no"],
                "name": row.get("site_name_source"),
                "municipality": row.get("municipality"),
                "depth_reference": (
                    "below_land_surface"
                    if convention.startswith(SUPPORTED_DEPTH_CONVENTION_PREFIX)
                    else f"unsupported: {convention}"
                ),
                "condition_bands": row["bands"],
                "bands_evidence_tier": row.get("evidence_tier"),
                "bands_authority_claim": row.get("authority_claim"),
                "bands_effective_date_status": row.get("effective_date_status"),
                "bands_first_observed_utc": row.get("first_observed_utc"),
                "registry_id": row.get("registry_id"),
                "registry_revision": row.get("revision"),
                "registry_material_digest": row.get("material_digest"),
            }
            for key in (
                "depth_ft",
                "depth_to_water_ft",
                "observation_date",
                "altitude_ft",
                "altitude_datum",
                "position_accuracy_code",
            ):
                if loc.get(key) is not None:
                    props[key] = loc[key]
            features.append(
                {
                    "id": row["asset_id"],
                    "geometry": {
                        "type": "Point",
                        "coordinates": [loc["lon"], loc["lat"]],
                    },
                    "properties": props,
                }
            )
        if not features:
            raise AdapterError(
                "no well has coordinates; supply a locations file or site inventory "
                f"(skipped: {[s['id'] for s in skipped]})"
            )
        base.write_layer(
            out,
            "wells.json",
            {
                "layer_id": "aguayluz_aquifer_wells",
                "kind": "wells",
                "crs": "EPSG:4326",
                "vertical_datum": None,
                "source": {
                    "adapter": NAME,
                    "adapter_version": base.ADAPTER_VERSION,
                    "owner": "aguayluz-pr",
                    "authority": "PRDNER condition bands as published by USGS; not independently verified",
                    "evidence_tier": "T2",
                    "coordinates_source": loc_source,
                    "inputs": inputs,
                    "source_receipt": source_receipt,
                    "skipped": skipped,
                },
                "features": features,
            },
        )
        return base.finish(
            out, snapshot_id=snapshot_id, version=version, features=features
        )
