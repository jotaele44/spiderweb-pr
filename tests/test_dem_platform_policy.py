"""Merge policy and independence rules for DEM sources by acquisition platform."""

from __future__ import annotations

import copy
import datetime as dt

import pytest

pytest.importorskip("jsonschema")

from source_adapters.dem_platform.catalog import (  # noqa: E402
    load_catalog,
    products_by_id,
)
from source_adapters.dem_platform.policy import (  # noqa: E402
    epoch_layers,
    epoch_of,
    evaluate_platform_mix,
    events_between,
    geolocation_dependencies,
    independent,
    layer_groups,
    pairwise_independence,
    shared_acquisition_roots,
)

LANDSAT = "configs/remote_monitoring/providers.yaml#landsat_archive"


@pytest.fixture(scope="module")
def products() -> dict:
    return products_by_id(load_catalog())


@pytest.fixture(scope="module")
def events() -> list:
    return load_catalog()["events"]


def test_empty_selection_needs_review() -> None:
    result = evaluate_platform_mix([])
    assert result.merge_policy == "no_sources"
    assert result.review_status == "review_required"


def test_single_verified_source_passes(products: dict) -> None:
    result = evaluate_platform_mix([products["nasa_srtmgl1_v003"]])
    assert (result.merge_policy, result.review_status) == ("single_source", "pass")


def test_spaceborne_and_airborne_stay_separate(products: dict) -> None:
    result = evaluate_platform_mix([products["nasa_srtmgl1_v003"], products["usgs_3dep_1m_pr_prvi_2018"]])
    assert result.merge_policy == "separate_layers_until_harmonization"
    assert result.review_status == "review_required"
    joined = " | ".join(result.reasons)
    assert "mixed platform classes" in joined
    assert "mixed surface models" in joined
    assert "mixed vertical datums" in joined


def test_2018_and_d24_separate_by_geoid_and_epoch(products: dict, events: list) -> None:
    # Both are PRVD02, reached through different geoids (2018: GEOID12B, D24: GEOID18), five years apart.
    result = evaluate_platform_mix([products["usgs_3dep_1m_pr_prvi_2018"], products["usgs_3dep_1m_pr_puertoricousvi_d24"]],
                                   events=events)
    assert (result.merge_policy, result.review_status) == ("same_group_separate_layers", "pass")
    assert result.vertical_datums == ("PRVD02",)
    assert result.geoid_models == ("GEOID12B", "GEOID18")
    assert result.separated_by == ("geoid_model", "acquisition_window")
    assert result.epochs == ("2018-04-17..2019-04-19", "2023-12-27..2025-03-20")
    assert result.reasons == ()
    assert len(result.notes) == 2 and all("difference them before any merge" in n for n in result.notes)
    assert ("M6.4 southwestern Puerto Rico earthquake (2020-01-07) and Hurricane Fiona (2022-09-18) "
            "fall between them") in result.notes[1]
    assert "Maria" not in " ".join(result.notes)  # Maria came before both


def test_2016_and_2018_point_clouds_separate_by_epoch_naming_maria(products: dict, events: list) -> None:
    # Same platform, surface, datum and geoid; Hurricane Maria fell between the two collections.
    result = evaluate_platform_mix([products["pr_commonwealth_lidar_2016"], products["usgs_lidar_2018_hurricane_maria"]],
                                   events=events)
    assert (result.merge_policy, result.review_status) == ("same_group_separate_layers", "pass")
    assert result.geoid_models == ("GEOID12B",)
    assert result.separated_by == ("acquisition_window",)
    assert result.epochs == ("2016-01-26..2017-03-16", "2018-04-17..2019-04-19")
    assert result.notes == (
        "collection windows 2016-01-26..2017-03-16 and 2018-04-17..2019-04-19 do not overlap; "
        "Hurricane Maria (2017-09-20) falls between them: keep one layer per collection epoch "
        "and difference them before any merge",)


def test_epochs_separate_even_without_registered_events(products: dict) -> None:
    result = evaluate_platform_mix([products["pr_commonwealth_lidar_2016"], products["usgs_lidar_2018_hurricane_maria"]])
    assert result.merge_policy == "same_group_separate_layers"
    assert "falls between" not in result.notes[0]


def test_same_geoid_same_window_products_merge_as_before(products: dict) -> None:
    d24 = products["usgs_3dep_1m_pr_puertoricousvi_d24"]
    twin = copy.deepcopy(d24)
    twin["source_id"] = "d24_twin"
    result = evaluate_platform_mix([d24, twin])
    assert result.merge_policy == "same_platform_class_same_surface_same_datum"
    assert (result.notes, result.separated_by) == ((), ())


def test_srtm_and_nasadem_share_one_epoch(products: dict, events: list) -> None:
    result = evaluate_platform_mix([products["nasa_srtmgl1_v003"], products["nasa_nasadem_hgt_v001"]], events=events)
    assert result.merge_policy == "same_platform_class_same_surface_same_datum"
    assert result.epochs == ("2000-02-11..2000-02-21",)


def test_undeclared_geoid_counts_as_a_separate_realization(products: dict) -> None:
    d24 = products["usgs_3dep_1m_pr_puertoricousvi_d24"]
    unknown = copy.deepcopy(d24)
    unknown["source_id"], unknown["geoid_model"] = "d24_unknown_geoid", None
    result = evaluate_platform_mix([d24, unknown])
    assert result.merge_policy == "same_group_separate_layers"
    assert result.separated_by == ("geoid_model",)
    assert result.geoid_models == ("GEOID18", "undeclared")


def _with_window(product: dict, source_id: str, start: str | None, end: str | None) -> dict:
    out = copy.deepcopy(product)
    out["source_id"], out["acquisition_window"] = source_id, {"start": start, "end": end}
    return out


@pytest.mark.parametrize("start, end, window", [
    ("2016-01-26", "2017-03-16", (dt.date(2016, 1, 26), dt.date(2017, 3, 16))),
    ("2019", "2019", (dt.date(2019, 1, 1), dt.date(2019, 12, 31))),
    ("2020-02", "2020-02", (dt.date(2020, 2, 1), dt.date(2020, 2, 29))),
    ("2016-01-26", None, (dt.date(2016, 1, 26), dt.date(2016, 1, 26))),
    (None, None, None),
])
def test_epoch_of_reads_dates_years_and_nulls(products: dict, start, end, window) -> None:
    assert epoch_of(_with_window(products["usgs_3dep_1m_pr_puertoricousvi_d24"], "x", start, end)) == window


def test_overlapping_windows_join_one_layer(products: dict) -> None:
    base = products["usgs_3dep_1m_pr_puertoricousvi_d24"]
    layers = epoch_layers([_with_window(base, "c", "2018", "2018"),
                           _with_window(base, "a", "2016-01-01", "2016-06-30"),
                           _with_window(base, "b", "2016-05-01", "2016-12-31"),
                           _with_window(base, "u", None, None)])
    assert [(layer["label"], layer["source_ids"]) for layer in layers] == [
        ("2016-01-01..2016-12-31", ("a", "b")), ("2018-01-01..2018-12-31", ("c",)), ("undated", ("u",))]


def test_undated_products_are_a_layer_of_their_own(products: dict) -> None:
    base = products["usgs_3dep_1m_pr_puertoricousvi_d24"]
    result = evaluate_platform_mix([_with_window(base, "dated", "2019", "2019"), _with_window(base, "u", None, None)])
    assert result.separated_by == ("acquisition_window",)
    assert result.epochs == ("2019-01-01..2019-12-31", "undated")
    assert "u has no collection window and cannot be placed in time" in result.notes[0]
    assert "do not overlap" not in result.notes[0]


def test_an_event_counts_only_strictly_between_windows() -> None:
    earlier, later = (dt.date(2016, 1, 1), dt.date(2017, 3, 16)), (dt.date(2018, 4, 17), dt.date(2019, 1, 1))
    def on(day: str) -> list:
        return events_between(earlier, later, [{"name": "e", "date": day}])
    assert on("2017-09-20") and on("2017-03-17") and on("2018-04-16")
    assert not on("2017-03-16") and not on("2018-04-17") and not on("2016-06-01") and not on("2019-06-01")


def test_layer_groups_split_by_geoid_and_epoch(products: dict) -> None:
    selected = [products[i] for i in ("usgs_3dep_1m_pr_prvi_2018", "usgs_3dep_1m_pr_puertoricousvi_d24", "nasa_srtmgl1_v003",
                                      "pr_commonwealth_lidar_2016", "usgs_lidar_2018_hurricane_maria")]
    groups = layer_groups(selected)
    assert groups[("airborne", "bare_earth", "PRVD02")] == {
        ("GEOID12B", "2018-04-17..2019-04-19"): ("usgs_3dep_1m_pr_prvi_2018",),
        ("GEOID18", "2023-12-27..2025-03-20"): ("usgs_3dep_1m_pr_puertoricousvi_d24",)}
    assert groups[("airborne", "point_cloud", "PRVD02")] == {
        ("GEOID12B", "2016-01-26..2017-03-16"): ("pr_commonwealth_lidar_2016",),
        ("GEOID12B", "2018-04-17..2019-04-19"): ("usgs_lidar_2018_hurricane_maria",)}
    assert groups[("spaceborne", "radar_scattering_surface", "EGM96")] == {
        ("undeclared", "2000-02-11..2000-02-21"): ("nasa_srtmgl1_v003",)}


def test_policy_dict_keeps_its_keys(products: dict) -> None:
    d = evaluate_platform_mix([products["nasa_srtmgl1_v003"]]).as_dict()
    assert {"source_ids", "platform_classes", "surface_models", "vertical_datums", "merge_policy", "review_status", "reasons"} <= d.keys()
    assert d["geoid_models"] == ["undeclared"] and d["notes"] == []
    assert d["separated_by"] == [] and d["epochs"] == ["2000-02-11..2000-02-21"]


def test_compiled_products_are_never_merged_as_independent(products: dict) -> None:
    result = evaluate_platform_mix([products["ncei_arecibo_2007"], products["ncei_ponce_2007"]])
    assert result.review_status == "review_required"
    assert any("compiled products" in r for r in result.reasons)


def test_undeclared_datum_fails_closed(products: dict) -> None:
    # The 2004 USACE lidar states "User Specified"; its datum is not known.
    result = evaluate_platform_mix([products["usace_lidar_2004_pr"]])
    assert result.review_status == "review_required"
    assert any("vertical datum undeclared" in r for r in result.reasons)


def test_cop30_and_srtm_differ_only_by_geoid(products: dict) -> None:
    # Both are spaceborne radar surfaces; only the geoid differs (EGM2008 vs EGM96).
    result = evaluate_platform_mix([products["copernicus_glo30_dem"], products["nasa_srtmgl1_v003"]])
    assert result.review_status == "review_required"
    assert result.reasons == ("mixed vertical datums: EGM2008, EGM96",)


def test_aw3d30_alone_passes_now_its_datum_is_known(products: dict) -> None:
    result = evaluate_platform_mix([products["jaxa_aw3d30"]])
    assert (result.merge_policy, result.review_status) == ("single_source", "pass")


def test_unverified_platform_fails_closed(products: dict) -> None:
    unverified = copy.deepcopy(products["nasa_srtmgl1_v003"])
    unverified["platform_status"] = "unverified"
    result = evaluate_platform_mix([unverified])
    assert result.review_status == "review_required"
    assert any("not verified" in r for r in result.reasons)


def test_srtm_and_gebco_share_the_shuttle_root(products: dict) -> None:
    assert shared_acquisition_roots(products["nasa_srtmgl1_v003"], products["gebco_2023"]) == ("srtm:sts-99:2000-02",)
    assert not independent(products["nasa_srtmgl1_v003"], products["gebco_2023"])


def test_srtm_and_nasadem_are_not_independent(products: dict) -> None:
    assert "srtm:sts-99:2000-02" in shared_acquisition_roots(products["nasa_srtmgl1_v003"], products["nasa_nasadem_hgt_v001"])


def test_srtm_and_3dep_2018_are_independent(products: dict) -> None:
    assert independent(products["nasa_srtmgl1_v003"], products["usgs_3dep_1m_pr_prvi_2018"])
    assert independent(products["nasa_srtmgl1_v003"], products["copernicus_glo30_dem"])


def test_3dep_2018_dem_shares_its_lidar_root(products: dict) -> None:
    shared = shared_acquisition_roots(products["usgs_3dep_1m_pr_prvi_2018"], products["usgs_lidar_2018_hurricane_maria"])
    assert shared == ("usiei:933E88E7-A131-40E5-8BAA-C9575216E040",)


def test_fill_roots_count_unless_excluded(products: dict) -> None:
    srtm, nasadem = products["nasa_srtmgl1_v003"], products["nasa_nasadem_hgt_v001"]
    assert "aster:terra:gdem2" in shared_acquisition_roots(srtm, nasadem)
    assert "aster:terra:gdem2" not in shared_acquisition_roots(srtm, nasadem, kinds=("measurement",))


def test_landsat_depends_on_gls2000_for_geolocation_only(products: dict) -> None:
    gls = products["usgs_gls2000_dem"]
    deps = geolocation_dependencies(gls, LANDSAT)
    assert len(deps) == 1 and deps[0]["dependency_kind"] == "geolocation"
    assert "GLS2000" in deps[0]["evidence"]
    # The dependency is not an acquisition root, so it never breaks independence.
    assert all(r["kind"] != "geolocation" for r in products["nasa_srtmgl1_v003"]["acquisition_roots"])


def test_pairwise_independence_rows(products: dict) -> None:
    rows = pairwise_independence([products["nasa_srtmgl1_v003"], products["gebco_2023"], products["jaxa_aw3d30"]])
    assert [(r["a"], r["b"], r["independent"]) for r in rows] == [
        ("nasa_srtmgl1_v003", "gebco_2023", False),
        ("nasa_srtmgl1_v003", "jaxa_aw3d30", True),
        ("gebco_2023", "jaxa_aw3d30", True),
    ]
