"""AguaYLuz surface-water adapter: NHD streams, canals and waterbodies.

Source: a checkout of AguaYLuz, read-only.  AguaYLuz owns the hydrology; this adapter
only copies what one map needs into a frozen snapshot and records which files, by
SHA-256, it came from.

* ``data/geo/streams/<huc8>.geojson``   NHD reaches (id, name, flow_type, flowdir)
* ``data/geo/pr_waterbodies.geojson``   NHD lakes, ponds, swamps and reservoirs

Two reaches share a node only when their published end coordinates are identical;
nothing is snapped, so a gap in the source stays a gap.  Flow direction is carried only
where NHD publishes it (``flowdir: with_digitized``); every other reach is ``unknown``.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from .. import dem as demlib
from ..validate import MULTI_BASIN
from . import base
from .base import AdapterError

NAME = "aguayluz_hydro"
STREAMS = "data/geo/streams"
WATERBODIES = "data/geo/pr_waterbodies.geojson"
SURFACE_RECEIPT = "data/hydro/ingest_surface_receipt.json"
# USGS maps Puerto Rico's NHD at 1:20,000 (not the 1:24,000 of the mainland).  National
# Map Accuracy Standards at that scale: 90% of well-defined points within 1/50 inch,
# which is 20,000 / 50 x 0.0254 = 10.16 m on the ground.
NHD_ACCURACY_M = 10.2
NHD_ACCURACY_BASIS = (
    "National Map Accuracy Standards at 1:20,000: 90% of well-defined points within "
    "1/50 inch (10.16 m); scale from "
    "https://www.usgs.gov/faqs/what-scale-are-data-national-hydrography-dataset-nhd"
)
# What NHD maps as a line on the ground, against what it draws to keep the network whole.
MAPPED = {"stream/river", "canal/ditch", "pipeline"}
SCHEMATIC = {
    "artificial path (through a waterbody)",
    "connector",
    "underground conduit",
}


def _evidence(flow_type: Any) -> str:
    if flow_type in MAPPED:
        return "observed"
    return "inferred" if flow_type in SCHEMATIC else "unknown"


def _node(point: list[float]) -> str:
    return f"N:{point[0]},{point[1]}"


class AguaYLuzHydroAdapter:
    name = NAME

    def __init__(
        self,
        repo_root: str | Path,
        *,
        bbox: list[float] | None = None,
        commit: str | None = None,
        terrain: (
            Callable[[list[float]], tuple[dict[str, Any], dict[str, Any]]] | None
        ) = None,
    ) -> None:
        """*terrain* gives full-resolution elevations for a bbox, plus their source."""
        self.terrain = terrain
        self.root = Path(repo_root)
        self.bbox = bbox
        self.commit = commit

    def _features(self, path: Path) -> list[dict[str, Any]]:
        doc = json.loads(path.read_text(encoding="utf-8"))
        return [
            f
            for f in doc["features"]
            if self.bbox is None
            or base.overlaps(self.bbox, f["geometry"]["coordinates"])
        ]

    def _record_end_elevations(
        self, reaches: list[dict[str, Any]]
    ) -> dict[str, Any] | None:
        """Lowest and highest ground each end of a directed reach may stand on.

        Taken from the full-resolution terrain, so that a map drawn from coarser terrain
        judges flow direction exactly as a detailed one does.
        """
        if self.terrain is None:
            return None
        pad = 0.01
        w, s, e, n = base.extent_of(reaches)
        dem, source = self.terrain([w - pad, s - pad, e + pad, n + pad])
        for f in reaches:
            props, line = f["properties"], f["geometry"]["coordinates"]
            if props["flow_direction"] != "digitized_downstream":
                continue
            props["end_elevations_m"] = [
                r and [round(v, 2) for v in r]
                for r in (
                    demlib.elevation_range(dem, line[0][0], line[0][1], NHD_ACCURACY_M),
                    demlib.elevation_range(
                        dem, line[-1][0], line[-1][1], NHD_ACCURACY_M
                    ),
                )
            ]
        return source

    def build(
        self, out_dir: str | Path, *, snapshot_id: str, version: str
    ) -> dict[str, Any]:
        out = Path(out_dir)
        stream_files = sorted((self.root / STREAMS).glob("*.geojson"))
        if not stream_files:
            raise AdapterError(f"no stream files under {self.root / STREAMS}")
        reaches: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        for path in stream_files:
            for f in self._features(path):
                p, geom = f["properties"], f["geometry"]
                fid = f"NHD:{p['id']}"
                if geom["type"] != "LineString":
                    skipped.append({"id": fid, "reason": f"geometry {geom['type']}"})
                    continue
                line = geom["coordinates"]
                reaches.append(
                    {
                        "id": fid,
                        "geometry": geom,
                        "properties": {
                            "evidence": _evidence(p.get("flow_type")),
                            "name": p.get("name"),
                            "flow_type": p.get("flow_type"),
                            "huc8": path.stem,
                            "from_node": _node(line[0]),
                            "to_node": _node(line[-1]),
                            "flow_direction": (
                                "digitized_downstream"
                                if p.get("flowdir") == "with_digitized"
                                else "unknown"
                            ),
                            "pressurised": p.get("flow_type") == "pipeline",
                        },
                    }
                )
        if not reaches:
            raise AdapterError("no stream reach meets the bbox")
        end_source = self._record_end_elevations(reaches)
        receipt = self.root / SURFACE_RECEIPT
        source: dict[str, Any] = {
            "adapter": NAME,
            "adapter_version": base.ADAPTER_VERSION,
            "owner": "aguayluz-pr",
            "authority": "USGS NHD large scale, as published by AguaYLuz",
            "evidence_tier": "T1",
            "aguayluz_commit": self.commit,
            "geometry_note": "simplified by AguaYLuz to 0.0003 deg; end points unchanged",
        }
        if receipt.is_file():
            doc = json.loads(receipt.read_text(encoding="utf-8"))
            source["source_receipt"] = {
                "file": SURFACE_RECEIPT,
                "status": doc.get("status"),
                "run_utc": doc.get("run_utc"),
            }
        base.write_layer(
            out,
            "streams.json",
            {
                "layer_id": "aguayluz_streams",
                "kind": "hydro_network",
                "crs": "EPSG:4326",
                "vertical_datum": None,
                "network_scope": MULTI_BASIN,
                "horizontal_accuracy_m": NHD_ACCURACY_M,
                "source": {
                    **source,
                    "horizontal_accuracy_basis": NHD_ACCURACY_BASIS,
                    "end_elevations": end_source,
                    "inputs": [base.fingerprint(p) for p in stream_files],
                    "skipped": skipped,
                },
                "features": reaches,
            },
            compact=True,
        )
        bodies = []
        water = self.root / WATERBODIES
        if water.is_file():
            bodies = [
                {
                    "id": f"NHDWB:{f['properties']['id']}",
                    "geometry": f["geometry"],
                    "properties": {
                        "evidence": "observed",
                        "name": f["properties"].get("name"),
                        "kind": f["properties"].get("kind"),
                    },
                }
                for f in self._features(water)
            ]
        if bodies:
            base.write_layer(
                out,
                "waterbodies.json",
                {
                    "layer_id": "aguayluz_waterbodies",
                    "kind": "waterbody",
                    "crs": "EPSG:4326",
                    "vertical_datum": None,
                    "source": {**source, "inputs": [base.fingerprint(water)]},
                    "features": bodies,
                },
                compact=True,
            )
        return base.finish(
            out,
            snapshot_id=snapshot_id,
            version=version,
            features=[*reaches, *bodies],
            extent=self.bbox,
        )
