"""The 3D model builder: every piece is a true-size closed solid, and a bad recipe is refused with a reason."""

from __future__ import annotations

import copy
import math

import numpy as np
import pytest

from model_builder.geometry import corner_normals, open_edges, volume
from model_builder.pieces import PIECES
from model_builder.recipe import RecipeError, build, length

SOLIDS = {
    "box": ({"from": [0, 0, 0], "to": [2, 3, 4]}, 24, (2, 3, 4)),
    "slab": ({"outline": [[0, 0], [4, 0], [4, 4], [0, 4]], "base": 1, "top": 3, "holes": [[[1, 1], [2, 1], [2, 2], [1, 2]]]}, 30, (4, 4, 2)),
    # A frustum: h/3 (A1 + A2 + sqrt(A1 A2)).
    "slab batter": ({"outline": [[0, 4], [4, 4], [4, 0], [0, 0]], "base": 0, "top": 3, "batter": 1}, 28, (4, 4, 3)),
    "extrude": ({"from": [1, 1, 0], "outline": [[0, 0], [2, 0], [1, 2]], "thickness": 0.5, "direction": 90}, 1, (0.5, 2, 2)),
    "turned": ({"at": [5, 5, 0], "profile": [[1, 0], [1, 2]], "segments": 64}, 2 * 32 * math.sin(math.pi / 32), (2, 2, 2)),
    "turned part": ({"at": [0, 0, 0], "profile": [[1, 0], [1, 2]], "segments": 64, "sweep": [0, 90]}, 16 * math.sin(math.pi / 32), (1, 1, 2)),
    # Two frustums, one taken from the other; 64 sides.
    "turned ring": ({"at": [0, 0, 0], "profile": [[3, 0], [4, 0], [4, 2], [3, 2]], "hollow": True, "segments": 64},
                    (16 - 9) * 2 * 32 * math.sin(math.pi / 32), (8, 8, 2)),
    "dome": ({"at": [0, 0, 0], "radius": 3, "rise": 3, "segments": 64}, None, (6, 6, 3)),
    "dome shell": ({"at": [0, 0, 0], "radius": 10, "rise": 4, "thickness": 0.2}, None, (20, 20, 4)),
    "dome tall": ({"at": [0, 0, 0], "radius": 2, "rise": 3, "thickness": 0.2}, None, (4, 4, 3)),
    "dome dish": ({"at": [0, 0, 9], "radius": 10, "rise": 4, "thickness": 0.2, "open": "up"}, None, (20, 20, 4)),
    "wall": ({"from": [0, 0], "to": [10, 0], "thickness": 0.5, "base": 0, "top": 4,
              "openings": [{"at": 3, "sill": 1, "width": 1, "height": 2}, {"at": 7, "sill": 0, "width": 2, "height": 3}]}, 16, (10, 0.5, 4)),
    "wall gable": ({"from": [0, 0], "to": [0, 10], "thickness": 0.5, "base": 0, "top": [[0, 4], [5, 6], [10, 4]]}, 25, (0.5, 10, 6)),
    "battlement": ({"from": [0, 0], "to": [10, 0], "base": 3, "height": 1, "thickness": 0.5, "merlon": 1, "gap": 0.8}, None, (10, 0.5, 1)),
    "column": ({"at": [0, 0, 1], "height": 4, "radius": 0.3}, None, (0.81, 0.81, 4)),
    "column square": ({"at": [0, 0, 1], "height": 4, "radius": 0.3, "shape": "square"}, None, (0.84, 0.84, 4)),
    "moulding": ({"path": [[0, 0], [4, 0], [4, 4], [0, 4]], "closed": True, "base": 2, "profile": [[0, 0], [0.5, 0], [0.5, 0.2], [0, 0.2]]}, 1.8, (5, 5, 0.2)),
    "moulding open": ({"path": [[0, 0], [4, 0], [4, 4]], "base": 2, "profile": [[0, 0], [0.5, 0], [0.5, 0.2], [0, 0.2]]}, 0.85, (4.5, 4.5, 0.2)),
    "stairs": ({"at": [0, 0, 0], "width": 4, "steps": 4, "rise": 2, "run": 4, "right": 1}, None, (5, 4, 2)),
    "roof gable": ({"from": [0, 0], "to": [10, 6], "kind": "gable", "eave": 3, "ridge": 5, "thickness": 0.2}, 12, (10, 6, 2.2)),
    "roof gable y": ({"from": [0, 0], "to": [6, 10], "kind": "gable", "along": "y", "eave": 3, "ridge": 5, "thickness": 0.2}, 12, (6, 10, 2.2)),
    "roof hip": ({"from": [0, 0], "to": [10, 6], "kind": "hip", "eave": 3, "ridge": 5, "overhang": 0.6, "thickness": 0.2}, 11.2 * 7.2 * 0.2, (11.2, 7.2, 2.6)),
    "roof pyramid": ({"from": [0, 0], "to": [6, 6], "kind": "hip", "eave": 3, "ridge": 5, "thickness": 0.2}, 7.2, (6, 6, 2.2)),
    "roof shed": ({"from": [0, 0], "to": [10, 6], "kind": "shed", "low": "x1", "eave": 3, "ridge": 5, "thickness": 0.2}, 12, (10, 6, 2.2)),
    "roof barrel": ({"from": [0, 0], "to": [10, 6], "kind": "barrel", "eave": 3, "ridge": 6, "thickness": 0.2}, 12, (10, 6, 3.2)),
    "beam": ({"points": [[0, 0, 0], [0, 0, 5]], "width": 0.2}, 0.2, (0.2, 0.2, 5)),
    "beam round": ({"points": [[0, 0, 0], [3, 0, 4], [6, 0, 4]], "radius": 0.2}, None, None),
    "cable": ({"from": [0, 0, 5], "to": [10, 0, 5], "radius": 0.05, "sag": 1}, None, None),
    "truss": ({"from": [0, 0, 0], "to": [0, 0, 20], "width": 3, "end_width": 1, "bays": 5, "chord": 0.2, "brace": 0.1}, None, None),
    "truss three": ({"from": [0, 0, 0], "to": [20, 0, 0], "width": 3, "bays": 5, "chord": 0.2, "brace": 0.1, "sides": 3, "pattern": "zigzag"}, None, None),
    "girder": ({"top": [[0, 0, 3], [12, 0, 3]], "bottom": [[0, 0, 1], [12, 0, 1]], "width": 2, "bays": 6, "chord": 0.2, "brace": 0.1},
               None, (12.1, 2.2, 2.2)),
    "girder arch": ({"top": [[0, 0, 3], [6, 0, 6], [12, 0, 3]], "bottom": [[0, 0, 1], [6, 0, 5], [12, 0, 1]], "bays": 6, "chord": 0.2, "brace": 0.1},
                    None, None),
    "girder ring": ({"top": [[5, 0, 3], [0, 5, 3], [-5, 0, 3], [0, -5, 3], [5, 0, 3]], "bottom": [[5, 0, 1], [0, 5, 1], [-5, 0, 1], [0, -5, 1], [5, 0, 1]],
                     "width": 1, "bays": 8, "chord": 0.2, "brace": 0.1, "bracing": "x"}, None, None),
}


def recipe(*pieces, **changes):
    raw = {
        "schema": "model_recipe_v1", "id": "test-house", "name": "Test house", "shows": "Made up",
        "place": {"lon": -66, "lat": 18, "heading": 0, "ground": 0},
        "sources": [{"id": "s", "title": "A survey", "licence": "public domain"}],
        "materials": {"white": {"colour": "#ffffff"}, "wood": {"colour": "#553311", "pattern": "planks"}},
        "parts": [{"id": "body", "name": "Body", "certainty": "sourced", "sources": ["s"], "material": "white", "pieces": list(pieces)}],
    }
    return {**raw, **changes}


BOX = {"piece": "box", "from": [0, 0, 0], "to": [1, 1, 1]}


def tris_of(name):
    fields, *_ = SOLIDS[name]
    return build(recipe({"piece": name.split()[0], **fields})).triangles()


def test_every_piece_is_covered():
    assert {name.split()[0] for name in SOLIDS} == set(PIECES)


@pytest.mark.parametrize("name", SOLIDS)
def test_piece_is_a_closed_solid_of_the_stated_size(name):
    tris = tris_of(name)
    assert open_edges(tris) == 0
    size, box = SOLIDS[name][1:]
    if size is None:
        assert volume(tris) > 0
    else:
        assert volume(tris) == pytest.approx(size, rel=2e-3)
    if box is not None:
        assert np.ptp(tris.reshape(-1, 3), axis=0) == pytest.approx(box, abs=2e-3)


def test_a_dome_holds_the_volume_of_half_a_ball():
    assert volume(tris_of("dome")) == pytest.approx(2 / 3 * math.pi * 27, rel=0.02)


@pytest.mark.parametrize(("head", "area"), [
    ("flat", 4), ("round", 2 * 1 + math.pi / 2), ("segmental", None), ("pointed", None)])
def test_an_opening_goes_right_through_the_wall(head, area):
    opening = {"at": 5, "sill": 1, "width": 2, "height": 2, "head": head}
    whole = {"piece": "wall", "from": [0, 0], "to": [10, 0], "thickness": 1, "base": 0, "top": 4}
    tris = build(recipe({**whole, "openings": [opening]})).triangles()
    assert open_edges(tris) == 0
    if area:
        assert 40 - volume(tris) == pytest.approx(area, rel=0.01)
    # A ray through the middle of the opening meets nothing.
    face = tris[np.abs(tris[..., 1]).max(1) < 1e-6][:, :, [0, 2]]
    a, b, c = face[:, 0], face[:, 1], face[:, 2]
    p = np.array([5.03, 2.1])
    cross = [(q[:, 0] - r[:, 0]) * (p[1] - r[:, 1]) - (q[:, 1] - r[:, 1]) * (p[0] - r[:, 0]) for r, q in ((a, b), (b, c), (c, a))]
    assert not np.any((np.sign(cross[0]) == np.sign(cross[1])) & (np.sign(cross[1]) == np.sign(cross[2])))


def test_the_outer_face_of_a_wall_is_on_the_right_of_its_direction():
    tris = build(recipe({"piece": "wall", "from": [0, 0], "to": [10, 0], "thickness": 1, "base": 0, "top": 4})).triangles()
    assert tris[..., 1].min() == 0 and tris[..., 1].max() == 1


def test_door_leaves_and_frames_are_solids_of_their_own_material():
    model = build(recipe({"piece": "wall", "from": [0, 0], "to": [10, 0], "thickness": 1, "base": 0, "top": 4, "openings": [
        {"at": 5, "sill": 0, "width": 2, "height": 3, "head": "round", "fill": {"material": "wood"}, "frame": {"width": 0.3}}]}))
    wood, white = (model.parts[0].surfaces[m] for m in ("wood", "white"))
    assert open_edges(wood) == 0 and volume(wood) == pytest.approx((2 * 2 + math.pi / 2) * 0.06, rel=0.01)
    assert open_edges(white) == 0 and white[..., 1].min() == pytest.approx(-0.06)


def test_curves_are_smooth_and_corners_are_sharp():
    round_, square = tris_of("turned"), tris_of("box")
    sides = np.abs(round_[..., 2].min(1) - round_[..., 2].max(1)) > 1
    out = round_[sides] - [5, 5, 0]
    out[..., 2] = 0
    assert corner_normals(round_)[sides] == pytest.approx(out, abs=0.01)
    assert set(np.abs(corner_normals(square)).round(6).ravel()) == {0.0, 1.0}


@pytest.mark.parametrize(("text", "metres"), [
    (2, 2), ("1'", 0.3048), ("12'-5 1/2", 12.458333 * 0.3048), ("12'-5 1/2\"", 12.458333 * 0.3048), ("0'-9", 0.2286),
    ("7 1/2\"", 0.1905), ("16'-8 + 4'", 20.666667 * 0.3048), ("4' - 0'-6", 3.5 * 0.3048), ("-2'-6", -0.762)])
def test_lengths_in_metres_or_feet_and_inches(text, metres):
    assert length(text) == pytest.approx(metres, abs=1e-5)


@pytest.mark.parametrize("text", ["", "12", "about 3'", True, None, float("nan"), "3'-1/0"])
def test_a_length_that_is_not_one(text):
    with pytest.raises(ValueError):
        length(text)


def test_pieces_can_be_turned_moved_mirrored_and_repeated():
    def spans(**extra):
        tris = build(recipe({**BOX, **extra})).triangles().reshape(-1, 3)
        return volume(tris.reshape(-1, 3, 3)), [*tris.min(0), *tris.max(0)]
    assert spans(turn=90, move=[0, 0, 5]) == (pytest.approx(1), pytest.approx([-1, 0, 5, 0, 1, 6]))
    assert spans(mirror={"x": 3}) == (pytest.approx(2), pytest.approx([0, 0, 0, 6, 1, 1]))
    assert spans(mirror={"y": 3, "keep": False}) == (pytest.approx(1), pytest.approx([0, 5, 0, 1, 6, 1]))
    assert spans(repeat={"count": 3, "step": [2, 0, 0]}) == (pytest.approx(3), pytest.approx([0, 0, 0, 5, 1, 1]))
    assert spans(repeat={"count": 4, "around": [2, 2]}) == (pytest.approx(4), pytest.approx([0, 0, 0, 4, 4, 1]))


def test_a_component_is_drawn_wherever_it_is_used():
    raw = recipe({"piece": "use", "component": "pair", "repeat": {"count": 2, "step": [10, 0, 0]}},
                 components={"pair": [BOX, {**BOX, "move": [3, 0, 0], "material": "wood"}]})
    parts = build(raw).parts[0].surfaces
    assert volume(parts["white"]) == pytest.approx(2) and volume(parts["wood"]) == pytest.approx(2)


@pytest.mark.parametrize(("change", "reason"), [
    (lambda r: r.update(schema="x"), "schema must be"),
    (lambda r: r.update(extra=1), "unknown field 'extra'"),
    (lambda r: r["place"].pop("heading"), "needs 'heading'"),
    (lambda r: r["sources"][0].pop("licence"), "needs id, title and licence"),
    (lambda r: r["sources"].append({"id": "t", "title": "T", "licence": "x"}), "'t' is not used"),
    (lambda r: r["materials"]["white"].update(colour="white"), "colour must look like"),
    (lambda r: r["parts"][0].update(certainty="sure"), "certainty must be one of"),
    (lambda r: r["parts"][0].update(sources=[]), "needs at least one source"),
    (lambda r: r["parts"][0].update(certainty="guessed"), "needs a note"),
    (lambda r: r["parts"][0].update(sources=["nope"]), "unknown source 'nope'"),
    (lambda r: r["parts"].append(copy.deepcopy(r["parts"][0])), "needs its own id"),
    (lambda r: r["parts"][0]["pieces"].append({"piece": "spire"}), "piece 2: unknown piece 'spire'"),
    (lambda r: r["parts"][0]["pieces"].append({"piece": "box", "from": [0, 0, 0]}), "needs 'to'"),
    (lambda r: r["parts"][0]["pieces"].append({**BOX, "to": [1, 1, -1]}), "must be greater"),
    (lambda r: r["parts"][0]["pieces"].append({**BOX, "material": "gold"}), "unknown material 'gold'"),
    (lambda r: r["parts"][0]["pieces"].append({**BOX, "repeat": {"count": 2}}), "either step, or around"),
    (lambda r: r["parts"][0]["pieces"].append({"piece": "wall", "from": [0, 0], "to": [2, 0], "thickness": 1, "base": 0, "top": 2,
                                               "openings": [{"at": 1, "sill": 0, "width": 3, "height": 1}]}), "reaches outside the wall"),
    (lambda r: r["parts"][0]["pieces"].append({"piece": "slab", "outline": [[0, 0], [1, 1], [1, 0], [0, 1]], "base": 0, "top": 1}), "crosses itself"),
    (lambda r: r["parts"][0]["pieces"].append({"piece": "use", "component": "loop"}), "uses itself"),
    (lambda r: r["parts"][0]["pieces"].append({"piece": "truss", "from": [0, 0, 0], "to": [0, 0, 9], "width": 1, "bays": 400, "chord": 0.1,
                                               "brace": 0.1, "repeat": {"count": 9, "step": [2, 0, 0]}}), "the most is"),
])
def test_a_bad_recipe_is_refused_with_the_reason(change, reason):
    raw = recipe(BOX, components={"loop": [{"piece": "use", "component": "loop"}]})
    build(raw)
    change(raw)
    with pytest.raises(RecipeError, match=reason.replace("(", r"\(")):
        build(raw)


def test_every_problem_is_listed_at_once():
    raw = recipe({"piece": "spire"}, name="", id="Bad Id")
    with pytest.raises(RecipeError) as error:
        build(raw)
    assert len(error.value.problems) == 3
