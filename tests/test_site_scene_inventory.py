"""Scene inventory: a metadata-only listing of the catalog scenes for a site.

Offline. The catalog fixture holds real, trimmed Planetary Computer search responses
recorded on 2026-12-11; every other catalog response here is built by hand. Nothing
touches a network: the live reader is exercised through fake transports and a faked
HTTP opener, and the one test that would reach the catalog is marked ``integration``.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from scripts import build_scene_inventory as cli
from spiderweb.site_timeline import catalog_stac as cs
from spiderweb.site_timeline import inventory as inv
from spiderweb.site_timeline.adapters import AcquisitionUnavailable
from spiderweb.site_timeline.fixtures import load_sites
from spiderweb.site_timeline.models import SceneRecord, Site
from spiderweb.site_timeline.series import build_series
from tests.site_timeline_support import ARROYO_ENT

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "tests/fixtures/site_timeline"
RECORDING = FIXTURES / "catalog_recording_2022-10.json"
RECORDING_SITES = FIXTURES / "catalog_recording_sites.json"
SITE_LIST = REPO / "configs/site_lists/vertedero_lmop_2024-09_sites.json"
PROVENANCE = REPO / "configs/site_lists/vertedero_lmop_2024-09_sites.provenance.json"
NOW = "2026-12-11T12:00:00Z"
WINDOW = ("2022-10-01", "2022-10-31")
PAGE_LIMIT = 10


def recorded_sites() -> list[Site]:
    return load_sites(json.loads(RECORDING_SITES.read_text()))


def recording() -> dict[str, Any]:
    return json.loads(RECORDING.read_text())


def replay() -> cs.RecordedTransport:
    return cs.RecordedTransport.from_document(recording())


def search_recorded(site: Site, collection: str, transport: Any = None):
    return cs.search_site(
        site,
        collection,
        *WINDOW,
        transport=transport or replay(),
        page_limit=PAGE_LIMIT,
    )


def point_site() -> Site:
    return Site(
        external_site_id="TEST:1",
        producer_entity_id=ARROYO_ENT,
        name="Test site",
        lat=18.0,
        lon=-66.0,
    )


def scene(scene_id: str, when: str | None, cloud: float | None, **kw: Any):
    fields: dict[str, Any] = dict(
        scene_id=scene_id,
        collection="sentinel-2-l2a",
        provider=cs.PROVIDER,
        acquired_at=when,
        cloud_cover_pct=cloud,
        bbox=(-66.5, 17.5, -65.5, 18.5),
    )
    fields.update(kw)
    return inv.CatalogScene(**fields)


def built(scenes=None, cutoff: float = 20.0) -> dict[str, Any]:
    site = point_site()
    entry = inv.build_site_inventory(
        site, {"sentinel-2-l2a": scenes if scenes is not None else MIXED}, cutoff
    )
    return inv.build_inventory(
        [entry],
        now=NOW,
        adapter_name="test",
        catalog_name=cs.CATALOG_NAME,
        catalog_endpoint=cs.SEARCH_URL,
        start="2022-01-01",
        end="2022-12-31",
        cloud_cutoff_pct=cutoff,
    )


MIXED = [
    scene("a", "2022-03-01T15:00:00Z", 5.0),
    scene("b", "2022-03-01T15:00:05Z", 3.0),  # same UTC date as a: two items, one date
    scene("c", "2022-08-10T15:00:00Z", 20.0),  # exactly at the cutoff: kept
    scene("d", "2022-08-11T15:00:00Z", 20.1),  # just above: excluded
    scene("e", "2023-01-05T15:00:00Z", 1.0),
    scene("f", None, 1.0),  # undated
    scene("g", "2023-02-01T15:00:00Z", None),  # cloud unknown
    scene("a", "2023-03-01T15:00:00Z", 1.0),  # duplicate id
    scene("h", "2023-03-02T15:00:00Z", 1.0, bbox=(-60.0, 10.0, -59.0, 11.0)),
    scene("i", "2023-03-03T15:00:00Z", 1.0, provider="unknown"),
    scene("j", "2023-03-04T15:00:00Z", 1.0, capture_kind="UNDATED_BASEMAP_CAPTURE"),
]


# --- one admission rule, shared with the timeline ----------------------------------


def as_scene_record(s: inv.CatalogScene) -> SceneRecord:
    return SceneRecord(
        scene_id=s.scene_id,
        provider=s.provider,
        acquired_at=s.acquired_at,
        cloud_cover_pct=s.cloud_cover_pct,
        resolution_m=None,
        bbox=s.bbox,
        content_sha256="0" * 64,
        capture_kind=s.capture_kind,
    )


def test_the_inventory_admits_exactly_what_the_timeline_series_admits():
    """One rule, not two: the series and the inventory cannot drift apart."""
    site = point_site()
    series = build_series(site, [as_scene_record(s) for s in MIXED], 20.0)
    body = inv.build_collection_inventory(site, "sentinel-2-l2a", MIXED, 20.0)
    assert [r["scene_id"] for r in body["admitted_scenes"]] == [
        s.scene_id for s in series.admitted
    ]
    assert body["ledger"] == series.ledger()
    assert {e["scene_id"] for e in body["excluded_scenes"]} == {
        e.scene_id for e in series.exclusions
    }


def test_every_exclusion_reason_is_the_timelines_reason():
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", MIXED, 20.0)
    assert body["ledger"]["by_reason"] == {
        "CLOUD_COVER_ABOVE_CUTOFF": 1,
        "CLOUD_COVER_UNKNOWN": 1,
        "DUPLICATE_SCENE_ID": 1,
        "SITE_OUTSIDE_SCENE_BBOX": 1,
        "UNDATED": 1,
        "UNDATED_BASEMAP_CAPTURE": 1,
        "UNKNOWN_PROVIDER": 1,
    }


def test_the_ledger_closes_and_the_cutoff_is_inclusive():
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", MIXED, 20.0)
    ledger = body["ledger"]
    assert ledger["considered"] == len(MIXED) == 11
    assert ledger["considered"] == ledger["admitted"] + ledger["excluded"]
    assert {r["scene_id"] for r in body["admitted_scenes"]} == {"a", "b", "c", "e"}


def test_items_and_distinct_dates_are_counted_separately():
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", MIXED, 20.0)
    assert body["per_year"] == {
        "2022": {"admitted_items": 3, "admitted_dates": 2},
        "2023": {"admitted_items": 1, "admitted_dates": 1},
    }


def test_the_clearest_scene_of_a_year_wins_and_ties_go_to_the_earlier():
    tied = [
        scene("later", "2022-06-02T00:00:00Z", 2.0),
        scene("earlier", "2022-06-01T00:00:00Z", 2.0),
        scene("cloudier", "2022-05-01T00:00:00Z", 9.0),
    ]
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", tied, 20.0)
    assert body["best_clear_per_year"]["2022"]["scene_id"] == "earlier"
    same_instant = [
        scene("z", "2022-06-01T00:00:00Z", 2.0),
        scene("y", "2022-06-01T00:00:00Z", 2.0),
    ]
    body = inv.build_collection_inventory(
        point_site(), "sentinel-2-l2a", same_instant, 20.0
    )
    assert body["best_clear_per_year"]["2022"]["scene_id"] == "y"


def test_admitted_scenes_are_in_time_order_whatever_order_they_arrive_in():
    shuffled = list(reversed(MIXED))
    forward = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", MIXED)
    backward = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", shuffled)
    times = [r["acquired_at"] for r in forward["admitted_scenes"]]
    assert times == sorted(times)
    # Only the duplicate-id verdict depends on arrival order, as in the timeline.
    assert {r["scene_id"] for r in backward["admitted_scenes"]} >= {"b", "c", "e"}


def test_a_scene_from_another_collection_is_an_error_not_a_miscount():
    with pytest.raises(ValueError, match="not sentinel-2-l2a"):
        inv.build_collection_inventory(
            point_site(),
            "sentinel-2-l2a",
            [scene("x", "2022-01-01", 1.0, collection="naip")],
        )


def test_a_site_inventory_needs_a_collection():
    with pytest.raises(ValueError, match="at least one collection"):
        inv.build_site_inventory(point_site(), {})


def test_the_record_hash_is_stable_and_covers_the_fields_it_claims():
    one = scene("a", "2022-03-01T15:00:00Z", 5.0)
    assert one.record_sha256 == scene("a", "2022-03-01T15:00:00Z", 5.0).record_sha256
    assert len(one.record_sha256) == 64
    for change in (
        {"scene_id": "b"},
        {"acquired_at": "2022-03-02T15:00:00Z"},
        {"cloud_cover_pct": 6.0},
        {"bbox": (-66.5, 17.5, -65.5, 18.6)},
        {"platform": "Sentinel-2B"},
        {"collection": "naip"},
        {"resolution_m": 10.0},
    ):
        assert replace(one, **change).record_sha256 != one.record_sha256
    # The source link is derived, not asserted, so it is not part of the digest.
    assert replace(one, source_uri="https://x").record_sha256 == one.record_sha256


def test_a_document_is_deterministic_and_reads_no_clock():
    assert inv.to_json(built()) == inv.to_json(built())
    assert built()["generated_at"] == NOW


def test_a_built_document_is_sound_and_says_what_it_is_not():
    doc = built()
    assert inv.validate_inventory(doc) == []
    assert doc["metadata_only"] is True and doc["pixels_fetched"] is False
    assert doc["assets_requested"] is False and doc["provisional"] is True
    text = " ".join(doc["limits"])
    assert "not evidence of waste receipt" in text
    assert "no pixel was fetched" in text
    assert "CLOUD_COVER_UNKNOWN" in text and "bounding box" in text


def test_a_document_holds_no_pixel_hash_asset_link_or_url_beyond_the_catalog():
    text = inv.to_json(built())
    for needle in ("content_sha256", '"assets"', '"href"', "blob.core", "token"):
        assert needle not in text


# --- the validator recomputes, it does not trust ----------------------------------


def _collection(doc: dict[str, Any]) -> dict[str, Any]:
    return doc["sites"][0]["collections"]["sentinel-2-l2a"]


def _row(doc: dict[str, Any], scene_id: str) -> dict[str, Any]:
    return next(
        r for r in _collection(doc)["admitted_scenes"] if r["scene_id"] == scene_id
    )


CORRUPTIONS = {
    "schema": (lambda d: d.update(schema_version="x"), "schema_version"),
    "not provisional": (lambda d: d.update(provisional=False), "provisional"),
    "not metadata only": (lambda d: d.update(metadata_only=False), "metadata_only"),
    "pixels claimed": (lambda d: d.update(pixels_fetched=True), "pixels_fetched"),
    "assets claimed": (lambda d: d.update(assets_requested=True), "assets_requested"),
    "guardrail dropped": (lambda d: d["guardrails"].pop(), "guardrails"),
    "prohibited output dropped": (
        lambda d: d["prohibited_outputs"].pop(),
        "prohibited",
    ),
    "limit dropped": (lambda d: d["limits"].pop(0), "limits"),
    "limit reworded": (lambda d: d["limits"].__setitem__(0, "fine"), "limits"),
    "bad timestamp": (lambda d: d.update(generated_at="soon"), "generated_at"),
    "window reversed": (lambda d: d["window"].update(start="2023-01-01"), "window"),
    "window missing": (lambda d: d.pop("window"), "window"),
    "cutoff out of range": (lambda d: d.update(cloud_cutoff_pct=120), "cloud_cutoff"),
    "cutoff not a number": (lambda d: d.update(cloud_cutoff_pct="20"), "cloud_cutoff"),
    "catalog authenticated": (lambda d: d["catalog"].update(access="key"), "anonymous"),
    "catalog not https": (lambda d: d["catalog"].update(endpoint="http://x"), "https"),
    "no sites": (lambda d: d.update(sites=[]), "non-empty"),
    "site listed twice": (
        lambda d: d["sites"].append(copy.deepcopy(d["sites"][0])),
        "twice",
    ),
    "bad entity id": (
        lambda d: d["sites"][0]["site"].update(producer_entity_id="ent_1"),
        "producer_entity_id",
    ),
    "no collections": (lambda d: d["sites"][0].update(collections={}), "collections"),
    "considered wrong": (
        lambda d: _collection(d)["ledger"].update(considered=99),
        "considered",
    ),
    "admitted wrong": (
        lambda d: _collection(d)["ledger"].update(admitted=9),
        "admitted",
    ),
    "excluded wrong": (
        lambda d: _collection(d)["ledger"].update(excluded=9),
        "excluded",
    ),
    "reasons wrong": (
        lambda d: _collection(d)["ledger"]["by_reason"].update(UNDATED=5),
        "by_reason",
    ),
    "excluded without reason": (
        lambda d: _collection(d)["excluded_scenes"][0].update(reason=""),
        "reason",
    ),
    "year counts wrong": (
        lambda d: _collection(d)["per_year"]["2022"].update(admitted_items=1),
        "per_year",
    ),
    "dates wrong": (
        lambda d: _collection(d)["per_year"]["2022"].update(admitted_dates=3),
        "per_year",
    ),
    "year missing": (lambda d: _collection(d)["per_year"].pop("2023"), "per_year"),
    "best clear wrong scene": (
        lambda d: _collection(d)["best_clear_per_year"]["2022"].update(scene_id="a"),
        "best",
    ),
    "best clear row altered": (
        lambda d: _collection(d)["best_clear_per_year"]["2022"].update(
            cloud_cover_pct=0.0
        ),
        "best",
    ),
    "best clear missing": (
        lambda d: _collection(d)["best_clear_per_year"].pop("2023"),
        "best",
    ),
    "admitted scene twice": (
        lambda d: _collection(d)["admitted_scenes"].append(
            copy.deepcopy(_collection(d)["admitted_scenes"][0])
        ),
        "twice",
    ),
    "out of time order": (
        lambda d: _collection(d)["admitted_scenes"].reverse(),
        "time order",
    ),
    "admitted above cutoff": (
        lambda d: _row(d, "c").update(cloud_cover_pct=25.0),
        "above the cutoff",
    ),
    "admitted without cloud": (
        lambda d: _row(d, "c").update(cloud_cover_pct=None),
        "cloud cover",
    ),
    "admitted undated": (
        lambda d: _row(d, "c").update(acquired_at=None),
        "acquisition time",
    ),
    "admitted without hash": (
        lambda d: _row(d, "c").update(record_sha256="nope"),
        "record_sha256",
    ),
    "pixel hash smuggled": (
        lambda d: _row(d, "c").update(content_sha256="0" * 64),
        "forbidden key",
    ),
    "asset link smuggled": (
        lambda d: _row(d, "c").update(href="https://x/y.tif"),
        "forbidden key",
    ),
    "assets smuggled": (lambda d: _collection(d).update(assets={}), "forbidden key"),
    "token smuggled": (lambda d: d["catalog"].update(token="abc"), "forbidden key"),
    "ledger missing": (lambda d: _collection(d).pop("ledger"), "required"),
    "collection not an object": (
        lambda d: d["sites"][0]["collections"].update({"naip": 3}),
        "not an object",
    ),
    "site entry not an object": (lambda d: d["sites"].append(3), "site entry"),
}


@pytest.mark.parametrize("name", sorted(CORRUPTIONS))
def test_a_document_that_disagrees_with_itself_is_rejected(name: str):
    corrupt, expected = CORRUPTIONS[name]
    doc = built()
    corrupt(doc)
    problems = inv.validate_inventory(doc)
    assert problems, name
    assert any(expected in p for p in problems), (name, problems)


@pytest.mark.parametrize("bad", [None, [], "x", 3])
def test_a_document_that_is_not_an_object_is_rejected(bad: Any):
    assert inv.validate_inventory(bad) == ["document is not an object"]


# --- the catalog reader, on real recorded responses ---------------------------------

EXPECTED = {
    # (site, collection): (considered, admitted, by_reason)
    ("Arroyo Landfill", "sentinel-2-l2a"): (18, 12, {"CLOUD_COVER_ABOVE_CUTOFF": 6}),
    ("Arroyo Landfill", "landsat-c2-l2"): (10, 6, {"CLOUD_COVER_ABOVE_CUTOFF": 4}),
    ("Arroyo Landfill", "naip"): (
        4,
        0,
        {"CLOUD_COVER_UNKNOWN": 1, "SITE_OUTSIDE_SCENE_BBOX": 3},
    ),
    ("Florida Landfill", "sentinel-2-l2a"): (8, 5, {"CLOUD_COVER_ABOVE_CUTOFF": 3}),
    ("Florida Landfill", "landsat-c2-l2"): (4, 2, {"CLOUD_COVER_ABOVE_CUTOFF": 2}),
    ("Florida Landfill", "naip"): (
        4,
        0,
        {"CLOUD_COVER_UNKNOWN": 1, "SITE_OUTSIDE_SCENE_BBOX": 3},
    ),
}


def test_the_recording_is_real_trimmed_metadata_with_no_assets_or_geometry():
    doc = recording()
    assert doc["catalog"] == cs.CATALOG_NAME and len(doc["exchanges"]) == 7
    assert "no pixel was fetched" in doc["provenance"]
    allowed = {"id", "collection", "bbox", "properties"}
    for exchange in doc["exchanges"]:
        assert exchange["url"].startswith(cs.STAC_BASE + "/search")
        for feature in exchange["response"]["features"]:
            assert set(feature) == allowed
            assert set(feature["properties"]) <= {
                "datetime", "start_datetime", "eo:cloud_cover", "platform",
                "instruments", "gsd",
            }  # fmt: skip


@pytest.mark.parametrize(("site_name", "collection"), sorted(EXPECTED))
def test_each_recorded_search_reproduces_its_ledger(site_name: str, collection: str):
    site = next(s for s in recorded_sites() if s.name == site_name)
    scenes = search_recorded(site, collection)
    body = inv.build_collection_inventory(site, collection, scenes)
    considered, admitted, reasons = EXPECTED[(site_name, collection)]
    assert body["ledger"] == {
        "considered": considered,
        "admitted": admitted,
        "excluded": considered - admitted,
        "by_reason": reasons,
    }
    assert all(s.collection == collection and s.provider == cs.PROVIDER for s in scenes)


def test_the_replay_follows_the_catalogs_own_next_link_and_uses_every_exchange():
    transport = replay()
    site = recorded_sites()[0]
    for collection in cs.COLLECTIONS:
        search_recorded(site, collection, transport)
    for other in recorded_sites()[1:]:
        for collection in cs.COLLECTIONS:
            search_recorded(other, collection, transport)
    assert transport.unused() == 0
    two_pages = [e for e in recording()["exchanges"] if e["response"]["links"]]
    assert len(two_pages) == 1
    link = two_pages[0]["response"]["links"][0]
    assert link["method"] == "POST" and link["href"] != cs.SEARCH_URL


def test_sentinel_2_has_more_items_than_dates_because_tiles_and_reprocessing_repeat():
    site = recorded_sites()[0]
    body = inv.build_collection_inventory(
        site, "sentinel-2-l2a", search_recorded(site, "sentinel-2-l2a")
    )
    assert body["per_year"] == {"2022": {"admitted_items": 12, "admitted_dates": 4}}


def test_naip_carries_no_cloud_figure_so_the_unchanged_rule_excludes_it():
    site = recorded_sites()[0]
    naip = search_recorded(site, "naip")
    assert len(naip) == 4 and all(s.cloud_cover_pct is None for s in naip)
    assert all(s.resolution_m == 0.3 and s.platform == "unknown" for s in naip)
    body = inv.build_collection_inventory(site, "naip", naip)
    assert body["ledger"]["admitted"] == 0
    assert "CLOUD_COVER_UNKNOWN" in body["ledger"]["by_reason"]


def test_a_search_that_was_not_recorded_is_an_error_not_an_empty_answer():
    site = recorded_sites()[0]
    with pytest.raises(AcquisitionUnavailable, match="no recorded exchange"):
        cs.search_site(site, "naip", "2020-01-01", "2020-01-31", transport=replay())
    with pytest.raises(AcquisitionUnavailable, match="no recorded exchange"):
        cs.search_site(
            site, "naip", *WINDOW, transport=replay(), page_limit=PAGE_LIMIT + 1
        )


# --- the reader refuses, never guesses ----------------------------------------------


def stac_item(**override: Any) -> dict[str, Any]:
    item: dict[str, Any] = {
        "id": "S2A_X",
        "collection": "sentinel-2-l2a",
        "bbox": [-66.5, 17.5, -65.5, 18.5],
        "properties": {
            "datetime": "2022-10-01T15:00:00Z",
            "eo:cloud_cover": 4.5,
            "platform": "Sentinel-2A",
            "instruments": ["msi"],
        },
    }
    item.update(override)
    return item


class Fake:
    """A transport that serves canned pages and remembers every URL it was asked for."""

    def __init__(self, *pages: dict[str, Any]):
        self.pages = list(pages)
        self.calls: list[tuple[str, Any]] = []

    def __call__(self, url: str, body: Any) -> dict[str, Any]:
        self.calls.append((url, body))
        return copy.deepcopy(self.pages.pop(0))


def run(*pages: dict[str, Any], **kwargs: Any):
    fake = Fake(*pages)
    return fake, cs.search_site(
        point_site(),
        "sentinel-2-l2a",
        "2022-10-01",
        "2022-10-31",
        transport=fake,
        **kwargs,
    )


def nxt(
    href: str = cs.SEARCH_URL, method: str = "POST", **extra: Any
) -> dict[str, Any]:
    return {"rel": "next", "href": href, "method": method, **extra}


def test_one_item_becomes_one_scene_with_a_derived_source_link_and_no_assets():
    _, scenes = run({"features": [stac_item()]})
    (one,) = scenes
    assert (one.scene_id, one.cloud_cover_pct, one.platform) == (
        "S2A_X",
        4.5,
        "Sentinel-2A",
    )
    assert one.instrument == "msi" and one.acquired_at == "2022-10-01T15:00:00Z"
    assert one.source_uri == f"{cs.STAC_BASE}/collections/sentinel-2-l2a/items/S2A_X"
    assert one.capture_kind == "PROVIDER_SCENE" and one.provider == cs.PROVIDER


def test_the_first_request_is_one_bounded_search_with_whole_utc_days():
    fake, _ = run({"features": []})
    ((url, body),) = fake.calls
    assert url == cs.SEARCH_URL
    assert body == {
        "collections": ["sentinel-2-l2a"],
        "bbox": [-66.02, 17.98, -65.98, 18.02],
        "datetime": "2022-10-01T00:00:00Z/2022-10-31T23:59:59Z",
        "limit": cs.PAGE_LIMIT,
    }


def test_next_links_are_followed_with_get_post_and_merge():
    first = {
        "features": [stac_item(id="1")],
        "links": [nxt(body={"token": "t1"}, merge=True)],
    }
    second = {
        "features": [stac_item(id="2")],
        "links": [nxt(f"{cs.SEARCH_URL}?p=2", "GET")],
    }
    third = {"features": [stac_item(id="3")]}
    fake, scenes = run(first, second, third)
    assert [s.scene_id for s in scenes] == ["1", "2", "3"]
    (_, first_body), (_, body2), (url3, body3) = (
        fake.calls[0],
        fake.calls[1],
        fake.calls[2],
    )
    assert first_body["limit"] == cs.PAGE_LIMIT
    assert body2["token"] == "t1" and body2["bbox"] == first_body["bbox"]  # merged
    assert url3 == f"{cs.SEARCH_URL}?p=2" and body3 is None


def test_a_next_post_without_merge_replaces_the_body():
    first = {
        "features": [],
        "links": [nxt(body={"collections": ["sentinel-2-l2a"], "token": "t"})],
    }
    fake, _ = run(first, {"features": []})
    assert fake.calls[1][1] == {"collections": ["sentinel-2-l2a"], "token": "t"}


def test_missing_or_odd_cloud_cover_stays_unknown_and_is_never_read_as_clear():
    for value in (None, "4.5", True, [1]):
        item = stac_item()
        item["properties"]["eo:cloud_cover"] = value
        _, (one,) = run({"features": [item]})
        assert one.cloud_cover_pct is None
    item = stac_item()
    del item["properties"]["eo:cloud_cover"]
    _, (one,) = run({"features": [item]})
    assert one.cloud_cover_pct is None


def test_an_undated_or_unparseable_item_is_kept_and_excluded_as_undated():
    for props in (
        {},
        {"datetime": None},
        {"datetime": "last spring"},
        {"datetime": " "},
    ):
        item = stac_item(properties={"eo:cloud_cover": 1.0, **props})
        _, (one,) = run({"features": [item]})
        assert one.acquired_at is None
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", [one])
    assert body["ledger"]["by_reason"] == {"UNDATED": 1}


def test_start_datetime_dates_an_item_that_has_no_datetime():
    item = stac_item(
        properties={"start_datetime": "2022-10-02T00:00:00Z", "eo:cloud_cover": 1}
    )
    _, (one,) = run({"features": [item]})
    assert one.acquired_at == "2022-10-02T00:00:00Z"


def test_instruments_are_joined_in_a_stable_order():
    item = stac_item()
    item["properties"]["instruments"] = ["tirs", "oli"]
    _, (one,) = run({"features": [item]})
    assert one.instrument == "oli,tirs"


MALFORMED = {
    "features not a list": {"features": {}},
    "no features": {},
    "item not an object": {"features": ["x"]},
    "item without id": {"features": [stac_item(id="")]},
    "id not a string": {"features": [stac_item(id=7)]},
    "item from another collection": {"features": [stac_item(collection="naip")]},
    "item without a collection": {
        "features": [{k: v for k, v in stac_item().items() if k != "collection"}]
    },
    "bbox missing": {"features": [stac_item(bbox=None)]},
    "bbox too short": {"features": [stac_item(bbox=[1, 2, 3])]},
    "bbox not numbers": {"features": [stac_item(bbox=["a", 1, 2, 3])]},
    "bbox boolean": {"features": [stac_item(bbox=[True, 1, 2, 3])]},
    "bbox out of range": {"features": [stac_item(bbox=[-200, 0, 0, 1])]},
    "bbox inverted": {"features": [stac_item(bbox=[0, 5, 1, 1])]},
    "no properties": {"features": [stac_item(properties=None)]},
    "links not a list": {"features": [], "links": {}},
    "next without href": {"features": [], "links": [{"rel": "next", "method": "GET"}]},
    "next with a PUT": {"features": [], "links": [nxt(method="PUT")]},
    "next POST without a body": {"features": [], "links": [nxt()]},
    "next POST with a string body": {"features": [], "links": [nxt(body="x")]},
}


@pytest.mark.parametrize("name", sorted(MALFORMED))
def test_a_malformed_response_fails_the_whole_search_and_returns_nothing(name: str):
    with pytest.raises(AcquisitionUnavailable):
        run(MALFORMED[name])


def test_a_late_bad_page_fails_the_search_instead_of_returning_the_good_ones():
    good = {"features": [stac_item(id="1")], "links": [nxt(body={"token": "t"})]}
    with pytest.raises(AcquisitionUnavailable):
        run(good, {"features": [stac_item(id="")]})


@pytest.mark.parametrize(
    "href",
    [
        "http://planetarycomputer.microsoft.com/api/stac/v1/search",
        "https://evil.example/api/stac/v1/search",
        "https://planetarycomputer.microsoft.com.evil.example/search",
        "https://planetarycomputer.microsoft.com@evil.example/search",
        "https://user:pw@planetarycomputer.microsoft.com/search",
        "https://planetarycomputer.microsoft.com:8443/search",
        "https://planetarycomputer.microsoft.com:notaport/search",
        "ftp://planetarycomputer.microsoft.com/search",
        "/api/stac/v1/search",
        "//evil.example/search",
        "",
    ],
)
def test_a_next_link_off_the_catalog_is_refused_before_it_is_requested(href: str):
    page = {"features": [stac_item()], "links": [nxt(href, body={"token": "t"})]}
    fake = Fake(page, {"features": []})
    with pytest.raises(AcquisitionUnavailable):
        cs.search_site(
            point_site(), "sentinel-2-l2a", "2022-10-01", "2022-10-31", transport=fake
        )
    assert len(fake.calls) == 1  # only the first, legitimate page was requested


def test_a_next_link_that_is_not_a_string_is_refused():
    page = {"features": [], "links": [{"rel": "next", "method": "GET", "href": 5}]}
    with pytest.raises(AcquisitionUnavailable):
        run(page)


def test_a_catalog_that_repeats_a_page_is_stopped():
    loop = {"features": [stac_item()], "links": [nxt(body={"token": "t"})]}
    with pytest.raises(AcquisitionUnavailable, match="repeated"):
        run(loop, loop, loop)


def test_too_many_pages_is_an_error_and_not_a_partial_result():
    pages = [
        {"features": [stac_item(id=str(i))], "links": [nxt(body={"token": str(i)})]}
        for i in range(5)
    ]
    with pytest.raises(AcquisitionUnavailable, match="partial result is not reported"):
        run(*pages, max_pages=3)


def test_too_many_items_is_an_error_and_not_a_partial_result():
    page = {"features": [stac_item(id=str(i)) for i in range(4)]}
    with pytest.raises(AcquisitionUnavailable, match="more items than the limit"):
        run(page, max_items=3)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"collection": "sentinel-1-grd"}, "unknown collection"),
        ({"start": "2023-01-01", "end": "2022-01-01"}, "start not after end"),
        ({"start": "soon"}, "ISO dates"),
        ({"end": None}, "ISO dates"),
        ({"page_limit": 0}, "page_limit"),
        ({"page_limit": 1001}, "page_limit"),
    ],
)
def test_a_bad_request_is_a_value_error_before_anything_is_sent(
    kwargs: dict[str, Any], message: str
):
    args = {
        "collection": "naip",
        "start": "2022-01-01",
        "end": "2022-12-31",
        "page_limit": 10,
    }
    args.update(kwargs)
    fake = Fake({"features": []})
    with pytest.raises(ValueError, match=message):
        cs.search_site(
            point_site(), args["collection"], args["start"], args["end"],
            transport=fake, page_limit=args["page_limit"],
        )  # fmt: skip
    assert fake.calls == []


def test_a_recording_must_be_the_right_document():
    good = recording()
    cases = [
        None,
        {**good, "schema_version": "x"},
        {**good, "catalog": "elsewhere"},
        {**good, "exchanges": []},
        {**good, "exchanges": [{"url": cs.SEARCH_URL}]},
        {**good, "exchanges": [{"url": cs.SEARCH_URL, "response": 3}]},
        {**good, "exchanges": [good["exchanges"][0], good["exchanges"][0]]},
    ]
    for bad in cases:
        with pytest.raises(AcquisitionUnavailable):
            cs.RecordedTransport.from_document(bad)


def test_a_replayed_response_cannot_be_changed_by_the_caller():
    transport = replay()
    first = recording()["exchanges"][0]
    got = transport(first["url"], first["body"])
    got["features"].clear()
    again = transport(first["url"], first["body"])
    assert len(again["features"]) == len(first["response"]["features"])


# --- the default transport, with the HTTP opener faked -----------------------------


class FakeResponse:
    def __init__(self, raw: bytes):
        self.raw = raw

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *exc: Any) -> None:
        return None

    def read(self, limit: int = -1) -> bytes:
        return self.raw if limit < 0 else self.raw[:limit]


class FakeOpener:
    def __init__(self, raw: bytes | Exception):
        self.raw = raw
        self.requests: list[Any] = []

    def open(self, request: Any, timeout: float | None = None) -> FakeResponse:
        self.requests.append((request, timeout))
        if isinstance(self.raw, Exception):
            raise self.raw
        return FakeResponse(self.raw)


@pytest.fixture
def opener(monkeypatch: pytest.MonkeyPatch):
    import urllib.request

    handlers: list[Any] = []
    holder: dict[str, FakeOpener] = {}

    def build(*given: Any) -> FakeOpener:
        handlers.extend(given)
        return holder["opener"]

    monkeypatch.setattr(urllib.request, "build_opener", build)
    monkeypatch.setattr(cs.time, "sleep", lambda s: None)

    def make(raw: bytes | Exception) -> tuple[FakeOpener, list[Any]]:
        holder["opener"] = FakeOpener(raw)
        return holder["opener"], handlers

    return make


def test_the_default_transport_posts_json_with_no_credentials(opener: Any):
    fake, _ = opener(b'{"features": []}')
    assert cs.urllib_transport(cs.SEARCH_URL, {"limit": 1}) == {"features": []}
    ((request, timeout),) = fake.requests
    assert request.get_method() == "POST" and request.full_url == cs.SEARCH_URL
    assert json.loads(request.data) == {"limit": 1} and timeout == cs.TIMEOUT_S
    names = {k.lower() for k in dict(request.header_items())}
    assert names == {"accept", "content-type", "user-agent"}


def test_the_default_transport_gets_without_a_body(opener: Any):
    fake, _ = opener(b"{}")
    cs.urllib_transport(f"{cs.SEARCH_URL}?p=2", None)
    ((request, _),) = fake.requests
    assert request.get_method() == "GET" and request.data is None


def test_the_default_transport_never_follows_a_redirect(opener: Any):
    _, handlers = opener(b"{}")
    cs.urllib_transport(cs.SEARCH_URL, None)
    (handler,) = handlers
    assert (
        handler().redirect_request(None, None, 302, "Found", {}, "https://evil/")
        is None
    )


@pytest.mark.parametrize(
    "url",
    [
        "http://planetarycomputer.microsoft.com/x",
        "https://evil.example/x",
        "file:///etc/passwd",
        "",
    ],
)
def test_the_default_transport_refuses_a_foreign_url_before_it_connects(
    opener: Any, url: str
):
    fake, _ = opener(b"{}")
    with pytest.raises(AcquisitionUnavailable):
        cs.urllib_transport(url, None)
    assert fake.requests == []


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[1, 2]",
        b"3",
        b"x" * (cs.MAX_RESPONSE_BYTES + 1),
        OSError("connection reset"),
        TimeoutError("slow"),
    ],
)
def test_the_default_transport_turns_every_failure_into_acquisition_unavailable(
    opener: Any, raw: Any
):
    opener(raw)
    with pytest.raises(AcquisitionUnavailable):
        cs.urllib_transport(cs.SEARCH_URL, None)


def test_an_http_error_is_acquisition_unavailable_and_leaks_no_url(opener: Any):
    import urllib.error

    opener(urllib.error.HTTPError(cs.SEARCH_URL + "?secret=1", 503, "no", {}, None))  # type: ignore[arg-type]
    with pytest.raises(AcquisitionUnavailable) as err:
        cs.urllib_transport(cs.SEARCH_URL, None)
    assert "secret" not in str(err.value) and "HTTPError" in str(err.value)


# --- import hygiene: the network lives in one module ------------------------------


def _modules_loaded_after(code: str) -> list[str]:
    out = subprocess.run(
        [sys.executable, "-c", code + "\nprint(','.join(sorted(sys.modules)))"],
        cwd=REPO, check=True, capture_output=True, text=True,
    ).stdout.strip()  # fmt: skip
    return out.split(",")


def test_the_core_modules_load_no_http_client_even_with_the_inventory_imported():
    loaded = _modules_loaded_after(
        "import sys\n"
        "import spiderweb.site_timeline.timeline, spiderweb.site_timeline.series\n"
        "import spiderweb.site_timeline.inventory, spiderweb.site_timeline.fixtures\n"
        "import spiderweb.site_timeline.adapters, spiderweb.site_timeline.metrics\n"
    )
    for name in (
        "urllib.request",
        "http.client",
        "ssl",
        "socket",
        "requests",
        "httpx",
        "urllib3",
    ):
        assert name not in loaded, name


def test_importing_the_catalog_reader_still_loads_no_http_client_until_it_is_used():
    loaded = _modules_loaded_after(
        "import sys\nimport spiderweb.site_timeline.catalog_stac\n"
    )
    for name in ("urllib.request", "http.client", "ssl", "socket", "requests", "httpx"):
        assert name not in loaded, name


def _imported_names(path: Path) -> set[str]:
    """Every module a file imports, by AST: a docstring naming one is not a hit."""
    tree = ast.parse(path.read_text())
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


NETWORK_MODULES = {"urllib", "http", "socket", "ssl", "requests", "httpx", "urllib3"}


def test_no_module_but_the_reader_imports_a_network_library_or_the_reader():
    package = REPO / "spiderweb/site_timeline"
    seen = 0
    for path in sorted(package.glob("*.py")):
        if path.name == "catalog_stac.py":
            continue
        seen += 1
        names = _imported_names(path)
        roots = {n.lstrip(".").split(".")[0] for n in names}
        assert not roots & NETWORK_MODULES, (path.name, roots & NETWORK_MODULES)
        assert not any("catalog_stac" in n for n in names), path.name
    assert seen >= 8  # the walk found the package, so the loop above was not vacuous


def test_the_reader_imports_its_network_client_only_inside_the_transport_function():
    """``urllib.parse`` is string handling, loads no socket code; the client does."""
    tree = ast.parse((REPO / "spiderweb/site_timeline/catalog_stac.py").read_text())
    top_level = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            top_level.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and not node.level:
            top_level.add(node.module or "")
    network_at_top = {
        name for name in top_level if name.split(".")[0] in NETWORK_MODULES
    }
    assert network_at_top == {"urllib.parse"}, network_at_top
    function = next(
        n for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "urllib_transport"
    )  # fmt: skip
    inside = {
        alias.name
        for node in ast.walk(function)
        if isinstance(node, ast.Import)
        for alias in node.names
    }
    assert inside == {"http.client", "urllib.error", "urllib.request"}, inside


def test_modules_that_import_the_reader_are_scripts_only():
    importers = []
    for root in (REPO / "spiderweb", REPO / "scripts"):
        for path in sorted(root.rglob("*.py")):
            if any("catalog_stac" in n for n in _imported_names(path)):
                importers.append(path.relative_to(REPO).as_posix())
    assert importers == ["scripts/build_scene_inventory.py"]


def _code_tokens(path: Path) -> dict[str, set[str]]:
    """Names, attributes and string literals in the code, with docstrings left out."""
    tree = ast.parse(path.read_text())
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef):
            first = node.body[0] if node.body else None
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    found: dict[str, set[str]] = {"names": set(), "attrs": set(), "strings": set()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            found["names"].add(node.id)
        elif isinstance(node, ast.Attribute):
            found["attrs"].add(node.attr)
        elif isinstance(node, ast.keyword) and node.arg:
            found["names"].add(node.arg)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docstrings:
                found["strings"].add(node.value.lower())
    return found


def test_the_reader_reads_no_environment_signs_nothing_and_holds_no_credential():
    found = _code_tokens(REPO / "spiderweb/site_timeline/catalog_stac.py")
    everything = found["names"] | found["attrs"] | found["strings"]
    for forbidden in (
        "environ", "getenv", "putenv", "write_text", "write_bytes", "write",
        "authorization", "bearer", "x-api-key", "api_key", "token", "sas", "sign",
        "signature", "cookie", "subscription-key",
    ):  # fmt: skip
        assert forbidden not in everything, forbidden
    # File I/O would be the builtin; ``opener.open`` is the HTTP opener's own method.
    assert "open" not in found["names"]
    assert "open" in found["attrs"]
    assert (
        "user-agent" in found["strings"]
    )  # string literals are seen, so this can fail


def test_nothing_is_written_by_searching_or_building(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.chdir(tmp_path)
    site = recorded_sites()[0]
    inv.build_site_inventory(site, {"naip": search_recorded(site, "naip")})
    assert list(tmp_path.iterdir()) == []


# --- the command ---------------------------------------------------------------------


def run_cli(*args: str, capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = cli.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def replay_args(*extra: str) -> list[str]:
    return [
        "--sites", str(RECORDING_SITES),
        "--catalog-fixture", str(RECORDING),
        "--start", WINDOW[0], "--end", WINDOW[1],
        "--page-limit", str(PAGE_LIMIT),
        "--now", NOW,
        *extra,
    ]  # fmt: skip


def test_the_command_replays_the_recording_and_prints_a_summary(
    capsys: pytest.CaptureFixture[str],
):
    code, out, err = run_cli(*replay_args(), capsys=capsys)
    assert code == 0 and err == ""
    summary = json.loads(out)
    assert summary["metadata_only"] is True and summary["pixels_fetched"] is False
    assert summary["adapter"] == "catalog-replay" and summary["wrote"] is None
    arroyo = summary["sites"][0]["collections"]
    assert arroyo["sentinel-2-l2a"]["ledger"]["admitted"] == 12
    assert arroyo["sentinel-2-l2a"]["admitted_by_year"] == {"2022": 12}
    assert arroyo["naip"]["ledger"]["admitted"] == 0


def test_the_command_writes_nothing_without_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    monkeypatch.chdir(tmp_path)
    assert run_cli(*replay_args(), capsys=capsys)[0] == 0
    assert list(tmp_path.iterdir()) == []


def test_the_command_writes_a_valid_document_and_refuses_to_replace_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    target = tmp_path / "out" / "inventory.json"
    assert run_cli(*replay_args("--out", str(target)), capsys=capsys)[0] == 0
    doc = json.loads(target.read_text())
    assert inv.validate_inventory(doc) == []
    assert doc["generated_at"] == NOW and doc["window"] == {
        "start": WINDOW[0],
        "end": WINDOW[1],
    }
    before = target.read_bytes()
    code, _, err = run_cli(*replay_args("--out", str(target)), capsys=capsys)
    assert code == 2 and "--overwrite" in err and target.read_bytes() == before
    assert (
        run_cli(*replay_args("--out", str(target), "--overwrite"), capsys=capsys)[0]
        == 0
    )
    assert target.read_bytes() == before  # deterministic


def test_the_printed_document_is_the_written_document(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    target = tmp_path / "i.json"
    run_cli(*replay_args("--out", str(target)), capsys=capsys)
    _, out, _ = run_cli(*replay_args("--print"), capsys=capsys)
    assert json.loads(out) == json.loads(target.read_text())


def test_an_open_ended_run_ends_on_the_day_given_by_now(
    capsys: pytest.CaptureFixture[str],
):
    args = [a for a in replay_args() if a not in ("--end", WINDOW[1])]
    args[args.index("--now") + 1] = "2022-10-31T08:00:00Z"
    code, out, _ = run_cli(*args, capsys=capsys)
    assert code == 0
    assert json.loads(out)["window"] == {"start": WINDOW[0], "end": "2022-10-31"}


def test_a_page_limit_the_catalog_would_refuse_is_rejected_input_not_an_outage(
    capsys: pytest.CaptureFixture[str],
):
    for bad in ("0", "1001", "-3"):
        args = replay_args()
        args[args.index("--page-limit") + 1] = bad
        code, out, err = run_cli(*args, capsys=capsys)
        assert (code, out) == (2, "") and "input rejected" in err, bad


def test_a_list_of_collections_may_have_spaces_and_any_order(
    capsys: pytest.CaptureFixture[str],
):
    code, out, _ = run_cli(
        *replay_args("--collections", " naip , sentinel-2-l2a "), capsys=capsys
    )
    assert code == 0
    assert set(json.loads(out)["sites"][0]["collections"]) == {
        "naip",
        "sentinel-2-l2a",
    }


def test_a_fixture_that_does_not_match_the_request_is_a_catalog_failure(
    capsys: pytest.CaptureFixture[str],
):
    code, _, err = run_cli(
        *replay_args("--cloud-cutoff", "20"), "--page-limit", "11", capsys=capsys
    )
    assert code == 3 and "catalog unavailable" in err and "no recorded exchange" in err


def test_a_collection_that_was_not_recorded_is_a_catalog_failure(
    capsys: pytest.CaptureFixture[str],
):
    code, _, err = run_cli(*replay_args("--end", "2022-11-30"), capsys=capsys)
    assert code == 3 and "no recorded exchange" in err


def test_a_narrower_collection_list_is_honoured(capsys: pytest.CaptureFixture[str]):
    code, out, _ = run_cli(*replay_args("--collections", "naip"), capsys=capsys)
    assert code == 0
    assert set(json.loads(out)["sites"][0]["collections"]) == {"naip"}


@pytest.mark.parametrize(
    "extra",
    [
        ["--collections", "sentinel-1-grd"],
        ["--collections", ""],
        ["--collections", "naip,naip"],
        ["--cloud-cutoff", "101"],
        ["--cloud-cutoff", "-1"],
    ],
)
def test_bad_options_are_rejected_before_any_search(
    extra: list[str], capsys: pytest.CaptureFixture[str]
):
    code, out, err = run_cli(*replay_args(*extra), capsys=capsys)
    assert code == 2 and out == "" and "input rejected" in err


def test_bad_inputs_are_rejected(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    for args in (
        ["--sites", str(tmp_path / "missing.json")],
        ["--sites", str(broken)],
        ["--catalog-fixture", str(broken)],
        ["--catalog-fixture", str(tmp_path / "missing.json")],
        ["--start", "soon"],
    ):
        merged = replay_args()
        index = merged.index(args[0])
        merged[index : index + 2] = args
        code, _, err = run_cli(*merged, capsys=capsys)
        assert code == 2 and "input rejected" in err, args


def test_exactly_one_source_is_required_and_neither_is_the_default(
    capsys: pytest.CaptureFixture[str],
):
    base = ["--sites", str(RECORDING_SITES), "--start", WINDOW[0]]
    with pytest.raises(SystemExit) as none_given:
        cli.main(base)
    assert none_given.value.code == 2
    with pytest.raises(SystemExit) as both_given:
        cli.main([*base, "--live", "--catalog-fixture", str(RECORDING)])
    assert both_given.value.code == 2
    capsys.readouterr()


def test_live_goes_through_the_reader_and_a_failure_is_exit_3(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    calls: list[str] = []

    def down(url: str, body: Any) -> dict[str, Any]:
        calls.append(url)
        raise AcquisitionUnavailable("catalog request failed: URLError")

    monkeypatch.setattr(cs, "urllib_transport", down)
    code, out, err = run_cli(
        "--sites",
        str(RECORDING_SITES),
        "--live",
        "--start",
        WINDOW[0],
        "--end",
        WINDOW[1],
        capsys=capsys,
    )
    assert code == 3 and out == "" and "catalog unavailable" in err
    assert calls == [cs.SEARCH_URL]  # failed on the first request: nothing partial


def test_live_runs_make_only_metadata_requests_to_the_catalog(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    seen: list[tuple[str, Any]] = []
    recorded = replay()

    def through(url: str, body: Any) -> dict[str, Any]:
        seen.append((url, body))
        return recorded(url, body)

    monkeypatch.setattr(cs, "urllib_transport", through)
    live = ["--sites", str(RECORDING_SITES), "--live", "--start", WINDOW[0]]
    live += ["--end", WINDOW[1], "--page-limit", str(PAGE_LIMIT), "--now", NOW]
    code, out, _ = run_cli(*live, capsys=capsys)
    assert code == 0 and json.loads(out)["adapter"] == "catalog-stac"
    assert seen and all(u.startswith(cs.STAC_BASE + "/search") for u, _ in seen)
    assert all(b is None or "limit" in b for _, b in seen)


# --- the nine-site list ---------------------------------------------------------------


def lmop_id(site: dict[str, Any]) -> str:
    assert site["external_site_id"].startswith("EPA_LMOP:2024-09:")
    return site["external_site_id"].rsplit(":", 1)[1]


def rule_id(authority_id: str) -> str:
    """aguayluz-pr's fid rule, restated: imports across repositories are forbidden."""
    key = "|".join(["landfill_site", "EPA_LMOP", authority_id])
    return "ent_" + hashlib.sha256(key.encode()).hexdigest()[:32]


def test_the_site_list_loads_and_has_nine_distinct_sites():
    rows = json.loads(SITE_LIST.read_text())
    sites = load_sites(rows)
    assert len(sites) == 9 and len({s.producer_entity_id for s in sites}) == 9
    assert {s.authority for s in sites} == {"EPA_LMOP"}
    assert all(s.is_coarse for s in sites)  # the registry declares no precision


def test_every_producer_entity_id_is_recomputed_from_the_registrys_own_rule():
    for row in json.loads(SITE_LIST.read_text()):
        assert row["producer_entity_id"] == rule_id(lmop_id(row)), row["name"]


def test_the_arroyo_id_is_the_one_the_timeline_tests_already_assumed():
    arroyo = next(
        r for r in json.loads(SITE_LIST.read_text()) if r["name"] == "Arroyo Landfill"
    )
    assert arroyo["producer_entity_id"] == ARROYO_ENT


def test_the_provenance_covers_the_listed_sites_and_names_what_the_hub_lacks():
    rows = json.loads(SITE_LIST.read_text())
    provenance = json.loads(PROVENANCE.read_text())
    assert [p["external_site_id"] for p in provenance["sites"]] == [
        r["external_site_id"] for r in rows
    ]
    for p, row in zip(provenance["sites"], rows, strict=True):
        assert p["lmop_landfill_id"] == lmop_id(row)
        assert (p["entity_review_status"], p["geometry_review_status"]) == (
            "accepted",
            "accepted",
        )
    absent = {
        p["municipality"]
        for p in provenance["sites"]
        if p["hub_snapshot_9092f70"] == "absent"
    }
    assert absent == {"Florida", "Vega Baja", "Isabela"}
    assert sum(p["hub_snapshot_9092f70"] == "present" for p in provenance["sites"]) == 6
    assert provenance["hub_snapshot"]["commit"] == "9092f70"
    assert provenance["hub_snapshot"]["landfill_site_rows"] == 20
    assert "not established" in provenance["hub_snapshot"]["note"]
    assert "no datum, method or precision" in provenance["coordinates"]


def test_the_recording_sites_are_entries_of_the_list_unchanged():
    listed = json.loads(SITE_LIST.read_text())
    for row in json.loads(RECORDING_SITES.read_text()):
        assert row in listed


def test_the_list_has_no_secret_url_or_path_in_it():
    for path in (SITE_LIST, PROVENANCE):
        text = path.read_text().lower()
        for needle in ("token", "password", "api_key", "/home/", "/tmp/", "@"):
            assert needle not in text, (path.name, needle)


# --- ordering and the UTC day ---------------------------------------------------------


def test_scenes_with_the_same_instant_are_ordered_by_id_and_exclusions_by_reason():
    scenes = [
        scene("z", "2022-06-01T00:00:00Z", 2.0),
        scene("y", "2022-06-01T00:00:00Z", 2.0),
        scene("q", "2022-06-02T00:00:00Z", 90.0),
        scene("p", "2022-06-03T00:00:00Z", 90.0),
        scene("r", None, 1.0),
    ]
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", scenes, 20.0)
    assert [r["scene_id"] for r in body["admitted_scenes"]] == ["y", "z"]
    assert body["excluded_scenes"] == [
        {"scene_id": "p", "reason": "CLOUD_COVER_ABOVE_CUTOFF"},
        {"scene_id": "q", "reason": "CLOUD_COVER_ABOVE_CUTOFF"},
        {"scene_id": "r", "reason": "UNDATED"},
    ]


def test_the_year_and_the_date_are_the_utc_ones_not_the_offsets():
    scenes = [
        # 23:30 at UTC-4 on 31 Dec 2022 is 03:30 UTC on 1 Jan 2023.
        scene("new-year", "2022-12-31T23:30:00-04:00", 1.0),
        # These two are the same UTC day, 2 Mar 2022, written two ways.
        scene("late", "2022-03-01T23:00:00-04:00", 1.0),
        scene("early", "2022-03-02T01:00:00Z", 1.0),
    ]
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", scenes, 20.0)
    assert body["per_year"] == {
        "2022": {"admitted_items": 2, "admitted_dates": 1},
        "2023": {"admitted_items": 1, "admitted_dates": 1},
    }
    assert inv.validate_inventory(built(scenes)) == []


# --- numbers that are not numbers, and the edges of every limit ---------------------


@pytest.mark.parametrize(
    "value", [float("nan"), float("inf"), float("-inf"), -0.1, 100.1, 250, -5]
)
def test_a_cloud_figure_that_is_not_a_percentage_stays_unknown(value: float):
    item = stac_item()
    item["properties"]["eo:cloud_cover"] = value
    _, (one,) = run({"features": [item]})
    assert one.cloud_cover_pct is None
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", [one])
    assert body["ledger"]["by_reason"] == {"CLOUD_COVER_UNKNOWN": 1}


@pytest.mark.parametrize("value", [0, 0.0, 100, 100.0, 37.5])
def test_the_ends_of_the_cloud_range_are_kept(value: float):
    item = stac_item()
    item["properties"]["eo:cloud_cover"] = value
    _, (one,) = run({"features": [item]})
    assert one.cloud_cover_pct == float(value)


def test_a_json_nan_in_a_real_response_is_read_as_unknown_not_as_clear_sky(opener: Any):
    raw = (
        b'{"features": [{"id": "x", "collection": "sentinel-2-l2a", '
        b'"bbox": [-66.5, 17.5, -65.5, 18.5], "properties": '
        b'{"datetime": "2022-10-01T00:00:00Z", "eo:cloud_cover": NaN, '
        b'"gsd": Infinity}}]}'
    )
    opener(raw)
    scenes = cs.search_site(
        point_site(), "sentinel-2-l2a", "2022-10-01", "2022-10-31",
        transport=cs.urllib_transport,
    )  # fmt: skip
    (one,) = scenes
    assert one.cloud_cover_pct is None and one.resolution_m is None
    text = inv.to_json(built([one]))
    assert "NaN" not in text and "Infinity" not in text
    json.loads(text)


@pytest.mark.parametrize("key", ["guardrails", "prohibited_outputs", "limits"])
@pytest.mark.parametrize("bad", [5, None, "abc", {}, 1.5])
def test_the_validator_reports_a_wrongly_typed_list_instead_of_raising(
    key: str, bad: Any
):
    doc = built()
    doc[key] = bad
    assert any(key in problem for problem in inv.validate_inventory(doc))


@pytest.mark.parametrize("cloud", [float("nan"), float("inf"), -1, 101])
def test_the_validator_refuses_an_admitted_scene_without_a_valid_percentage(
    cloud: float,
):
    doc = built()
    _row(doc, "c")["cloud_cover_pct"] = cloud
    assert any("valid cloud cover" in p for p in inv.validate_inventory(doc))


def test_a_response_of_exactly_the_size_limit_is_read_and_one_more_byte_is_refused(
    opener: Any, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(cs, "MAX_RESPONSE_BYTES", 200)

    def padded(size: int) -> bytes:
        return b'{"features": []' + b" " * (size - 16) + b"}"

    assert len(padded(200)) == 200
    opener(padded(200))
    assert cs.urllib_transport(cs.SEARCH_URL, None) == {"features": []}
    opener(padded(201))
    with pytest.raises(AcquisitionUnavailable, match="larger than the limit"):
        cs.urllib_transport(cs.SEARCH_URL, None)


def test_the_transport_pauses_after_every_request(
    opener: Any, monkeypatch: pytest.MonkeyPatch
):
    opener(b"{}")
    slept: list[float] = []
    monkeypatch.setattr(cs.time, "sleep", slept.append)
    cs.urllib_transport(cs.SEARCH_URL, None)
    assert slept == [cs.PAUSE_S] and cs.PAUSE_S > 0


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (b"not json", "not JSON"),
        (b"[1, 2]", "not an object"),
        (ValueError("bad"), "request failed: ValueError"),
        (OSError("reset"), "request failed: OSError"),
    ],
)
def test_the_transports_failures_say_what_failed(opener: Any, raw: Any, message: str):
    opener(raw)
    with pytest.raises(AcquisitionUnavailable, match=message):
        cs.urllib_transport(cs.SEARCH_URL, None)


@pytest.mark.parametrize(
    "bbox",
    [[0, -91, 1, 0], [0, 0, 1, 91], [0, 0, 181, 1], [5, 0, 1, 1], [0, 0, 1, 2, 3]],
)
def test_a_bbox_outside_the_globe_or_inverted_or_oversized_is_refused(bbox: Any):
    with pytest.raises(AcquisitionUnavailable):
        run({"features": [stac_item(bbox=bbox)]})


@pytest.mark.parametrize("bbox", [[-180, -90, 180, 90], [-66, 18, -66, 18]])
def test_the_whole_globe_and_a_single_point_are_valid_boxes(bbox: Any):
    _, (one,) = run({"features": [stac_item(bbox=bbox)]})
    assert one.bbox == tuple(float(v) for v in bbox)


def test_a_blank_item_id_is_refused():
    with pytest.raises(AcquisitionUnavailable, match="no id"):
        run({"features": [stac_item(id="   ")]})


def test_an_item_id_is_quoted_in_the_derived_source_link():
    _, (one,) = run({"features": [stac_item(id="a/b c?d")]})
    assert one.source_uri == (
        f"{cs.STAC_BASE}/collections/sentinel-2-l2a/items/a%2Fb%20c%3Fd"
    )


def test_exactly_the_item_limit_and_exactly_the_page_limit_are_allowed():
    run({"features": [stac_item(id=str(i)) for i in range(3)]}, max_items=3)
    pages = [
        {"features": [stac_item(id="1")], "links": [nxt(body={"token": "1"})]},
        {"features": [stac_item(id="2")], "links": [nxt(body={"token": "2"})]},
        {"features": [stac_item(id="3")]},
    ]
    _, scenes = run(*pages, max_pages=3)
    assert [s.scene_id for s in scenes] == ["1", "2", "3"]


def test_the_item_limit_counts_across_pages():
    first = {"features": [stac_item(id="1")], "links": [nxt(body={"token": "t"})]}
    second = {"features": [stac_item(id="2"), stac_item(id="3")]}
    with pytest.raises(AcquisitionUnavailable, match="more items than the limit"):
        run(first, second, max_items=2)


def test_a_next_link_with_no_method_or_a_lowercase_one_is_a_get():
    for link in (
        {"rel": "next", "href": f"{cs.SEARCH_URL}?p=2"},
        nxt(f"{cs.SEARCH_URL}?p=2", "get"),
    ):
        fake, _ = run({"features": [], "links": [link]}, {"features": []})
        assert fake.calls[1] == (f"{cs.SEARCH_URL}?p=2", None)


def test_only_a_next_link_is_followed_and_other_links_are_not_even_checked():
    page = {
        "features": [stac_item()],
        "links": [
            {"rel": "self", "href": "https://evil.example/self"},
            {"rel": "root", "href": 5},
            "not even an object",
        ],
    }
    fake, scenes = run(page)
    assert len(scenes) == 1 and len(fake.calls) == 1


def test_merge_means_the_value_true_and_nothing_that_merely_looks_true():
    for merge in ("true", 1, "yes", None):
        first = {"features": [], "links": [nxt(body={"token": "t"}, merge=merge)]}
        fake, _ = run(first, {"features": []})
        assert fake.calls[1][1] == {"token": "t"}, merge


def test_a_window_may_be_one_day_and_the_page_limit_may_be_one_or_one_thousand():
    one_day = cs.search_body(point_site(), "naip", "2022-10-05", "2022-10-05", 1)
    assert one_day["datetime"] == "2022-10-05T00:00:00Z/2022-10-05T23:59:59Z"
    assert one_day["limit"] == 1
    assert (
        cs.search_body(point_site(), "naip", "2022-10-05", "2022-10-06", 1000)["limit"]
        == 1000
    )


def test_the_window_is_whole_utc_days_whatever_time_of_day_is_given():
    body = cs.search_body(
        point_site(), "naip", "2022-10-05T13:45:00Z", "2022-10-06T01:02:03Z", 10
    )
    assert body["datetime"] == "2022-10-05T00:00:00Z/2022-10-06T23:59:59Z"


def test_the_search_box_is_rounded_to_six_decimals_and_no_further():
    site = Site(
        external_site_id="TEST:2",
        producer_entity_id=ARROYO_ENT,
        name="Fine coordinates",
        lat=18.123456789,
        lon=-66.987654321,
    )
    box = cs.search_body(site, "naip", "2022-10-05", "2022-10-06", 10)["bbox"]
    assert box == [
        round(-66.987654321 - 0.02, 6),
        round(18.123456789 - 0.02, 6),
        round(-66.987654321 + 0.02, 6),
        round(18.123456789 + 0.02, 6),
    ]
    assert any(round(v, 3) != v for v in box)  # six places are kept, not three


# --- an independent review's findings: what escaped, what was only claimed ------------


@pytest.mark.parametrize("field", ["eo:cloud_cover", "gsd"])
def test_an_integer_too_large_for_a_float_is_an_unknown_number_not_a_crash(field: str):
    item = stac_item()
    item["properties"][field] = 10**400
    _, (one,) = run({"features": [item]})
    assert (
        one.cloud_cover_pct is None
        if field == "eo:cloud_cover"
        else one.resolution_m is None
    )


def test_an_integer_too_large_for_a_float_in_a_bbox_fails_the_search_closed():
    item = stac_item()
    item["bbox"] = [-66.5, 17.5, -65.5, 10**400]
    with pytest.raises(AcquisitionUnavailable, match="no usable bbox"):
        run({"features": [item]})


@pytest.mark.parametrize(
    "stamp", ["0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00"]
)
def test_a_timestamp_datetime_cannot_hold_is_undated_not_a_crash(stamp: str):
    item = stac_item()
    item["properties"]["datetime"] = stamp
    _, (one,) = run({"features": [item]})
    assert one.acquired_at is None
    body = inv.build_collection_inventory(point_site(), "sentinel-2-l2a", [one])
    assert body["ledger"]["by_reason"] == {"UNDATED": 1}


@pytest.mark.parametrize(
    "stamp", ["0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00"]
)
def test_the_validator_reports_a_timestamp_datetime_cannot_hold_instead_of_raising(
    stamp: str,
):
    doc = built()
    doc["generated_at"] = stamp
    doc["window"]["end"] = stamp
    _row(doc, "c")["acquired_at"] = stamp
    problems = inv.validate_inventory(doc)
    assert any("generated_at" in p for p in problems)
    assert any("window" in p for p in problems)
    assert any("no acquisition time" in p for p in problems)
    with pytest.raises(ValueError, match="ISO dates"):
        cs.search_body(point_site(), "naip", stamp, "2022-10-31", 10)


def test_a_search_start_cannot_be_a_timestamp_datetime_cannot_hold():
    with pytest.raises(ValueError, match="ISO dates"):
        cs.search_body(
            point_site(), "naip", "9999-12-31T23:59:59-05:00", "2022-10-31", 10
        )


def _incomplete_read() -> Exception:
    import http.client

    return http.client.IncompleteRead(b"abc", 10)


def _bad_status_line() -> Exception:
    import http.client

    return http.client.BadStatusLine("garbage")


def _line_too_long() -> Exception:
    import http.client

    return http.client.LineTooLong("header line")


def _cannot_send() -> Exception:
    import http.client

    return http.client.CannotSendRequest()


@pytest.mark.parametrize(
    "raw",
    [
        _incomplete_read,
        _bad_status_line,
        _line_too_long,
        _cannot_send,
    ],
)
def test_an_http_client_error_that_is_not_an_oserror_is_acquisition_unavailable(
    opener: Any, raw: Any
):
    import http.client

    error = raw()
    assert not isinstance(error, OSError) and isinstance(
        error, http.client.HTTPException
    )
    opener(error)
    with pytest.raises(AcquisitionUnavailable, match="catalog request failed"):
        cs.urllib_transport(cs.SEARCH_URL, None)


def test_deeply_nested_json_is_not_json_the_reader_accepts(opener: Any):
    opener(b"[" * 100_000)
    with pytest.raises(AcquisitionUnavailable, match="not JSON"):
        cs.urllib_transport(cs.SEARCH_URL, None)


def test_the_command_exits_3_not_with_a_traceback_when_a_connection_drops_mid_body(
    opener: Any, capsys: pytest.CaptureFixture[str], tmp_path: Path
):
    opener(_incomplete_read())
    code, out, err = run_cli(
        "--sites", str(RECORDING_SITES), "--live", "--start", WINDOW[0],
        "--end", WINDOW[1], "--collections", "naip", "--now", NOW,
        capsys=capsys,
    )  # fmt: skip
    assert (code, out) == (3, "") and "catalog unavailable" in err


def test_the_default_transport_reads_at_most_one_byte_past_the_limit(opener: Any):
    fake, _ = opener(b'{"features": []}')
    seen: list[int] = []
    original = FakeResponse.read

    def spy(self: Any, limit: int = -1) -> bytes:
        seen.append(limit)
        return original(self, limit)

    FakeResponse.read = spy  # type: ignore[method-assign]
    try:
        cs.urllib_transport(cs.SEARCH_URL, None)
    finally:
        FakeResponse.read = original  # type: ignore[method-assign]
    assert seen == [cs.MAX_RESPONSE_BYTES + 1]


@pytest.mark.parametrize(
    "url",
    [
        "https://planetarycomputer.microsoft.com/api/sas/v1/token/naip",
        "https://planetarycomputer.microsoft.com/api/sas/v1/sign?href=https://x",
        "https://planetarycomputer.microsoft.com/api/stac/v1/collections/naip",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search/extra",
        "https://planetarycomputer.microsoft.com/",
        "https://planetarycomputer.microsoft.com",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search#frag",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search\n",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search\t?x=1",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search ",
        "https://planetarycomputer.microsoft.com\x00/api/stac/v1/search",
        5,
        None,
    ],
)
def test_only_the_search_path_of_the_catalog_may_be_contacted(url: Any):
    with pytest.raises(AcquisitionUnavailable):
        cs._check_url(url)


@pytest.mark.parametrize(
    "url",
    [
        cs.SEARCH_URL,
        cs.SEARCH_URL + "?collections=sentinel-2-l2a",
        cs.SEARCH_URL + "?collections=naip&token=opaque-paging-cursor",
    ],
)
def test_the_search_path_with_a_query_is_allowed_as_the_catalog_pages_with_one(
    url: str,
):
    cs._check_url(url)  # does not raise


def test_a_next_link_to_another_endpoint_of_the_host_is_refused_and_never_requested():
    sas = "https://planetarycomputer.microsoft.com/api/sas/v1/token/naip"
    link = nxt(href=sas, body={"token": "t"})
    fake = Fake({"features": [], "links": [link]}, {"features": []})
    with pytest.raises(AcquisitionUnavailable, match="search path"):
        cs.search_site(
            point_site(), "sentinel-2-l2a", "2022-10-01", "2022-10-31", transport=fake
        )
    assert [url for url, _ in fake.calls] == [cs.SEARCH_URL]


def test_a_search_that_outlasts_its_wall_clock_budget_is_an_error_not_a_partial_result(
    monkeypatch: pytest.MonkeyPatch,
):
    clock = iter([0.0, 1.0, cs.MAX_SEARCH_S + 5.0, cs.MAX_SEARCH_S + 6.0])
    monkeypatch.setattr(cs.time, "monotonic", lambda: next(clock))
    page = {"features": [stac_item()], "links": [nxt(body={"token": "t"})]}
    other = {"features": [stac_item(id="B")], "links": [nxt(body={"token": "u"})]}
    fake = Fake(page, other, {"features": []})
    with pytest.raises(AcquisitionUnavailable, match="longer than"):
        cs.search_site(
            point_site(), "sentinel-2-l2a", "2022-10-01", "2022-10-31", transport=fake
        )
    assert len(fake.calls) == 1  # the second page was never requested


def test_a_scene_built_with_a_cloud_figure_that_is_not_a_percentage_is_refused():
    for bad in (float("nan"), float("inf"), -1.0, 100.5, True, "5"):
        with pytest.raises(ValueError, match="cloud_cover_pct"):
            scene("x", "2022-01-01T00:00:00Z", bad)  # type: ignore[arg-type]
    for good in (None, 0, 0.0, 100, 100.0, 12.5):
        scene("x", "2022-01-01T00:00:00Z", good)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("platform", "https://x.blob.core.windows.net/a.tif?sv=1&sig=SECRET"),
        ("instrument", "https://a/b?sig=1"),
        ("scene_id", "https://x.example/a.tif"),
        ("scene_id", "tile?sig=abc"),
        ("platform", "a;token=abc"),
        ("platform", "x&key=1"),
    ],
)
def test_a_string_that_looks_like_a_url_or_a_signed_query_is_rejected_wherever_it_sits(
    field: str, value: str
):
    doc = built(
        [scene("c", "2022-08-10T15:00:00Z", 5.0, **{field: value})]
        if field != "scene_id"
        else [scene(value, "2022-08-10T15:00:00Z", 5.0)]
    )
    assert any(
        "looks like a URL or a signed query" in p for p in inv.validate_inventory(doc)
    )


def test_a_plain_scene_id_with_an_equals_sign_in_it_is_not_taken_for_a_signed_query():
    assert (
        inv.validate_inventory(
            built([scene("S2A_MSIL2A_T19QHA=1", "2022-08-10T15:00:00Z", 5.0)])
        )
        == []
    )


@pytest.mark.parametrize(
    "key",
    [
        "signature",
        "sig",
        "url",
        "signed_url",
        "sas",
        "secret",
        "password",
        "credentials",
    ],
)
def test_more_names_of_a_secret_or_a_link_are_forbidden_keys(key: str):
    doc = built()
    doc["sites"][0]["collections"]["sentinel-2-l2a"][key] = "x"
    assert any("forbidden key" in p and key in p for p in inv.validate_inventory(doc))


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://user:pw@planetarycomputer.microsoft.com/api/stac/v1/search",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search?sig=1",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search#x",
        "http://planetarycomputer.microsoft.com/api/stac/v1/search",
        "https://planetarycomputer.microsoft.com/api/stac/v1/search x",
        "https://@planetarycomputer.microsoft.com/api/stac/v1/search",
        "https://",
        "https:///api/stac/v1/search",
        "",
        None,
        5,
    ],
)
def test_the_catalog_endpoint_must_be_a_plain_https_url(endpoint: Any):
    doc = built()
    doc["catalog"]["endpoint"] = endpoint
    assert any("plain https endpoint" in p for p in inv.validate_inventory(doc))


def test_the_real_endpoint_and_an_explicit_port_are_accepted():
    doc = built()
    assert inv.validate_inventory(doc) == []
    doc["catalog"][
        "endpoint"
    ] = "https://planetarycomputer.microsoft.com:443/api/stac/v1/search"
    assert inv.validate_inventory(doc) == []


@pytest.mark.parametrize("where", ["admitted", "excluded", "considered"])
@pytest.mark.parametrize("kind", ["bool", "float"])
def test_a_ledger_count_that_is_true_or_a_float_is_not_the_integer_it_resembles(
    where: str, kind: str
):
    # One admitted scene, nothing excluded: considered == admitted == 1, excluded == 0.
    # So True equals 1, False equals 0 and 1.0 equals 1 under a plain ``==``.
    doc = built([scene("only", "2022-08-10T15:00:00Z", 5.0)])
    assert inv.validate_inventory(doc) == []
    ledger = doc["sites"][0]["collections"]["sentinel-2-l2a"]["ledger"]
    assert (ledger["considered"], ledger["admitted"], ledger["excluded"]) == (1, 1, 0)
    ledger[where] = bool(ledger[where]) if kind == "bool" else float(ledger[where])
    assert any(where in p for p in inv.validate_inventory(doc)), (where, kind)


def test_by_reason_and_per_year_counts_are_compared_as_json_too():
    doc = built(
        [
            scene("only", "2022-08-10T15:00:00Z", 5.0),
            scene("late", "2022-08-11T15:00:00Z", 99.0),
        ]
    )
    body = doc["sites"][0]["collections"]["sentinel-2-l2a"]
    assert inv.validate_inventory(doc) == [] and body["ledger"]["by_reason"] == {
        "CLOUD_COVER_ABOVE_CUTOFF": 1
    }
    body["ledger"]["by_reason"] = {"CLOUD_COVER_ABOVE_CUTOFF": True}
    assert any("by_reason" in p for p in inv.validate_inventory(doc))
    body["ledger"]["by_reason"] = {"CLOUD_COVER_ABOVE_CUTOFF": 1}
    body["per_year"]["2022"]["admitted_items"] = True
    assert any("per_year" in p for p in inv.validate_inventory(doc))
    body["per_year"]["2022"]["admitted_items"] = 1.0
    assert any("per_year" in p for p in inv.validate_inventory(doc))


def test_the_interim_note_names_both_modules_and_cannot_be_dropped():
    doc = built()
    assert (
        "catalog_stac.py" in doc["interim_acquisition_note"]
        and "adapters.py" in doc["interim_acquisition_note"]
    )
    assert doc["interim_acquisition_note"] == inv.INVENTORY_INTERIM_NOTE
    doc["interim_acquisition_note"] = "adapters.py is the single seam to replace."
    assert any("interim_acquisition_note" in p for p in inv.validate_inventory(doc))
    del doc["interim_acquisition_note"]
    assert any("interim_acquisition_note" in p for p in inv.validate_inventory(doc))


def test_the_same_scenes_give_the_same_document_in_whatever_order_they_arrive():
    first = scene("dup", "2022-08-10T15:00:00Z", 5.0, platform="one")
    second = scene("dup", "2022-08-12T15:00:00Z", 3.0, platform="two")
    other = scene("other", "2022-09-01T15:00:00Z", 1.0)
    forward = built([first, second, other])
    backward = built([other, second, first])
    assert inv.to_json(forward) == inv.to_json(backward)
    body = forward["sites"][0]["collections"]["sentinel-2-l2a"]
    assert body["ledger"]["by_reason"] == {"DUPLICATE_SCENE_ID": 1}
    assert [
        r["platform"] for r in body["admitted_scenes"] if r["scene_id"] == "dup"
    ] == ["one"]


@pytest.mark.parametrize(
    ("args", "window"),
    [
        (
            ["--start", "2022-10-01T23:00:00-05:00", "--end", "2022-10-31"],
            ("2022-10-02", "2022-10-31"),
        ),
        (
            ["--start", "2022-10-01", "--end", "2022-10-31T10:00:00+14:00"],
            ("2022-10-01", "2022-10-30"),
        ),
        (
            ["--start", "2022-10-01T12:00:00Z", "--end", "2022-10-31T00:00:00Z"],
            ("2022-10-01", "2022-10-31"),
        ),
    ],
)
def test_the_document_records_the_utc_days_that_were_searched(
    args: list[str],
    window: tuple[str, str],
    capsys: pytest.CaptureFixture[str],
    opener: Any,
):
    opener(b'{"features": []}')
    code, out, _ = run_cli(
        "--sites", str(RECORDING_SITES), "--live", *args,
        "--collections", "naip", "--now", NOW, "--print",
        capsys=capsys,
    )  # fmt: skip
    assert code == 0
    assert json.loads(out)["window"] == {"start": window[0], "end": window[1]}


@pytest.mark.parametrize(
    ("now", "end"),
    [
        ("2022-10-31T20:00:00-05:00", "2022-11-01"),  # 01:00Z on 1 November
        ("2022-10-31T08:00:00+14:00", "2022-10-30"),  # 18:00Z on 30 October
        ("2022-10-31T23:59:59Z", "2022-10-31"),
    ],
)
def test_an_open_ended_run_ends_on_the_utc_day_of_now_even_with_an_offset(
    now: str, end: str, capsys: pytest.CaptureFixture[str], opener: Any
):
    opener(b'{"features": []}')
    code, out, _ = run_cli(
        "--sites", str(RECORDING_SITES), "--live", "--start", "2022-10-01",
        "--collections", "naip", "--now", now, "--print",
        capsys=capsys,
    )  # fmt: skip
    assert code == 0
    assert json.loads(out)["window"] == {"start": "2022-10-01", "end": end}


def test_a_start_or_end_that_is_not_a_date_is_rejected_input(
    capsys: pytest.CaptureFixture[str],
):
    for flag, value in (
        ("--start", "last week"),
        ("--end", "9999-12-31T23:59:59-05:00"),
    ):
        args = replay_args()
        args[args.index(flag) + 1] = value
        code, out, err = run_cli(*args, capsys=capsys)
        assert (code, out) == (2, "") and "input rejected" in err, flag


def test_an_output_path_that_cannot_be_written_is_a_clean_failure_not_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    code, out, err = run_cli(
        *replay_args("--out", str(blocker / "inventory.json")), capsys=capsys
    )
    assert code == 2 and "could not write" in err
    assert blocker.read_text() == "x"


# --- the only test that would reach the catalog ------------------------------------


@pytest.mark.integration
def test_live_catalog_returns_metadata_for_one_site_and_one_month():
    """Run with ``pytest -m integration``: anonymous, metadata only, one search."""
    site = recorded_sites()[0]
    scenes = cs.search_site(site, "naip", "2022-10-01", "2022-10-31", page_limit=10)
    assert scenes and all(isinstance(s, inv.CatalogScene) for s in scenes)
    assert all(s.collection == "naip" and s.source_uri for s in scenes)
