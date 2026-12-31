"""PNG, GeoTIFF and 3D Tiles exports: right place, right values, never from a FAIL render."""

from __future__ import annotations

import base64
import io
import json
import math
import shutil
import zipfile
from pathlib import Path

import jsonschema
import numpy as np
import pytest
from PIL import Image

from viz_engine import exports
from viz_engine.engine import (
    PublicationBlocked,
    export_publication,
    render,
    validated_publication_bytes,
    verify_artifact,
)
from viz_engine.placement import WGS84_A, ecef, place
from viz_engine.raster import SCALE, svg_to_png
from viz_engine.render_3d import _normals, _rgb
from viz_engine.snapshot import freeze_snapshot, load_snapshot
from viz_engine.svg import Svg

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "viz"
SNAP = FIX / "pilot_snapshot"


def cfg(view: str) -> dict:
    return json.loads((FIX / "configs" / f"{view}.json").read_text(encoding="utf-8"))


def failing_snapshot(tmp_path: Path) -> Path:
    snap = tmp_path / "bad"
    shutil.copytree(SNAP, snap)
    dem = json.loads((snap / "layers" / "dem.json").read_text())
    dem["vertical_datum"] = "MSL"
    (snap / "layers" / "dem.json").write_text(json.dumps(dem))
    m = json.loads((snap / "snapshot.json").read_text())
    keep = ("snapshot_id", "version", "crs", "vertical_datum", "extent")
    freeze_snapshot(snap, **{k: m[k] for k in keep})
    return snap


# --- PNG --------------------------------------------------------------------------------


def pixels(svg: Svg) -> np.ndarray:
    return np.asarray(
        Image.open(io.BytesIO(svg_to_png(svg.render("t"), "t"))).convert("RGB")
    )


def test_png_keeps_position_holes_clipping_and_order():
    svg = Svg(100, 60)
    outer = [(10.0, 10.0), (50.0, 10.0), (50.0, 50.0), (10.0, 50.0)]
    hole = [
        (20.0, 20.0),
        (40.0, 20.0),
        (40.0, 40.0),
        (20.0, 40.0),
    ]  # wound the same way
    svg.rings([outer, hole], "#ff0000", "none")
    svg.open_clip(60, 10, 20, 40)
    svg.rect(55, 5, 40, 50, "#0000ff")
    svg.polyline([(60, 30), (80, 30)], "#00ff00", 6)
    svg.close_clip()
    img = pixels(svg)
    assert img.shape == (60 * SCALE, 100 * SCALE, 3)

    def at(x: int, y: int) -> tuple[int, ...]:
        return tuple(int(v) for v in img[y * SCALE, x * SCALE])

    assert at(15, 15) == (255, 0, 0) and at(30, 30) == (255, 255, 255)
    assert at(70, 15) == (0, 0, 255) and at(57, 15) == at(85, 15) == (255, 255, 255)
    assert at(70, 30) == (0, 255, 0)  # the later line is on top


@pytest.mark.parametrize(
    "markup", ["<ellipse/>", '<rect filter="x"/>', '<g opacity="1"/>']
)
def test_png_refuses_what_it_cannot_draw(markup):
    svg = Svg(10, 10)
    svg.add(markup)
    with pytest.raises(ValueError, match="not supported in PNG"):
        svg_to_png(svg.render("t"), "t")


# --- placement on the globe -------------------------------------------------------------


def test_ecef_at_known_points():
    assert ecef(0, 0) == pytest.approx((WGS84_A, 0, 0))
    assert ecef(90, 0) == pytest.approx((0, WGS84_A, 0), abs=1e-6)
    assert ecef(0, 90)[2] == pytest.approx(6356752.314, abs=1e-3)


def test_matrix_puts_local_metres_back_where_they_came_from():
    bbox = [-66.2, 18.0, -66.0, 18.2]
    mx, my = 105_800.0, 110_670.0
    p = place(bbox, mx, my)
    t = p["transform"]

    def world(x: float, y: float) -> list[float]:
        return [t[i] * x + t[4 + i] * y + t[12 + i] for i in range(3)]

    assert math.dist(world(0.1 * mx, 0.1 * my), ecef(-66.1, 18.1)) < 1e-6
    corner = math.dist(world(0.2 * mx, 0.2 * my), ecef(-66.0, 18.2))
    assert 5 < corner <= p["flat_plane_error_m"] + 0.01 < 60
    assert p["geoid_offset"] == "not_applied"


def test_tiles_hold_the_same_gltf_inside_their_box(tmp_path):
    res = render(SNAP, "3d", cfg("3d"), tmp_path, ["3dtiles"])
    path, _ = res.output("3dtiles")
    with zipfile.ZipFile(path) as z:
        tileset = json.loads(z.read("tileset.json"))
        assert z.read("scene.gltf") == res.artifact.read_bytes()
    root = tileset["root"]
    assert (
        tileset["asset"]["version"] == "1.1" and root["content"]["uri"] == "scene.gltf"
    )
    gltf = json.loads(res.artifact.read_text())
    assert root["transform"] == gltf["asset"]["extras"]["placement"]["transform"]
    box = root["boundingVolume"]["box"]
    spans = [
        gltf["accessors"][m["primitives"][0]["attributes"]["POSITION"]]
        for m in gltf["meshes"]
    ]
    # glTF is y-up and tiles are z-up: x stays, north is -z, up is y; the box fits exactly
    for centre, half, axis, sign in ((0, 3, 0, 1), (1, 7, 2, -1), (2, 11, 1, 1)):
        ends = [sign * a[k][axis] for a in spans for k in ("min", "max")]
        assert box[centre] - box[half] == pytest.approx(min(ends), abs=1e-6)
        assert box[centre] + box[half] == pytest.approx(max(ends), abs=1e-6)


def test_a_scene_too_wide_for_a_flat_tile_is_refused(tmp_path):
    res = render(SNAP, "3d", cfg("3d"), tmp_path)
    doc = json.loads(res.artifact.read_text())
    doc["asset"]["extras"]["placement"]["flat_plane_error_m"] = 51
    with pytest.raises(ValueError, match="too wide"):
        exports.tiles_zip(json.dumps(doc).encode())


def test_terrain_has_unit_normals_and_lines_are_coloured_by_evidence(tmp_path):
    doc = json.loads(render(SNAP, "3d", cfg("3d"), tmp_path).artifact.read_text())
    blob = base64.b64decode(doc["buffers"][0]["uri"].split(",")[1])

    def vectors(accessor: int) -> np.ndarray:
        a = doc["accessors"][accessor]
        off = doc["bufferViews"][a["bufferView"]]["byteOffset"]
        return np.frombuffer(blob, "<f4", a["count"] * 3, off).reshape(-1, 3)

    terrain = doc["meshes"][0]["primitives"][0]
    normals = vectors(terrain["attributes"]["NORMAL"])
    assert np.allclose(np.linalg.norm(normals, axis=1), 1, atol=1e-6)
    assert (normals[:, 1] > 0).all()  # up is +y
    assert all(
        "NORMAL" not in m["primitives"][0]["attributes"] for m in doc["meshes"][1:]
    )


def test_normals_lean_downhill():
    # ground rising to the east: the normal points up and west
    verts = [(0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (1.0, 1.0, 0.0)]
    x, y, z = _normals(verts, [0, 1, 2])[0]
    assert (x, y, z) == pytest.approx((-(0.5**0.5), 0.5**0.5, 0))


def test_colours_are_linear_and_inferred_streams_differ_from_observed(tmp_path):
    assert _rgb("#ffffff") == [1, 1, 1, 1]
    assert _rgb("#808080")[0] == pytest.approx(0.21586, abs=1e-5)
    snap = tmp_path / "s"
    shutil.copytree(SNAP, snap)
    path = next(
        p
        for p in (snap / "layers").iterdir()
        if json.loads(p.read_text()).get("kind") == "hydro_network"
    )
    layer = json.loads(path.read_text())
    layer["features"][0]["properties"]["evidence"] = "observed"
    layer["features"][1]["properties"]["evidence"] = "inferred"
    path.write_text(json.dumps(layer))
    m = json.loads((snap / "snapshot.json").read_text())
    keep = ("snapshot_id", "version", "crs", "vertical_datum", "extent")
    freeze_snapshot(snap, **{k: m[k] for k in keep})
    doc = json.loads(render(snap, "3d", cfg("3d"), tmp_path / "o").artifact.read_text())
    colour = {
        mesh["name"]: doc["materials"][mesh["primitives"][0]["material"]][
            "pbrMetallicRoughness"
        ]["baseColorFactor"]
        for mesh in doc["meshes"]
    }
    assert colour["hydro_network:observed"] == _rgb("#1f78b4")
    assert colour["hydro_network:inferred"] == _rgb("#c77700")


# --- GeoTIFF ----------------------------------------------------------------------------


def test_terrain_geotiff_has_the_snapshot_values_at_their_places(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    dem = load_snapshot(SNAP).layer("raster_dem")
    w, s, e, n = dem["bbox"]
    dlon, dlat = (e - w) / (dem["ncols"] - 1), (n - s) / (dem["nrows"] - 1)
    window = [w + 2 * dlon, s + dlat, e - dlon, n - 3 * dlat]
    path = tmp_path / "t.tif"
    path.write_bytes(exports.terrain_geotiff(dem, window, {"VERTICAL_DATUM": "NAVD88"}))
    with rasterio.open(path) as tif:
        assert tif.crs.to_epsg() == 4326 and tif.tags()["VERTICAL_DATUM"] == "NAVD88"
        assert tif.shape == (dem["nrows"] - 4, dem["ncols"] - 3)
        band = tif.read(1)
        for r in range(3, dem["nrows"] - 1):
            for c in range(2, dem["ncols"] - 1):
                row, col = tif.index(w + dlon * c, n - dlat * r)
                assert band[row, col] == pytest.approx(dem["values"][r][c], abs=1e-3)


def test_terrain_geotiff_marks_missing_cells(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    dem = {"bbox": [0, 0, 1, 1], "nrows": 2, "ncols": 2, "values": [[1, None], [3, 4]]}
    (tmp_path / "t.tif").write_bytes(exports.terrain_geotiff(dem, dem["bbox"], {}))
    with rasterio.open(tmp_path / "t.tif") as tif:
        assert tif.read(1, masked=True).mask.tolist() == [[False, True], [False, False]]


def test_map_geotiff_puts_each_well_on_its_coordinates(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    res = render(SNAP, "xy", {"layers": ["wells"]}, tmp_path, ["geotiff"])
    wells = load_snapshot(SNAP).layer("wells")["features"]
    with rasterio.open(res.output("geotiff")[0]) as tif:
        assert tif.bounds == pytest.approx(res.receipt["reference_frame"]["extent"])
        img = tif.read()
        found = 0
        for well in wells:
            row, col = tif.index(*well["geometry"]["coordinates"])
            found += tuple(int(v) for v in img[:, row, col]) == (253, 174, 107)
    assert wells and found == len(wells)


# --- receipt, repeatability, FAIL -------------------------------------------------------


@pytest.mark.parametrize("view", ["xy", "section", "3d"])
def test_every_format_is_repeatable_and_recorded(tmp_path, view):
    if view == "xy":
        pytest.importorskip("rasterio")
    formats = list(exports.FORMATS[view])
    a = render(SNAP, view, cfg(view), tmp_path / "a", formats)
    b = render(SNAP, view, cfg(view), tmp_path / "b", formats)
    assert a.receipt == b.receipt
    assert [o["format"] for o in a.receipt["outputs"]] == formats
    schema = json.loads((ROOT / "schemas" / "viz_receipt_v1.schema.json").read_text())
    jsonschema.validate(a.receipt, schema)
    for fmt in formats:
        path, _ = a.output(fmt)
        assert verify_artifact(path, a.receipt_path)
        assert path.read_bytes() == b.output(fmt)[0].read_bytes()
    export_publication(a, tmp_path / "pub")
    assert len(list((tmp_path / "pub").iterdir())) == 2 + len(formats)
    path.write_bytes(path.read_bytes() + b"x")
    assert not verify_artifact(path, a.receipt_path)
    with pytest.raises(PublicationBlocked, match="no longer matches"):
        export_publication(a, tmp_path / "pub2")
    assert not (tmp_path / "pub2").exists()


def test_a_failed_render_gets_a_watermarked_png_and_no_data_format(tmp_path):
    bad = failing_snapshot(tmp_path)
    res = render(bad, "xy", {}, tmp_path / "xy", list(exports.FORMATS["xy"]))
    assert res.status == "FAIL"
    assert [o["format"] for o in res.receipt["outputs"]] == ["png"]
    assert "geotiff not written: validation FAIL" in res.receipt["processing_steps"]
    img = np.asarray(Image.open(res.output("png")[0]).convert("RGB")).astype(int)
    red = (img[..., 0] > 180) & (img[..., 1] < 90) & (img[..., 2] < 90)
    assert red.sum() > 500  # the banner
    with pytest.raises(PublicationBlocked):
        validated_publication_bytes(res, "png")
    assert render(bad, "3d", {}, tmp_path / "3d", ["3dtiles"]).receipt["outputs"] == []


def test_a_format_the_view_does_not_have_is_refused_before_anything_is_written(
    tmp_path,
):
    with pytest.raises(ValueError, match="not available for view section"):
        render(SNAP, "section", cfg("section"), tmp_path / "o", ["geotiff"])
    assert not (tmp_path / "o").exists()


def test_text_in_the_map_group_is_cut_at_the_map_edge_in_the_png():
    def ink_right_of_the_map(clipped: bool) -> bool:
        svg = Svg(200, 100)
        if clipped:
            svg.open_clip(0, 0, 100, 100)
        svg.text(80, 50, "a long well label", size=12)
        if clipped:
            svg.close_clip()
        return bool((pixels(svg)[:, 100 * SCALE + 2 :] < 250).any())

    assert ink_right_of_the_map(clipped=False)
    assert not ink_right_of_the_map(clipped=True)


def test_a_map_between_terrain_nodes_is_drawn_without_the_terrain_file(tmp_path):
    config = {**cfg("xy"), "extent": [-66.195, 18.005, -66.19, 18.01]}
    res = render(SNAP, "xy", config, tmp_path, ["png", "geotiff", "terrain_geotiff"])
    assert res.status == "PASS"
    assert [o["format"] for o in res.receipt["outputs"]] == ["png", "geotiff"]
    steps = " ".join(res.receipt["processing_steps"])
    assert "terrain_geotiff not written: no terrain node inside the map" in steps


def test_a_scene_too_wide_for_a_tile_is_still_returned(tmp_path, monkeypatch):
    monkeypatch.setattr(exports, "MAX_FLAT_ERROR_M", -1.0)
    res = render(SNAP, "3d", cfg("3d"), tmp_path, ["3dtiles"])
    assert (res.status, res.receipt["outputs"]) == ("PASS", [])
    assert "3dtiles not written: scene is too wide" in " ".join(
        res.receipt["processing_steps"]
    )


def test_a_drawing_error_still_stops_the_render(tmp_path, monkeypatch):
    def broken(*_args):
        raise ValueError("SVG <x> not supported in PNG")

    monkeypatch.setattr(exports, "svg_to_png", broken)
    with pytest.raises(ValueError, match="not supported"):
        render(SNAP, "xy", cfg("xy"), tmp_path, ["png"])
    assert not list(tmp_path.iterdir())
