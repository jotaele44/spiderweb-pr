"""Adapters: AguaYLuz aquifer bands and ILAP clusters -> frozen viz snapshots."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest

jsonschema = pytest.importorskip("jsonschema")

from viz_engine.adapters import (  # noqa: E402
    AdapterError,
    AguaYLuzAquiferAdapter,
    IlapClusterAdapter,
)
from viz_engine.engine import render  # noqa: E402
from viz_engine.snapshot import load_snapshot  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "viz"
SRC = FIX / "adapters"
SCHEMAS = Path(__file__).parent.parent / "schemas"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def aq(tmp_path, **kw):
    return AguaYLuzAquiferAdapter(
        SRC / "aquifer_band_registry.jsonl",
        locations=kw.pop("locations", SRC / "well_locations.json"),
        receipt=SRC / "aquifer_band_receipt.json",
    ).build(tmp_path / "aq", snapshot_id="aq_fixture", version="1", **kw)


def codes(res, severity="error"):
    return {
        i["code"]
        for i in res.receipt["validation"]["issues"]
        if i["severity"] == severity
    }


# --- AguaYLuz ---------------------------------------------------------------


def test_aguayluz_builds_a_valid_frozen_snapshot(tmp_path):
    manifest = aq(tmp_path)
    jsonschema.validate(
        manifest, json.loads((SCHEMAS / "viz_snapshot_v1.schema.json").read_text())
    )
    snap = load_snapshot(tmp_path / "aq")  # verifies hashes
    layer = snap.layer("wells")
    assert [f["id"] for f in layer["features"]] == ["USGSGW_175934066364800"]
    f = layer["features"][0]["properties"]
    assert f["depth_reference"] == "below_land_surface"
    assert f["bands_evidence_tier"] == "T2"
    assert [b["class"] for b in f["condition_bands"]][-1] == "critical"
    assert "observation_date" not in f  # first_observed is not a measurement date


def test_skipped_wells_are_listed_not_invented(tmp_path):
    aq(tmp_path)
    src = load_snapshot(tmp_path / "aq").layer("wells")["source"]
    assert src["skipped"] == [
        {"id": "USGSGW_180057066311300", "reason": "no_coordinates_supplied"}
    ]
    assert {i["file"] for i in src["inputs"]} == {
        "aquifer_band_registry.jsonl",
        "well_locations.json",
        "aquifer_band_receipt.json",
    }
    assert src["owner"] == "aguayluz-pr" and src["evidence_tier"] == "T2"


def test_coordinates_without_declared_evidence_are_unknown(tmp_path):
    aq(tmp_path)
    f = load_snapshot(tmp_path / "aq").layer("wells")["features"][0]
    assert f["properties"]["evidence"] == "unknown"


def test_declared_evidence_is_kept(tmp_path):
    loc = json.loads((SRC / "well_locations.json").read_text())
    loc["wells"]["175934066364800"]["evidence"] = "observed"
    p = tmp_path / "loc.json"
    p.write_text(json.dumps(loc))
    aq(tmp_path, locations=p)
    f = load_snapshot(tmp_path / "aq").layer("wells")["features"][0]
    assert f["properties"]["evidence"] == "observed"


def test_no_locations_means_no_snapshot(tmp_path):
    with pytest.raises(AdapterError, match="no well has coordinates"):
        AguaYLuzAquiferAdapter(SRC / "aquifer_band_registry.jsonl").build(
            tmp_path / "x", snapshot_id="x", version="1"
        )
    assert not (tmp_path / "x" / "snapshot.json").exists()


def test_locations_file_must_declare_its_schema(tmp_path):
    p = tmp_path / "loc.json"
    p.write_text(json.dumps({"wells": {}}))
    with pytest.raises(AdapterError, match="schema"):
        aq(tmp_path, locations=p)


def test_only_the_latest_revision_of_a_well_is_used(tmp_path):
    row = json.loads((SRC / "aquifer_band_registry.jsonl").read_text().splitlines()[0])
    r2 = {**row, "revision": 2, "registry_id": "AQBAND:175934066364800:r2"}
    reg = tmp_path / "reg.jsonl"
    reg.write_text(json.dumps(row) + "\n" + json.dumps(r2) + "\n")
    AguaYLuzAquiferAdapter(reg, locations=SRC / "well_locations.json").build(
        tmp_path / "o", snapshot_id="o", version="1"
    )
    f = load_snapshot(tmp_path / "o").layer("wells")["features"]
    assert len(f) == 1 and f[0]["properties"]["registry_revision"] == 2


def test_unsupported_depth_convention_fails_validation(tmp_path):
    row = json.loads((SRC / "aquifer_band_registry.jsonl").read_text().splitlines()[0])
    row["depth_convention"] = "feet above sea level"
    reg = tmp_path / "reg.jsonl"
    reg.write_text(json.dumps(row) + "\n")
    AguaYLuzAquiferAdapter(reg, locations=SRC / "well_locations.json").build(
        tmp_path / "o", snapshot_id="o", version="1"
    )
    res = render(tmp_path / "o", "xy", {}, tmp_path / "r")
    assert res.status == "FAIL" and "DEPTH_REFERENCE_UNSUPPORTED" in codes(res)


def test_wells_only_snapshot_renders_top_down_with_depth_warning(tmp_path):
    aq(tmp_path)
    res = render(tmp_path / "aq", "xy", {}, tmp_path / "r")
    assert res.status == "PASS" and res.receipt["publication_ready"]
    assert "WELL_DEPTH_UNKNOWN" in codes(res, "warning")
    assert res.receipt["evidence_counts"]["unknown"] == 1
    assert res.receipt["reference_frame"]["vertical_datum"] == "NOT_APPLICABLE"
    assert res.receipt["inputs"]["layers"][0]["source"]["skipped"]


@pytest.mark.parametrize("view", ["section", "3d"])
def test_wells_only_snapshot_cannot_render_vertical_views(tmp_path, view):
    aq(tmp_path)
    cfg = {"transect": [[-66.61, 17.99], [-66.59, 18.01]]} if view == "section" else {}
    res = render(tmp_path / "aq", view, cfg, tmp_path / "r")
    assert res.status == "FAIL" and "NO_RASTER" in codes(res)


def test_adapter_output_is_reproducible(tmp_path):
    a = aq(tmp_path / "a")
    b = aq(tmp_path / "b")
    assert a == b


# --- ILAP -------------------------------------------------------------------


def ilap(tmp_path, src=None):
    return IlapClusterAdapter(src or SRC / "ilap_clusters.json").build(
        tmp_path / "ilap", snapshot_id="ilap_fixture", version="1"
    )


def test_ilap_keeps_polygons_and_lists_what_it_skipped(tmp_path):
    ilap(tmp_path)
    layer = load_snapshot(tmp_path / "ilap").layer("areas")
    assert [f["id"] for f in layer["features"]] == ["CLUSTER_SYN_1"]
    assert {(s["id"], s["reason"]) for s in layer["source"]["skipped"]} == {
        ("CLUSTER_SYN_2", "review_status_rejected"),
        ("CLUSTER_SYN_3", "no_geometry"),
        ("CLUSTER_SYN_4", "unsupported_geometry:MultiPolygon"),
    }


def test_ilap_cluster_is_inferred_even_with_a_t1_tier(tmp_path):
    ilap(tmp_path)
    p = load_snapshot(tmp_path / "ilap").layer("areas")["features"][0]["properties"]
    assert p["dominant_evidence_tier"] == "T1"
    assert p["evidence"] == "inferred"
    assert p["identity"] == "CANDIDATE_NOT_IDENTITY"


def test_ilap_snapshot_renders_top_down(tmp_path):
    ilap(tmp_path)
    res = render(tmp_path / "ilap", "xy", {}, tmp_path / "r")
    assert res.status == "PASS"
    assert res.receipt["evidence_counts"]["inferred"] == 1
    assert [f["style"] for f in res.receipt["features"]] == ["polygon"]
    assert 'stroke-dasharray="3 4"' in res.artifact.read_text()


def test_ilap_with_no_usable_cluster_is_refused(tmp_path):
    p = tmp_path / "empty.json"
    p.write_text(json.dumps({"ilap_clusters": []}))
    with pytest.raises(AdapterError, match="no cluster"):
        ilap(tmp_path, p)


def test_ilap_duplicate_cluster_ids_fail_validation(tmp_path):
    doc = json.loads((SRC / "ilap_clusters.json").read_text())
    doc["ilap_clusters"].append(dict(doc["ilap_clusters"][0]))
    p = tmp_path / "dup.json"
    p.write_text(json.dumps(doc))
    ilap(tmp_path, p)
    res = render(tmp_path / "ilap", "xy", {}, tmp_path / "r")
    assert res.status == "FAIL" and "DUPLICATE_FEATURE_ID" in codes(res)


# --- both -------------------------------------------------------------------


def test_adapters_never_modify_their_inputs(tmp_path):
    before = {p: sha(p) for p in SRC.iterdir()}
    aq(tmp_path)
    ilap(tmp_path)
    assert before == {p: sha(p) for p in SRC.iterdir()}


# --- engine: wells without a depth, next to a DEM --------------------------


def test_well_without_depth_is_shown_at_the_surface_only(tmp_path):
    snap = tmp_path / "snap"
    shutil.copytree(FIX / "pilot_snapshot", snap)
    from viz_engine.snapshot import freeze_snapshot

    path = snap / "layers" / "wells.json"
    doc = json.loads(path.read_text())
    del doc["features"][0]["properties"]["depth_ft"]
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    m = json.loads((snap / "snapshot.json").read_text())
    freeze_snapshot(
        snap,
        snapshot_id=m["snapshot_id"],
        version=m["version"],
        crs=m["crs"],
        vertical_datum=m["vertical_datum"],
        extent=m["extent"],
    )
    cfg = json.loads((FIX / "configs" / "section.json").read_text())
    sec = render(snap, "section", cfg, tmp_path / "s")
    styles = {f["id"]: f["style"] for f in sec.receipt["features"]}
    assert sec.status == "PASS" and styles["W1"] == "well_surface_only"
    assert "WELL_DEPTH_UNKNOWN" in codes(sec, "warning")
    three = render(
        snap,
        "3d",
        json.loads((FIX / "configs" / "3d.json").read_text()),
        tmp_path / "t",
    )
    assert {f["id"]: f["style"] for f in three.receipt["features"]}["W1"] == "not_drawn"
