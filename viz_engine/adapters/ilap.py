"""ILAP cluster adapter.

Source: the YAML ledger written by ``scripts/rescore_ilap_clusters.py`` (``clusters``), or
a JSON list or ``{"ilap_clusters": [...]}``, of records shaped like
``schemas/ilap_cluster.schema.json``.  A cluster is an analytic grouping, "not
proof": whatever its evidence tier, it is carried as ``inferred`` and keeps the
``CANDIDATE_NOT_IDENTITY`` flag.  Clusters without a Polygon geometry, and rejected
clusters, are skipped and listed.  ILAP corridor candidates are flight-based and are
never turned into connections.

A geometry is the convex hull of the cluster's Pin positions: the extent of the evidence
points, not the outline of a site.  Today ``configs/master_pin_registry.yaml`` holds no
Pins, so the real ledger is empty; the adapter then raises rather than inventing clusters.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import base
from .base import AdapterError

NAME = "ilap_clusters"


class IlapClusterAdapter:
    name = NAME

    def __init__(self, clusters: str | Path) -> None:
        self.clusters = Path(clusters)

    def _records(self) -> list[dict[str, Any]]:
        text = self.clusters.read_text(encoding="utf-8")
        if self.clusters.suffix in (".yaml", ".yml"):
            import yaml

            doc = yaml.safe_load(text)
        else:
            doc = json.loads(text)
        if isinstance(doc, dict):
            doc = doc["clusters"] if "clusters" in doc else doc.get("ilap_clusters")
        return list(doc or [])

    def build(
        self, out_dir: str | Path, *, snapshot_id: str, version: str
    ) -> dict[str, Any]:
        out = Path(out_dir)
        records = self._records()
        features: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = []
        for rec in records:
            cid = rec.get("ilap_cluster_id", "<missing id>")
            geom = rec.get("cluster_geometry")
            if rec.get("review_status") == "rejected":
                skipped.append({"id": cid, "reason": "review_status_rejected"})
            elif not geom:
                skipped.append({"id": cid, "reason": "no_geometry"})
            elif geom.get("type") != "Polygon":
                skipped.append(
                    {"id": cid, "reason": f"unsupported_geometry:{geom.get('type')}"}
                )
            else:
                features.append(
                    {
                        "id": cid,
                        "geometry": geom,
                        "properties": {
                            "evidence": "inferred",
                            "identity": "CANDIDATE_NOT_IDENTITY",
                            "ilap_area_id": rec.get("ilap_area_id"),
                            "cluster_name": rec.get("cluster_name"),
                            "node_count": rec.get("node_count"),
                            "geometry_basis": rec.get("cluster_geometry_basis"),
                            "dominant_evidence_tier": rec.get("dominant_evidence_tier"),
                            "confidence_band": rec.get("confidence_band"),
                            "cluster_coherence_score": rec.get(
                                "cluster_coherence_score"
                            ),
                            "review_status": rec.get("review_status"),
                            "contradiction_flags": rec.get("contradiction_flags", []),
                            "gap_flags": rec.get("gap_flags", []),
                            "notes": rec.get("notes"),
                        },
                    }
                )
        if not features:
            raise AdapterError(
                f"no cluster with a Polygon geometry ({len(records)} record(s); "
                f"skipped: {[s['id'] for s in skipped]})"
            )
        base.write_layer(
            out,
            "areas.json",
            {
                "layer_id": "ilap_clusters",
                "kind": "areas",
                "crs": "EPSG:4326",
                "vertical_datum": None,
                "source": {
                    "adapter": NAME,
                    "adapter_version": base.ADAPTER_VERSION,
                    "owner": "spiderweb-pr",
                    "authority": "ILAP analytic clusters; not proof",
                    "inputs": [base.fingerprint(self.clusters)],
                    "skipped": skipped,
                },
                "features": features,
            },
        )
        return base.finish(
            out, snapshot_id=snapshot_id, version=version, features=features
        )
