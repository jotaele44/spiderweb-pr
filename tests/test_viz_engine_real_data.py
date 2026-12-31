"""Real-data path: 3DEP terrain, AguaYLuz hydrology, composing, and the gates they need.

Offline.  Every input is a tiny synthetic file written by the test itself.
"""

from __future__ import annotations

import json
import re
import struct
import zlib
from pathlib import Path

import pytest

from viz_engine import dem as demlib
from viz_engine.adapters import (
    AdapterError,
    AguaYLuzAquiferAdapter,
    AguaYLuzHydroAdapter,
)
from viz_engine.adapters.aguayluz_hydro import NHD_ACCURACY_M
from viz_engine.build import build_puerto_rico
from viz_engine.compose import ComposeError, compose
from viz_engine.engine import PublicationBlocked, export_publication, render
from viz_engine.png import grey_png
from viz_engine.snapshot import freeze_snapshot, load_snapshot

FIX = Path(__file__).parent / "fixtures" / "viz"
BBOX = [-66.10, 18.00, -66.00, 18.10]
HEAD = {"crs": "EPSG:4326", "source": {"authority": "synthetic"}}


def write_layer(root: Path, layer: dict) -> None:
    (root / "layers").mkdir(parents=True, exist_ok=True)
    (root / "layers" / f"{layer['kind']}.json").write_text(json.dumps(layer))


def freeze(root: Path, datum: str = "PRVD02", sid: str = "t") -> Path:
    freeze_snapshot(
        root,
        snapshot_id=sid,
        version="1",
        crs="EPSG:4326",
        vertical_datum=datum,
        extent=BBOX,
    )
    return root


def slope(n: int = 21, **kw) -> dict:
    """Ground falling 200 m from the north edge to the south edge."""
    return {
        **HEAD, "layer_id": "dem", "kind": "raster_dem", "vertical_datum": "PRVD02",
        "unit": "m", "bbox": BBOX, "nrows": n, "ncols": n, "nodata": -9999,
        "values": [[200.0 * (1 - r / (n - 1)) for _ in range(n)] for r in range(n)], **kw,
    }  # fmt: skip


def reach(fid: str, a: list, b: list, **props) -> dict:
    return {
        "id": fid,
        "geometry": {"type": "LineString", "coordinates": [a, b]},
        "properties": {
            "evidence": "observed", "from_node": str(a), "to_node": str(b),
            "flow_direction": "digitized_downstream", **props,
        },
    }  # fmt: skip


def network(features: list, **kw) -> dict:
    return {
        **HEAD, "layer_id": "net", "kind": "hydro_network", "vertical_datum": None,
        "features": features, **kw,
    }  # fmt: skip


def run(tmp_path: Path, *layers: dict, view: str = "xy", config: dict | None = None):
    for layer in layers:
        write_layer(tmp_path / "s", layer)
    return render(freeze(tmp_path / "s"), view, config or {}, tmp_path / "out")


def issues(res, code: str) -> list[dict]:
    return [i for i in res.receipt["validation"]["issues"] if i["code"] == code]


DOWN = reach("DOWN", [-66.05, 18.09], [-66.05, 18.02])
UP = reach("UP", [-66.03, 18.02], [-66.03, 18.09])


# --- PNG terrain ------------------------------------------------------------


def test_png_decodes_to_the_same_values_and_is_reproducible():
    rows = [[0, 128, None], [255, 1, 2]]
    data = grey_png(rows)
    assert data == grey_png(rows) and data[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", data[16:24]) == (3, 2)
    size = struct.unpack(">I", data[33:37])[0]
    raw = zlib.decompress(data[41 : 41 + size])
    assert raw == bytes([0, 0, 255, 128, 255, 0, 0, 0, 255, 255, 1, 255, 2, 255])


def test_terrain_is_one_embedded_image_and_missing_cells_stay_blank(tmp_path):
    dem = slope()
    dem["values"][0][0] = -9999
    text = run(tmp_path, dem).artifact.read_text()
    assert text.count("<image ") == 1 and "data:image/png;base64," in text


def test_terrain_over_the_cell_cap_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr("viz_engine.render_xy.MAX_TERRAIN_CELLS", 100)
    with pytest.raises(ValueError, match="bounded to 100 cells"):
        run(tmp_path, slope())


# --- drawing ----------------------------------------------------------------


def test_polygon_holes_are_drawn_as_holes(tmp_path):
    def square(d):
        x, y = -66.05, 18.05
        return [
            [x - d, y - d],
            [x + d, y - d],
            [x + d, y + d],
            [x - d, y + d],
            [x - d, y - d],
        ]

    lake = {
        **HEAD, "layer_id": "w", "kind": "waterbody", "vertical_datum": None,
        "features": [{"id": "LAKE", "properties": {"evidence": "observed"},
                      "geometry": {"type": "Polygon", "coordinates": [square(0.03), square(0.01)]}}],
    }  # fmt: skip
    text = run(tmp_path, slope(), lake).artifact.read_text()
    path = re.search(r'<path d="([^"]+)"[^>]*fill-rule="evenodd"', text)
    assert path and path.group(1).count("M") == 2


def test_features_outside_the_extent_are_neither_drawn_nor_listed(tmp_path):
    res = run(
        tmp_path, slope(), network([DOWN], network_scope="multi_basin"),
        config={"extent": [-66.02, 18.01, -66.01, 18.03]},
    )  # fmt: skip
    assert "DOWN" not in [f["id"] for f in res.receipt["features"]]
    assert any(
        "1 feature(s) entirely outside" in s for s in res.receipt["processing_steps"]
    )


def test_streams_are_draped_in_3d_by_evidence_class(tmp_path):
    unknown = reach("Q", [-66.07, 18.09], [-66.07, 18.02], evidence="unknown")
    res = run(
        tmp_path,
        slope(),
        network([DOWN, unknown], network_scope="multi_basin"),
        view="3d",
    )
    names = {m["name"] for m in json.loads(res.artifact.read_text())["meshes"]}
    assert {"hydro_network:observed", "hydro_network:unknown"} <= names
    assert {f["id"] for f in res.receipt["features"]} == {"DOWN", "Q"}


# --- flow direction ---------------------------------------------------------


def test_an_uphill_reach_fails_and_cannot_be_exported(tmp_path):
    res = run(tmp_path, slope(), network([DOWN, UP], network_scope="multi_basin"))
    assert [i["feature_ids"] for i in issues(res, "REVERSED_FLOW")] == [["UP"]]
    with pytest.raises(PublicationBlocked):
        export_publication(res, tmp_path / "pub")


def test_a_pipeline_may_run_uphill(tmp_path):
    pipe = reach("PIPE", [-66.03, 18.02], [-66.03, 18.09], pressurised=True)
    assert run(tmp_path, slope(), network([pipe])).status == "PASS"


def test_position_error_widens_the_possible_elevations(tmp_path):
    # rises about 2 m, but on a 1-in-55 slope its ends are only known to 100 m
    short = reach("S", [-66.03, 18.050], [-66.03, 18.051])
    assert issues(run(tmp_path / "a", slope(), network([short])), "REVERSED_FLOW")
    loose = network([short], horizontal_accuracy_m=100.0)
    assert not issues(run(tmp_path / "b", slope(), loose), "REVERSED_FLOW")


def test_recorded_full_resolution_ends_overrule_the_drawn_terrain(tmp_path):
    hidden = reach(
        "H", [-66.05, 18.09], [-66.05, 18.02], end_elevations_m=[[10, 12], [40, 41]]
    )
    found = issues(run(tmp_path / "a", slope(), network([hidden])), "REVERSED_FLOW")
    assert found and "28.0 m" in found[0]["message"]
    fine = reach(
        "F", [-66.03, 18.02], [-66.03, 18.09], end_elevations_m=[[40, 41], [10, 12]]
    )
    assert not issues(run(tmp_path / "b", slope(), network([fine])), "REVERSED_FLOW")


def test_elevation_range_is_none_without_terrain():
    assert demlib.elevation_range(slope(), -60.0, 18.05, 10) is None


# --- separate basins --------------------------------------------------------


def test_separate_networks_fail_unless_the_layer_covers_several_basins(tmp_path):
    other = reach("OTHER", [-66.08, 18.09], [-66.08, 18.02])
    strict = run(tmp_path / "a", slope(), network([DOWN, other]))
    assert issues(strict, "DISCONNECTED_SEGMENT")
    res = run(
        tmp_path / "b", slope(), network([DOWN, other], network_scope="multi_basin")
    )
    (note,) = issues(res, "FRAGMENTED_NETWORK")
    assert res.status == "PASS" and note["severity"] == "warning"
    assert note["feature_ids"] == ["DOWN", "OTHER"]


# --- well altitude ----------------------------------------------------------


def well(**props) -> dict:
    return {
        **HEAD, "layer_id": "wells", "kind": "wells", "vertical_datum": None,
        "features": [{"id": "W", "geometry": {"type": "Point", "coordinates": [-66.05, 18.05]},
                      "properties": {"evidence": "observed", "depth_ft": 10,
                                     "depth_reference": "below_land_surface", **props}}],
    }  # fmt: skip


@pytest.mark.parametrize(
    ("altitude_ft", "datum", "warned"),
    [
        (100 / 0.3048, "PRVD02", False),
        (900, "PRVD02", True),
        (100 / 0.3048, "NGVD29", True),
    ],
)
def test_published_altitude_is_compared_with_the_terrain(
    tmp_path, altitude_ft, datum, warned
):
    res = run(tmp_path, slope(), well(altitude_ft=altitude_ft, altitude_datum=datum))
    assert bool(issues(res, "WELL_ALTITUDE_DISAGREES")) is warned
    assert res.status == "PASS"  # a warning, never a silent correction


# --- composing --------------------------------------------------------------


def part(root: Path, *layers: dict, datum: str = "PRVD02") -> Path:
    for layer in layers:
        write_layer(root, layer)
    return freeze(root, datum)


def test_compose_keeps_every_layer_byte_for_byte(tmp_path):
    a = part(tmp_path / "a", slope())
    b = part(tmp_path / "b", network([DOWN]), datum="NOT_APPLICABLE")
    out = compose([a, b], tmp_path / "c", snapshot_id="c", version="1")
    pins = {
        e["layer_id"]: e["sha256"]
        for s in (a, b)
        for e in load_snapshot(s).manifest["layers"]
    }
    assert {e["layer_id"]: e["sha256"] for e in out["layers"]} == pins
    assert out["vertical_datum"] == "PRVD02" and out["extent"] == BBOX


def test_compose_refuses_to_guess(tmp_path):
    a = part(tmp_path / "a", slope())
    twin = part(tmp_path / "twin", slope(layer_id="dem2"))
    with pytest.raises(ComposeError, match="more than one part"):
        compose([a, twin], tmp_path / "x", snapshot_id="x", version="1")
    other = part(tmp_path / "o", network([DOWN]), datum="NAVD88")
    with pytest.raises(ComposeError, match="vertical datum"):
        compose([a, other], tmp_path / "y", snapshot_id="y", version="1")
    with pytest.raises(ComposeError, match="nothing"):
        compose([], tmp_path / "z", snapshot_id="z", version="1")


# --- AguaYLuz hydrology -----------------------------------------------------


@pytest.fixture
def aguayluz(tmp_path) -> Path:
    root = tmp_path / "aguayluz"
    streams = root / "data/geo/streams"
    streams.mkdir(parents=True)

    def f(fid, coords, **p):
        return {"type": "Feature", "geometry": {"type": "LineString", "coordinates": coords},
                "properties": {"id": fid, "name": None, **p}}  # fmt: skip

    rows = [
        f(
            "1",
            [[-66.05, 18.09], [-66.05, 18.05]],
            flow_type="stream/river",
            flowdir="with_digitized",
        ),
        f(
            "2",
            [[-66.05, 18.05], [-66.05, 18.02]],
            flow_type="stream/river",
            flowdir="uninitialized",
        ),
        f(
            "3",
            [[-66.0500001, 18.05], [-66.03, 18.04]],
            flow_type="underground conduit",
            flowdir="with_digitized",
        ),
        f(
            "4",
            [[-60.0, 18.05], [-60.0, 18.04]],
            flow_type="stream/river",
            flowdir="with_digitized",
        ),
    ]
    (streams / "21010004.geojson").write_text(json.dumps({"features": rows}))
    hydro = root / "data/hydro"
    hydro.mkdir()
    site = json.loads(
        (FIX / "adapters/aquifer_band_registry.jsonl").read_text().splitlines()[0]
    )
    (root / "data/aquifer_band_registry.jsonl").write_text(json.dumps(site) + "\n")
    (hydro / "claims_usgs_sites.jsonl").write_text(
        json.dumps({"_header": "aguayluz.hydro-claims/v1", "authority": "synthetic"}) + "\n"
        + json.dumps({"id": site["site_no"], "ll": [18.05, -66.05],
                      "a": {"well_constructed_depth": 144, "altitude": 100 / 0.3048,
                            "vertical_datum": "PRVD02"}}) + "\n"
    )  # fmt: skip
    return root


def reaches(tmp_path, root, **kw) -> dict:
    AguaYLuzHydroAdapter(root, bbox=BBOX, **kw).build(
        tmp_path / "h", snapshot_id="h", version="1"
    )
    layer = load_snapshot(tmp_path / "h").layer("hydro_network")
    return {f["id"]: f["properties"] for f in layer["features"]}


def test_direction_is_claimed_only_where_nhd_publishes_it(tmp_path, aguayluz):
    got = reaches(tmp_path, aguayluz)
    assert set(got) == {"NHD:1", "NHD:2", "NHD:3"}  # 4 lies outside the bbox
    assert got["NHD:1"]["flow_direction"] == "digitized_downstream"
    assert got["NHD:2"]["flow_direction"] == "unknown"


def test_schematic_reaches_are_not_observed(tmp_path, aguayluz):
    got = reaches(tmp_path, aguayluz)
    assert (got["NHD:1"]["evidence"], got["NHD:3"]["evidence"]) == (
        "observed",
        "inferred",
    )


def test_only_identical_end_points_share_a_node(tmp_path, aguayluz):
    got = reaches(tmp_path, aguayluz)
    assert got["NHD:1"]["to_node"] == got["NHD:2"]["from_node"]
    assert (
        got["NHD:3"]["from_node"] != got["NHD:1"]["to_node"]
    )  # 1 cm apart is still apart


def test_puerto_rico_accuracy_is_that_of_1_to_20000():
    assert NHD_ACCURACY_M == pytest.approx(20_000 / 50 * 0.0254, abs=0.05)


def test_end_elevations_are_recorded_for_directed_reaches_only(tmp_path, aguayluz):
    got = reaches(
        tmp_path, aguayluz, terrain=lambda bbox: (slope(), {"adapter": "synthetic"})
    )
    assert (
        got["NHD:1"]["end_elevations_m"][0][0] > got["NHD:1"]["end_elevations_m"][1][1]
    )
    assert "end_elevations_m" not in got["NHD:2"]


def test_wells_take_position_and_depth_from_the_site_inventory(tmp_path, aguayluz):
    registry = aguayluz / "data/aquifer_band_registry.jsonl"
    sites = aguayluz / "data/hydro/claims_usgs_sites.jsonl"
    AguaYLuzAquiferAdapter(registry, sites=sites).build(
        tmp_path / "w", snapshot_id="w", version="1"
    )
    (f,) = load_snapshot(tmp_path / "w").layer("wells")["features"]
    assert f["geometry"]["coordinates"] == [-66.05, 18.05]
    assert (
        f["properties"]["depth_ft"] == 144 and f["properties"]["evidence"] == "observed"
    )
    with pytest.raises(AdapterError, match="either"):
        AguaYLuzAquiferAdapter(registry, sites=sites, locations=sites)


# --- 3DEP terrain and the whole build ---------------------------------------


@pytest.fixture
def cache(tmp_path) -> Path:
    np = pytest.importorskip("numpy")
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin

    from viz_engine.adapters import base

    root = tmp_path / "cache"
    root.mkdir()
    rows = np.repeat(np.linspace(200, 0, 540, dtype="float32")[:, None], 540, axis=1)
    rows[0, 0] = -999999
    name = "USGS_1_n19w067.tif"
    with rasterio.open(
        root / name, "w", driver="GTiff", width=540, height=540, count=1, dtype="float32",
        crs="EPSG:4269", nodata=-999999,
        transform=from_origin(-66.125, 18.125, 1 / 3600, 1 / 3600),
    ) as dst:  # fmt: skip
        dst.write(rows, 1)
    (root / "manifest.json").write_text(json.dumps({
        "schema": "viz_dem_cache/v1",
        "tiles": {"n19w067": {**base.fingerprint(root / name), "url": "https://example.invalid"}},
    }))  # fmt: skip
    return root


def dem_layer(cache, out, bbox, factor=1):
    from viz_engine.adapters import Dem3depAdapter

    Dem3depAdapter(cache, bbox=bbox, factor=factor).build(
        out, snapshot_id="d", version="1"
    )
    return load_snapshot(out).layer("raster_dem")


def test_terrain_nodes_sit_on_source_pixel_centres(tmp_path, cache):
    dem = dem_layer(cache, tmp_path / "d", BBOX)
    assert dem["bbox"][0] == pytest.approx(-66.10 + 0.5 / 3600, abs=1e-7)
    assert dem["bbox"][3] == pytest.approx(18.10 - 0.5 / 3600, abs=1e-7)
    row = 90  # 0.025 degrees south of the tile's top edge
    assert dem["values"][0][0] == pytest.approx(200 * (1 - row / 539), abs=0.01)
    assert dem["vertical_datum"] == "PRVD02"
    assert "NAVD88" in dem["source"]["vertical_datum_statements"]["reason"]


def test_averaging_is_a_plain_block_mean_and_keeps_gaps(tmp_path, cache):
    tile = [-66.125, 17.975, -65.975, 18.125]
    fine = dem_layer(cache, tmp_path / "f", tile)["values"]
    coarse = dem_layer(cache, tmp_path / "c", tile, factor=6)
    assert (
        coarse["values"][0][0] == coarse["nodata"]
    )  # one missing cell voids its block
    block = [fine[r][c] for r in range(6, 12) for c in range(6)]
    assert coarse["values"][1][0] == pytest.approx(sum(block) / 36, abs=0.02)


def test_a_changed_tile_is_refused(tmp_path, cache):
    with (cache / "USGS_1_n19w067.tif").open("ab") as fh:
        fh.write(b"x")
    with pytest.raises(AdapterError, match="no longer matches"):
        dem_layer(cache, tmp_path / "d", BBOX)


def test_fetch_needs_an_explicit_acknowledgement(monkeypatch, capsys):
    from viz_engine.adapters import dem_3dep

    monkeypatch.setattr(dem_3dep, "fetch", lambda *a: pytest.fail("must not download"))
    assert dem_3dep.main([]) == 2
    assert "refusing" in capsys.readouterr().err


def build(root, cache, out, **kw):
    return build_puerto_rico(
        root, cache, out, bbox=BBOX, factor=6, snapshot_id="b", version="1", **kw
    )


def test_a_section_snapshot_holds_only_what_the_section_draws(
    tmp_path, aguayluz, cache
):
    build(aguayluz, cache, tmp_path / "s", include=["wells"])
    config = {"transect": [[-66.05, 18.08], [-66.05, 18.02]]}
    res = render(tmp_path / "s", "section", config, tmp_path / "out")
    assert res.status == "PASS" and res.receipt["publication_ready"]
    assert {i["kind"] for i in res.receipt["inputs"]["layers"]} == {
        "raster_dem",
        "wells",
    }


def test_the_whole_build_is_reproducible(tmp_path, aguayluz, cache):
    a, b = (build(aguayluz, cache, tmp_path / n) for n in ("a", "b"))
    assert a == b and {e["kind"] for e in a["layers"]} == {
        "raster_dem",
        "hydro_network",
        "wells",
    }
    ra, rb = (render(tmp_path / n, "xy", {}, tmp_path / f"o{n}") for n in ("a", "b"))
    assert ra.artifact.read_bytes() == rb.artifact.read_bytes()
    streams = load_snapshot(tmp_path / "a").layer("hydro_network")
    assert streams["source"]["end_elevations"]["resolution_arcsec"] == 1
    with pytest.raises(ValueError, match="unknown layer"):
        build(aguayluz, cache, tmp_path / "x", include=["roads"])
