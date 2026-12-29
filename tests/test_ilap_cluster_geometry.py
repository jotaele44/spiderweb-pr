"""ILAP cluster geometry: Pins -> ledger -> viz adapter -> map. All Pins are made up."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import jsonschema
import pytest
import yaml

from viz_engine.adapters import AdapterError, IlapClusterAdapter
from viz_engine.engine import render
from viz_engine.snapshot import load_snapshot

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "rescore", ROOT / "scripts" / "rescore_ilap_clusters.py"
)
rescore = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rescore)

TRIANGLE = [(-66.30, 18.10), (-66.20, 18.10), (-66.25, 18.20)]


def pin(n: int, position=None, cluster="ILAP_CLUSTER_SYN", **extra) -> dict:
    lon, lat = position or (None, None)
    return {
        "pin_uid": f"PIN_SYN_{n:06d}", "lon": lon, "lat": lat, "ilap_cluster_id": cluster,
        "ilap_area_id": "ILAP_AREA_SYN", "node_role": "HYDRO_NODE", "evidence_tier": "T3", **extra,
    }  # fmt: skip


def only(pins) -> dict:
    (cluster,) = rescore.build_ledger({"pins": pins})["clusters"]
    return cluster


def test_hull_uses_only_pins_with_a_position():
    inside = pin(4, (-66.25, 18.12))
    c = only([*(pin(i, p) for i, p in enumerate(TRIANGLE)), inside, pin(9)])
    ring = c["cluster_geometry"]["coordinates"][0]
    assert {tuple(p) for p in ring} == set(TRIANGLE) and ring[0] == ring[-1]
    assert c["cluster_geometry_basis"]["pins_without_position"] == ["PIN_SYN_000009"]
    assert len(c["cluster_geometry_basis"]["pins_used"]) == 4 and c["node_count"] == 5


def test_a_point_geometry_counts_as_a_position():
    third = pin(3, geometry={"type": "Point", "coordinates": list(TRIANGLE[2])})
    assert only([pin(1, TRIANGLE[0]), pin(2, TRIANGLE[1]), third])["cluster_geometry"]
    line = pin(
        3, geometry={"type": "LineString", "coordinates": [[-66, 18], [-66.1, 18]]}
    )
    assert (
        only([pin(1, TRIANGLE[0]), pin(2, TRIANGLE[1]), line])["cluster_geometry"]
        is None
    )


@pytest.mark.parametrize(
    ("positions", "reason"),
    [
        ([None, None], "fewer_than_three_distinct_positions"),
        (TRIANGLE[:2], "fewer_than_three_distinct_positions"),
        (
            [TRIANGLE[0], TRIANGLE[1], TRIANGLE[1]],
            "fewer_than_three_distinct_positions",
        ),
        ([(-66.3, 18.1), (-66.2, 18.2), (-66.1, 18.3)], "positions_on_one_line"),
    ],
)
def test_too_little_evidence_gives_null_never_a_buffer(positions, reason):
    c = only([pin(i, p) for i, p in enumerate(positions)])
    assert c["cluster_geometry"] is None
    assert c["cluster_geometry_basis"]["null_reason"] == reason


def test_every_cluster_matches_the_schema_and_pin_order_does_not_matter():
    schema = json.loads((ROOT / "schemas" / "ilap_cluster.schema.json").read_text())
    pins = [
        *(pin(i, p) for i, p in enumerate(TRIANGLE)),
        pin(8, cluster="ILAP_CLUSTER_LONE"),
    ]
    clusters = rescore.build_ledger({"pins": pins})["clusters"]
    for cluster in clusters:
        jsonschema.validate(cluster, schema)
    shapes = [c["cluster_geometry"] for c in clusters]
    again = rescore.build_ledger({"pins": pins[::-1]})["clusters"]
    assert [c["cluster_geometry"] for c in again] == shapes


def test_pins_to_ledger_to_map(tmp_path, monkeypatch):
    registry, ledger = tmp_path / "pins.yaml", tmp_path / "ledger.yaml"
    pins = [
        *(pin(i, p) for i, p in enumerate(TRIANGLE)),
        pin(8, cluster="ILAP_CLUSTER_LONE"),
    ]
    registry.write_text(yaml.safe_dump({"pins": pins}))
    monkeypatch.setattr(
        sys, "argv", ["x", "--registry", str(registry), "--output", str(ledger)]
    )
    assert rescore.main() == 0
    IlapClusterAdapter(ledger).build(tmp_path / "s", snapshot_id="ilap", version="1")
    layer = load_snapshot(tmp_path / "s").layer("areas")
    assert [f["id"] for f in layer["features"]] == ["ILAP_CLUSTER_SYN"]
    assert layer["source"]["skipped"] == [
        {"id": "ILAP_CLUSTER_LONE", "reason": "no_geometry"}
    ]
    props = layer["features"][0]["properties"]
    assert (props["evidence"], props["identity"]) == (
        "inferred",
        "CANDIDATE_NOT_IDENTITY",
    )
    assert len(props["geometry_basis"]["pins_used"]) == 3
    res = render(tmp_path / "s", "xy", {}, tmp_path / "r")
    assert res.status == "PASS" and res.receipt["evidence_counts"]["inferred"] == 1


def test_the_real_registry_still_gives_no_cluster(tmp_path):
    ledger = rescore.build_ledger(yaml.safe_load(rescore.DEFAULT_REGISTRY.read_text()))
    assert ledger["clusters"] == []
    path = tmp_path / "ledger.yaml"
    path.write_text(yaml.safe_dump(ledger))
    with pytest.raises(AdapterError, match="no cluster"):
        IlapClusterAdapter(path).build(tmp_path / "s", snapshot_id="i", version="1")
