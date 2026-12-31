"""Landforms on made-up ground and a made-up map, and the committed recipes. No network."""

from __future__ import annotations

import copy
import json

import numpy as np
import pytest

from model_builder import land
from model_builder.__main__ import LAND_RECIPES, LARGEST, SITES, main
from model_builder.measure import Points, metres_per_degree
from model_builder.recipe import RecipeError

OLD, YOUNG, COVER = (200, 60, 60), (60, 160, 60), (250, 250, 120)
WEST, SOUTH = -66.3, 18.16
EX, NY = metres_per_degree(SOUTH)
BOUNDS = [WEST, SOUTH, WEST + 1000 / EX, SOUTH + 800 / NY]


def raw() -> dict:
    words = {"rock": "r", "age": "a", "color": "#112233", "certainty": "documented", "description": "d", "sources": ["s"]}
    return {
        "schema": "land_recipe_v1", "id": "valley", "bounds": BOUNDS, "spacingM": 20, "floorM": 0, "groundNote": "Made up", "groundSources": ["s"],
        "map": {"url": "https://example.org/map.pdf", "bounds": BOUNDS, "corners": [[0, 0], [1000, 0], [0, 800], [1000, 800]], "shiftM": [0, 0],
                "colours": [{"rgb": list(YOUNG), "layer": "young"}, {"rgb": list(OLD), "layer": "old"}, {"rgb": list(COVER), "layer": None}]},
        "layers": [{"id": "young", "name": "Young", "dip": 0.5, **words}, {"id": "old", "name": "Old", **words}],
        "rivers": [{"structure": "river", "from": [BOUNDS[0], (BOUNDS[1] + BOUNDS[3]) / 2], "to": [BOUNDS[2], (BOUNDS[1] + BOUNDS[3]) / 2]}],
    }


@pytest.fixture
def valley():
    """A valley running east, 100 m deep and 400 m across, with a 40 m waterfall; old rock and river gravel on its floor."""
    recipe = land.check(raw())
    x, y = np.meshgrid(np.linspace(0, 1000, recipe.columns), np.linspace(-400, 400, recipe.rows))
    ground = 200 + np.minimum(np.abs(y) / 2, 100) - np.where(x > 500, 40, 0) * (np.abs(y) < 150)
    pixels = np.full((801, 1001, 3), YOUNG, np.uint8)
    pixels[300:501] = OLD
    pixels[390:411] = COVER
    pixels[:, ::25] = 0  # contour lines
    return recipe, ground, pixels


def test_the_map_is_read_through_ink_and_cover(valley):
    recipe, _, pixels = valley
    units = land.surface_units(recipe, pixels)
    middle = recipe.rows // 2
    assert (units[middle] == 1).all() and (units[:10] == 0).all() and (units[-10:] == 0).all()


def test_the_shift_moves_the_map_east_and_north(valley):
    _, _, pixels = valley
    recipe = land.check({**raw(), "bounds": [BOUNDS[0] + 200 / EX, BOUNDS[1] + 200 / NY, BOUNDS[2] - 200 / EX, BOUNDS[3] - 200 / NY], "rivers": []})
    still = land.surface_units(recipe, pixels)
    recipe.raw["map"]["shiftM"] = [0, 100]
    moved = land.surface_units(recipe, pixels)
    assert (moved[5:] == still[:-5]).all()


def test_a_layer_ends_at_its_mapped_edge_and_dips_away_from_it(valley):
    recipe, ground, pixels = valley
    block = land.block(recipe, ground, pixels)
    shape = (recipe.rows, recipe.columns)
    top, bottom = np.array(block["groundM"]).reshape(shape), np.array(block["layers"][0]["baseM"]).reshape(shape)
    assert (bottom <= top).all() and (bottom >= 0).all()
    assert (bottom == top)[recipe.rows // 2].all()
    column = bottom[:, 5]
    assert np.diff(column[:12]) == pytest.approx(10, abs=0.2)  # 0.5 down per metre, 20 m apart
    assert "baseM" not in block["layers"][1]


def test_the_same_input_gives_the_same_text(valley):
    texts = {land.dump(land.block(*valley), valley[0].columns, valley[0].rows) for _ in range(2)}
    assert len(texts) == 1


def test_a_river_falls_over_a_waterfall_and_does_not_climb_on_smooth_ground(valley):
    recipe, ground, _ = valley
    path = np.array(land.river_path(ground, recipe.bounds, recipe.raw["rivers"][0]["from"], recipe.raw["rivers"][0]["to"]))
    assert (np.diff(path[:, 2]) <= 0).all()
    assert path[0, 2] - path[-1, 2] == pytest.approx(40)
    assert np.abs((path[:, 1] - SOUTH) * NY - 400).max() < 25


def test_a_cut_gives_the_depth_and_width(valley):
    recipe, ground, pixels = valley
    block = land.block(recipe, ground, pixels)
    found = land.cut(block, recipe.bounds, "north-south", 0.25)
    assert found["depth_m"] == 100 and found["width_m"] == pytest.approx(400, abs=1)
    assert land.cut(block, recipe.bounds, "north-south", 0.75)["depth_m"] == 140


def test_the_comparison_finds_a_known_error(valley):
    recipe, ground, pixels = valley
    block = land.block(recipe, ground, pixels)
    x, y = (a.ravel() for a in np.meshgrid(np.arange(-90, 91, 6.0), np.arange(-300, 301, 6.0)))
    lon, lat = WEST + 200 / EX, SOUTH + 400 / NY
    z = 200 + np.minimum(np.abs(y) / 2, 100) - 3
    points = Points(lon, lat, np.stack([x, y, z], 1), np.full(len(x), 2), np.ones(len(x), bool))
    found = land.compare(block, recipe.bounds, points)
    assert found["slopes"]["typical_error_m"] == pytest.approx(3, abs=0.05)
    assert found["drawn_too_high_by_m"] == pytest.approx(3, abs=0.1)


@pytest.mark.parametrize(("change", "reason"), [
    (lambda r: r.update(schema="x"), "schema"),
    (lambda r: r.pop("map"), '"map" is missing'),
    (lambda r: r.update(bounds=[-66, 18.2, -66.1, 18.1]), "west, south, east, north"),
    (lambda r: r.update(bounds=[-3.1, 40.1, -3.0, 40.2]), "outside Puerto Rico"),
    (lambda r: r.update(spacingM=1), "larger spacingM"),
    (lambda r: r["layers"][0].pop("sources"), "needs sources"),
    (lambda r: r["layers"][0].pop("dip"), "needs a dip"),
    (lambda r: r["layers"][1].update(dip=0.2), "takes no dip"),
    (lambda r: r["map"].update(url="file:///etc/passwd"), "https://"),
    (lambda r: r["map"].update(shiftM=[500, 0]), "off the geologic map"),
    (lambda r: r["map"]["colours"][0].update(layer="nope"), 'unknown layer "nope"'),
    (lambda r: r["map"]["colours"].pop(1), 'no map colour leads to layer "old"'),
    (lambda r: r["rivers"][0].update(to=[0, 0]), "each river needs"),
])
def test_bad_recipes_are_refused_with_the_reason(change, reason):
    bad = copy.deepcopy(raw())
    change(bad)
    with pytest.raises(RecipeError, match=reason):
        land.check(bad)


def answer(monkeypatch, stretch: float) -> None:
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_bounds

    def served(url: str) -> bytes:
        w, s, e, n = map(float, url.split("bbox=")[1].split("&")[0].split(","))
        columns, rows = map(int, url.split("&size=")[1].split("&")[0].split(","))
        with rasterio.MemoryFile() as memory:
            with memory.open(driver="GTiff", width=columns, height=rows, count=1, dtype="float32", crs="EPSG:4326",
                             transform=from_bounds(w, s - stretch, e, n + stretch, columns, rows)) as out:
                out.write(np.arange(rows * columns, dtype="float32").reshape(1, rows, columns))
            return memory.read()

    monkeypatch.setattr(land, "download", served)


def test_elevation_for_another_area_is_refused(monkeypatch):
    answer(monkeypatch, 0)
    assert land.fetch_ground(tuple(BOUNDS), 5, 4)[0].tolist() == [15, 16, 17, 18, 19]  # south row first
    answer(monkeypatch, 0.002)
    with pytest.raises(LookupError, match="another area"):
        land.fetch_ground(tuple(BOUNDS), 5, 4)


@pytest.mark.parametrize("path", sorted(LAND_RECIPES.glob("*.json")), ids=lambda p: p.stem)
def test_a_committed_landform_matches_its_recipe(path):
    recipe = land.load(path)
    target = SITES / f"{recipe.id}.json"
    site = json.loads(target.read_text(encoding="utf-8"))
    block = site["land"]
    assert (block["columns"], block["rows"]) == (recipe.columns, recipe.rows)
    assert len(block["groundM"]) == recipe.columns * recipe.rows
    assert site["bounds"] == list(recipe.bounds) and block["groundNote"] == recipe.raw["groundNote"]
    for built, asked in zip(block["layers"], recipe.raw["layers"], strict=True):
        assert {k: built[k] for k in land.LAYER_WORDS} == {k: asked[k] for k in land.LAYER_WORDS}
    # The rivers come from the committed ground, so they can be checked without the network.
    text = target.read_text(encoding="utf-8")
    assert land.dump(land.fill(recipe, site, block), recipe.columns, recipe.rows) == text
    assert len(text.encode()) <= LARGEST


def test_the_command_measures_a_cut_without_the_network(capsys):
    assert main(["land", "canon-san-cristobal", "--cut", "north-south", "0.427"]) == 0
    assert json.loads(capsys.readouterr().out)["depth_m"] > 150
    assert main(["land", "canon-san-cristobal", "--cut", "north-south", "2"]) == 1


@pytest.mark.parametrize("path", sorted(LAND_RECIPES.glob("*.json")), ids=lambda p: p.stem)
def test_committed_rivers_stay_above_the_drawn_ground_and_in_their_channel(path):
    recipe = land.load(path)
    site = json.loads((SITES / f"{recipe.id}.json").read_text(encoding="utf-8"))
    for structure in site["structures"]:
        river = np.array(structure["states"][0]["parts"][0]["paths"][0])
        ground = land.height_at(site["land"], recipe.bounds, river[:, 0], river[:, 1])
        assert (river[:, 2] > ground).all(), structure["id"]
        assert np.maximum(np.diff(river[:, 2]), 0).max() < 8, structure["id"]


def test_a_river_named_beside_its_channel_starts_and_ends_in_it(valley):
    recipe, ground, _ = valley
    west, south, east, north = recipe.bounds
    path = land.river_path(ground, recipe.bounds, [west, (south + north) / 2 + 50 / NY], [east, (south + north) / 2 - 50 / NY])
    assert path[0][2] == 201 and path[-1][2] == 161
