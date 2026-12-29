"""Measuring and comparing on made-up lidar, and the committed models against their recipes. No network."""

from __future__ import annotations

import json
import struct

import numpy as np
import pytest

from model_builder import gather, glb
from model_builder.__main__ import LARGEST, MODELS, RECIPES, main
from model_builder.compare import compare
from model_builder.measure import Points, measure, metres_per_degree
from model_builder.recipe import CERTAINTIES, build, load

LON, LAT = -66.5, 18.2
ALL = sorted(RECIPES.glob("*.json"))


def house(east=0.0, north=0.0, heading=0.0, ground=100.0) -> dict:
    ex, ny = metres_per_degree(LAT)
    return {
        "schema": "model_recipe_v1", "id": "house", "name": "House", "shows": "Made up",
        "place": {"lon": LON + east / ex, "lat": LAT + north / ny, "heading": heading, "ground": ground},
        "sources": [{"id": "s", "title": "Made up", "licence": "none"}],
        "materials": {"white": {"colour": "#ffffff"}},
        "parts": [
            {"id": "walls", "name": "Walls", "certainty": "sourced", "sources": ["s"], "material": "white",
             "pieces": [{"piece": "box", "from": [-10, -4, 0], "to": [10, 4, 4]}]},
            {"id": "roof", "name": "Roof", "certainty": "measured", "sources": ["s"], "material": "white",
             "pieces": [{"piece": "roof", "from": [-10, -4], "to": [10, 4], "kind": "gable", "eave": 4, "ridge": 7}]},
        ],
    }


@pytest.fixture(scope="module")
def lidar() -> Points:
    """A 20 by 8 m house, ridge east-west at 107 m, on level ground at 100 m; five points to the square metre."""
    dice = np.random.Generator(np.random.PCG64(4))
    xy = dice.uniform(-40, 40, (32000, 2))
    on = (np.abs(xy[:, 0]) < 10) & (np.abs(xy[:, 1]) < 4)
    z = np.where(on, 107 - 0.75 * np.abs(xy[:, 1]), 100) + dice.normal(0, 0.03, len(xy))
    return Points(LON, LAT, np.column_stack([xy, z]), np.where(on, 1, 2).astype(np.uint8), np.ones(len(xy), bool))


def test_a_building_is_measured(lidar):
    found = measure(lidar)
    assert found["ground_m"]["middle"] == pytest.approx(100, abs=0.1)
    assert found["roof_m"]["highest_point"] == pytest.approx(107, abs=0.15)
    assert (found["short_side_m"], found["long_side_m"]) == pytest.approx((8, 20), abs=0.6)
    assert found["long_side_bearing_deg"] == pytest.approx(90, abs=1)
    north, south = sorted(found["roof_faces"], key=lambda f: abs(f["falls_towards_deg"] - 180), reverse=True)
    assert (north["slope_deg"], south["slope_deg"]) == pytest.approx((36.9, 36.9), abs=1)
    assert south["falls_towards_deg"] == pytest.approx(180, abs=2)


def test_a_true_model_fits_the_lidar(lidar):
    result = compare(build(house()), lidar, fit=False)
    assert result["surface"]["typical_error_m"] < 0.05
    assert result["parts"]["roof"]["lidar_minus_model_m"] == pytest.approx(0, abs=0.03)
    assert result["outline"]["overlap"] > 0.85
    assert result["unchecked_parts"] == ["walls"]
    assert result["highest"] == {"lidar_m": pytest.approx(107, abs=0.15), "model_m": pytest.approx(107, abs=0.1)}


def test_a_misplaced_model_is_found_and_put_right(lidar):
    wrong = house(east=5.0, north=-3.0, heading=6.0, ground=101.5)
    best = compare(build(wrong), lidar)["best_position"]
    ex, ny = metres_per_degree(LAT)
    assert (best["lon"] - LON) * ex == pytest.approx(0, abs=0.3)
    assert (best["lat"] - LAT) * ny == pytest.approx(0, abs=0.3)
    assert (best["heading"] + 180) % 360 - 180 == pytest.approx(0, abs=1)
    assert best["ground"] == pytest.approx(100, abs=0.1)


def test_a_wrong_height_is_reported_not_hidden(lidar):
    tall = house()
    tall["parts"][1]["pieces"][0].update(eave=6, ridge=9)
    assert compare(build(tall), lidar, fit=False)["parts"]["roof"]["lidar_minus_model_m"] == pytest.approx(-2, abs=0.05)


def test_too_few_points_is_an_error(lidar):
    few = Points(LON, LAT, lidar.xyz[:20], lidar.kind[:20], lidar.single[:20])
    with pytest.raises(LookupError, match="too few"):
        compare(build(house()), few)


def read(data: bytes) -> tuple[dict, bytes]:
    magic, version, size = struct.unpack_from("<4sII", data)
    assert (magic, version, size) == (b"glTF", 2, len(data))
    length = struct.unpack_from("<I", data, 12)[0]
    return json.loads(data[20:20 + length]), data[28 + length:]


def test_the_file_keeps_sizes_names_and_how_each_part_is_known():
    model = build(house())
    data = glb.write(model)
    again = glb.write(build(house()))
    assert data == again
    gltf, blob = read(data)
    assert [n["name"] for n in gltf["nodes"]] == ["walls", "roof"]
    assert gltf["nodes"][1]["extras"]["certainty"] == "measured"
    assert gltf["asset"]["extras"]["place"]["ground"] == 100.0
    spans = []
    for node in gltf["nodes"]:
        held = gltf["meshes"][node["mesh"]]["primitives"][0]["attributes"]
        spot = gltf["accessors"][held["POSITION"]]
        spans.append([np.array(spot[k]) * node["scale"] + node["translation"] for k in ("min", "max")])
        known = gltf["accessors"][held["_CERTAINTY"]]
        view = gltf["bufferViews"][known["bufferView"]]
        assert known["count"] * view["byteStride"] <= view["byteLength"]
        assert CERTAINTIES[blob[view["byteOffset"]]] == node["extras"]["certainty"]
    # y is up, and the recipe's y runs to minus z.
    assert np.array(spans[0]) == pytest.approx(np.array([[-10, 0, -4], [10, 4, 4]]), abs=0.002)
    assert spans[1][1][1] == pytest.approx(7, abs=0.002)


@pytest.mark.parametrize("path", ALL, ids=lambda p: p.stem)
def test_a_committed_model_matches_its_recipe(path):
    model = load(path)
    assert model.id == path.stem
    data = glb.write(model)
    assert len(data) <= LARGEST
    assert (MODELS / f"{model.id}.glb").read_bytes() == data, "run: python -m model_builder build"
    assert (MODELS / f"{model.id}.json").read_bytes() == glb.summary(model), "run: python -m model_builder build"


def test_the_summary_says_where_a_turned_model_reaches():
    ex, ny = metres_per_degree(LAT)
    found = json.loads(glb.summary(build(house(heading=90))))
    west, south, east, north = found["bounds"]
    assert ((east - west) * ex, (north - south) * ny) == pytest.approx((8, 20), abs=0.3)
    assert found["lowestM"] == 0
    assert [(p["id"], p["certainty"]) for p in found["parts"]] == [("walls", "sourced"), ("roof", "measured")]


def test_every_committed_model_has_a_recipe():
    for kind in ("glb", "json"):
        assert {p.stem for p in MODELS.glob(f"*.{kind}")} == {p.stem for p in ALL}


def test_the_schema_file_is_up_to_date():
    assert main(["schema", "--check"]) == 0


def test_a_refused_recipe_says_why(tmp_path, capsys):
    raw = house()
    raw["parts"][0]["sources"] = []
    (tmp_path / "x.json").write_text(json.dumps(raw))
    assert main(["build", str(tmp_path / "x.json")]) == 1
    assert "at least one source" in capsys.readouterr().err


def test_pieces_are_listed(capsys):
    assert main(["pieces"]) == 0
    assert "girder" in capsys.readouterr().out
    assert main(["pieces", "wall"]) == 0
    assert "sill" in capsys.readouterr().out
    assert main(["pieces", "spire"]) == 1


def test_archive_search_picks_the_clearest_picture_and_survives_a_bad_one(tmp_path, monkeypatch):
    def fake(url, params=None, tries=3):
        if "collections" in url:
            return json.dumps({"results": [{"url": "https://www.loc.gov/item/pr1/", "title": "Church"}]}).encode()
        if url.endswith("/item/pr1/"):
            files = [{"mimetype": "image/jpeg", "url": f"https://x/{n}.jpg", "width": w} for n, w in (("small", 90), ("big", 900))]
            return json.dumps({"item": {}, "resources": [
                {"caption": "Drawings", "files": [files]},
                {"caption": "Photos", "files": [[{"mimetype": "image/jpeg", "url": "https://x/bad.jpg", "width": 5}]]}]}).encode()
        if "bad" in url:
            raise OSError("cut short")
        return b"picture"

    monkeypatch.setattr(gather, "get", fake)
    drawing, photo = gather.library("church", tmp_path)[0]["files"]
    assert drawing["kind"] == "drawing" and (tmp_path / drawing["file"]).name.endswith("big.jpg")
    assert photo["problem"] == "cut short"
