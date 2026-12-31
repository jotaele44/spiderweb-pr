"""HTTP controls for the visualization engine API."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("jsonschema")

from fastapi import FastAPI  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from server.backend import viz_api  # noqa: E402
from viz_engine.snapshot import freeze_snapshot  # noqa: E402

FIX = Path(__file__).parent / "fixtures" / "viz"


def cfg(view: str) -> dict:
    return json.loads((FIX / "configs" / f"{view}.json").read_text(encoding="utf-8"))


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("SPIDERWEB_WRITE_TOKEN", "t" * 40)
    monkeypatch.delenv("PRII_ACCESS_MODE", raising=False)
    snaps = tmp_path / "snaps"
    shutil.copytree(FIX / "pilot_snapshot", snaps / "pilot")
    app = FastAPI()
    app.include_router(
        viz_api.create_router(snapshots_dir=snaps, outputs_dir=tmp_path / "out")
    )
    return TestClient(app), snaps, tmp_path / "out"


def post(client, view="xy", snapshot="pilot", config=None):
    return client.post(
        "/v1/viz/render",
        headers={"Authorization": "Bearer " + "t" * 40},
        json={
            "snapshot": snapshot,
            "view": view,
            "config": config if config is not None else cfg(view),
        },
    )


def refreeze(snap: Path) -> None:
    m = json.loads((snap / "snapshot.json").read_text())
    freeze_snapshot(
        snap,
        snapshot_id=m["snapshot_id"],
        version=m["version"],
        crs=m["crs"],
        vertical_datum=m["vertical_datum"],
        extent=m["extent"],
    )


def test_lists_the_snapshots_in_the_allow_listed_directory(env):
    client, snaps, _ = env
    (snaps / "stray").mkdir()  # no manifest: not a snapshot
    (snaps / "Bad Name").mkdir()
    shutil.copytree(snaps / "pilot", snaps / "Bad Name", dirs_exist_ok=True)
    body = client.get("/v1/viz/snapshots").json()
    assert [s["id"] for s in body["snapshots"]] == ["pilot"]
    s = body["snapshots"][0]
    assert s["vertical_datum"] == "NAVD88"
    assert {"layer_id": "dem_fixture", "kind": "raster_dem"} in s["layers"]


def test_empty_when_the_directory_does_not_exist(tmp_path):
    app = FastAPI()
    app.include_router(
        viz_api.create_router(
            snapshots_dir=tmp_path / "none", outputs_dir=tmp_path / "o"
        )
    )
    assert TestClient(app).get("/v1/viz/snapshots").json() == {"snapshots": []}


@pytest.mark.parametrize(
    "view,media",
    [("xy", "image/svg+xml"), ("section", "image/svg+xml"), ("3d", "model/gltf+json")],
)
def test_a_passing_render_returns_receipt_artifact_and_export(env, view, media):
    client, _, out = env
    r = post(client, view)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "PASS" and body["publication_ready"] is True
    assert body["receipt"]["render_id"] == body["render_id"]
    art = client.get(body["artifact_url"])
    assert art.status_code == 200 and art.headers["content-type"].startswith(media)
    assert "sandbox" in art.headers["content-security-policy"]
    assert art.headers["x-content-type-options"] == "nosniff"
    assert client.get(body["receipt_url"]).json() == body["receipt"]
    before = {
        str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()
    }
    exported = client.get(body["export_url"])
    assert exported.status_code == 200 and exported.content == art.content
    assert "attachment" in exported.headers["content-disposition"]
    assert not (out / body["render_id"] / "publication").exists()
    assert {
        str(p.relative_to(out)): p.read_bytes() for p in out.rglob("*") if p.is_file()
    } == before


def test_the_same_request_lands_in_the_same_place_with_the_same_bytes(env):
    client, *_ = env
    a, b = post(client).json(), post(client).json()
    assert a["render_id"] == b["render_id"]
    assert (
        client.get(a["artifact_url"]).content == client.get(b["artifact_url"]).content
    )


def test_a_failed_render_is_shown_but_never_exportable(env):
    client, snaps, _ = env
    path = snaps / "pilot" / "layers" / "dem.json"
    doc = json.loads(path.read_text())
    doc["vertical_datum"] = "MSL"
    path.write_text(json.dumps(doc, indent=1, sort_keys=True) + "\n")
    refreeze(snaps / "pilot")
    body = post(client).json()
    assert body["status"] == "FAIL" and body["publication_ready"] is False
    assert "DATUM_MISMATCH" in {
        i["code"] for i in body["receipt"]["validation"]["issues"]
    }
    art = client.get(body["artifact_url"])
    assert art.status_code == 200 and "NOT FOR PUBLICATION" in art.text
    blocked = client.get(body["export_url"])
    assert blocked.status_code == 409 and "not exportable" in blocked.json()["detail"]


def post_formats(client, view, formats):
    return client.post(
        "/v1/viz/render",
        headers={"Authorization": "Bearer " + "t" * 40},
        json={
            "snapshot": "pilot",
            "view": view,
            "config": cfg(view),
            "formats": formats,
        },
    )


def test_a_format_is_served_and_exported_only_if_the_receipt_lists_it(env):
    client, *_ = env
    body = post_formats(client, "section", ["png"]).json()
    png = client.get(body["artifact_url"], params={"format": "png"})
    assert png.headers["content-type"] == "image/png" and png.content[:4] == b"\x89PNG"
    exported = client.get(body["export_url"], params={"format": "png"})
    assert exported.content == png.content
    assert "pilot_fixture_section.png" in exported.headers["content-disposition"]
    for url in (body["artifact_url"], body["export_url"]):
        assert client.get(url, params={"format": "geotiff"}).status_code == 404
        assert client.get(url, params={"format": "../receipt.json"}).status_code == 404
    refused = post_formats(client, "section", ["geotiff"])
    assert refused.status_code == 422 and "not available" in refused.json()["detail"]


def test_no_format_of_a_failed_render_is_exportable(env):
    client, snaps, _ = env
    path = snaps / "pilot" / "layers" / "dem.json"
    doc = json.loads(path.read_text())
    doc["vertical_datum"] = "MSL"
    path.write_text(json.dumps(doc))
    refreeze(snaps / "pilot")
    body = post_formats(client, "xy", ["png"]).json()
    assert body["status"] == "FAIL"
    assert client.get(body["artifact_url"], params={"format": "png"}).status_code == 200
    for fmt in ("png", "geotiff"):
        assert client.get(body["export_url"], params={"format": fmt}).status_code == 409


@pytest.mark.parametrize("name", ["../x", "png/../../x", "/tmp/x", "PNG", "", "png\0"])
def test_a_format_name_that_is_not_listed_writes_nothing(env, tmp_path, name):
    client, *_ = env
    before = sorted(tmp_path.rglob("*"))
    assert post_formats(client, "section", [name]).status_code == 422
    assert sorted(tmp_path.rglob("*")) == before


def test_a_later_request_keeps_the_formats_already_made(env):
    client, *_ = env
    first = post_formats(client, "section", ["png"]).json()
    png = client.get(first["export_url"], params={"format": "png"})
    assert png.status_code == 200
    again = post_formats(client, "section", []).json()
    assert again["render_id"] == first["render_id"]
    assert [o["format"] for o in again["receipt"]["outputs"]] == ["png"]
    kept = client.get(first["export_url"], params={"format": "png"})
    assert (kept.status_code, kept.content) == (200, png.content)


def test_export_refuses_when_the_stored_artifact_was_changed(env):
    client, _, out = env
    body = post(client).json()
    stored = out / body["render_id"] / body["receipt"]["output"]["file"]
    stored.write_text(stored.read_text() + "<!-- edited -->")
    blocked = client.get(body["export_url"])
    assert (
        blocked.status_code == 409 and "no longer matches" in blocked.json()["detail"]
    )


def test_unknown_snapshot_is_404_and_a_bad_id_is_422(env):
    client, *_ = env
    assert post(client, snapshot="missing").status_code == 404
    for bad in ("../pilot", "pilot/..", "PILOT", "a b", "pilot\x00"):
        r = post(client, snapshot=bad)
        assert r.status_code == 422, bad


def test_bad_config_is_422_with_a_plain_message(env):
    client, *_ = env
    r = post(client, config={"width": 10})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)
    assert "width" in r.json()["detail"]
    assert post(client, config={"unknown_key": 1}).status_code == 422
    assert post(client, config={"layers": ["../../etc"]}).status_code == 422


def test_section_needs_a_transect_and_refuses_oversize_exaggeration(env):
    client, *_ = env
    assert post(client, "section", config={}).status_code == 422
    big = {**cfg("section"), "vertical_exaggeration": 50}
    r = post(client, "section", config=big)
    assert r.status_code == 422 and "vertical exaggeration" in r.json()["detail"]


def test_changed_snapshot_bytes_are_409(env):
    client, snaps, _ = env
    path = snaps / "pilot" / "layers" / "wells.json"
    path.write_text(path.read_text().replace("150.0", "1500.0"))
    r = post(client)
    assert r.status_code == 409 and "sha256" in r.json()["detail"]


def test_malformed_and_unknown_render_ids(env):
    client, *_ = env
    assert client.get("/v1/viz/renders/not-a-hash/artifact").status_code == 422
    assert client.get("/v1/viz/renders/" + "0" * 64 + "/receipt").status_code == 404
    assert client.get("/v1/viz/renders/" + "0" * 64 + "/export").status_code == 404


def _mounted(flag: str | None) -> bool:
    import os
    import subprocess
    import sys

    env = {k: v for k, v in os.environ.items() if k != "SPIDERWEB_VIZ_ENABLED"}
    if flag is not None:
        env["SPIDERWEB_VIZ_ENABLED"] = flag
    code = (
        "from server.backend.main import app;"
        "print(any(p.startswith('/v1/viz') for p in app.openapi()['paths']))"
    )
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run(
        [sys.executable, "-c", code],
        cwd=root,
        env={**env, "PYTHONPATH": str(root)},
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )
    return out.stdout.strip().splitlines()[-1] == "True"


def test_the_router_is_not_mounted_unless_enabled():
    pytest.importorskip("aiosqlite")
    pytest.importorskip("sse_starlette")
    assert _mounted(None) is False
    assert _mounted("0") is False
    assert _mounted("1") is True


def test_a_symlink_out_of_the_snapshots_directory_is_refused(env, tmp_path):
    client, snaps, _ = env
    outside = tmp_path / "elsewhere"
    shutil.copytree(FIX / "pilot_snapshot", outside)
    (snaps / "linked").symlink_to(outside, target_is_directory=True)
    r = post(client, snapshot="linked")
    assert r.status_code == 422 and "escapes" in r.json()["detail"]
    # the list route never follows it into a render, and the real snapshot still works
    assert post(client).status_code == 200


def test_a_render_directory_that_links_out_is_refused(env, tmp_path):
    client, _, out = env
    body = post(client).json()
    rid = "f" * 64
    elsewhere = tmp_path / "elsewhere_render"
    shutil.copytree(out / body["render_id"], elsewhere)
    (out / rid).symlink_to(elsewhere, target_is_directory=True)
    for route in ("artifact", "receipt", "export"):
        r = client.get(f"/v1/viz/renders/{rid}/{route}")
        assert r.status_code == 422 and "escapes" in r.json()["detail"], route


def test_a_stored_receipt_cannot_point_at_a_file_outside_its_render(env):
    client, _, out = env
    body = post(client).json()
    rp = out / body["render_id"] / "receipt.json"
    doc = json.loads(rp.read_text())
    doc["output"]["file"] = "../../../etc/passwd"
    rp.write_text(json.dumps(doc))
    r = client.get(body["artifact_url"])
    assert r.status_code == 409 and "outside its render" in r.json()["detail"]
