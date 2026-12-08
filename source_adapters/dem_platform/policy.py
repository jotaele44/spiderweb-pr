"""Merge policy for DEM sources by acquisition platform.

Sources measured by different platforms see different surfaces (radar
scattering surface, optical first surface, lidar bare earth, sonar seafloor), at
different epochs and on different vertical datums. They are kept as separate
layers unless the selection is one verified platform class, one surface model
and one declared vertical datum. Compiled products are never merged with others
as if they were independent measurements.

Two products on one leveled datum can still differ by how they reached it: a
lidar survey turns GNSS ellipsoidal heights into PRVD02 heights through a hybrid
geoid model, and the 2018 and D24 surveys used different ones (GEOID12B and
GEOID18). Such products stay in one group but as separate layers, one per geoid
realization, so their difference can be measured before anything is merged.

The same holds across time. Products whose collection windows do not overlap
measured different surfaces even on one platform, datum and geoid: the 2016 and
2018 lidar point clouds bracket Hurricane Maria. They stay in one group with one
layer per collection epoch, and the result names any registered event (the
catalog's ``events``) that falls between the windows.

Independence for corroboration is decided on canonical acquisition roots, not on
platform names: NASA's records call the same 2000 Shuttle flight STS-99
(SRTMGL1) and OV-105 (NASADEM).
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import asdict, dataclass
from typing import Iterable, Mapping, Sequence

from .catalog import roots_of

UNDECLARED_DATUMS = frozenset({"undeclared"})
UNDECLARED_GEOID = "undeclared"
UNDATED_EPOCH = "undated"
DEPENDENCY_KINDS = ("measurement", "fill")


def geoid_of(product: Mapping) -> str:
    return product.get("geoid_model") or UNDECLARED_GEOID


def _bound(value: object, *, end: bool) -> dt.date | None:
    """A window bound as a date. A bare year or year-month spans the whole period."""
    if value in (None, ""):
        return None
    text = str(value).strip()
    if re.fullmatch(r"\d{4}", text):
        return dt.date(int(text), 12, 31) if end else dt.date(int(text), 1, 1)
    if re.fullmatch(r"\d{4}-\d{2}", text):
        year, month = int(text[:4]), int(text[5:7])
        return dt.date(year, month, calendar.monthrange(year, month)[1] if end else 1)
    return dt.date.fromisoformat(text[:10])


def epoch_of(product: Mapping) -> tuple[dt.date, dt.date] | None:
    """The product's collection window as (start, end) dates, or None when it has none."""
    window = product.get("acquisition_window") or {}
    start, end = _bound(window.get("start"), end=False), _bound(window.get("end"), end=True)
    if start is None and end is None:
        return None
    return (start or end, end or start)


def _label(window: tuple[dt.date, dt.date] | None) -> str:
    return UNDATED_EPOCH if window is None else f"{window[0].isoformat()}..{window[1].isoformat()}"


def epoch_layers(products: Sequence[Mapping]) -> list[dict[str, object]]:
    """Products grouped into collection epochs: overlapping windows join one layer.

    Each layer has a ``label`` (``start..end``, or ``undated``), its ``window`` and its
    ``source_ids``. Dated layers come first, oldest first.
    """
    windows = [(epoch_of(p), p["source_id"]) for p in products]
    dated = sorted(((w, sid) for w, sid in windows if w), key=lambda x: (x[0][0], x[0][1], x[1]))
    layers: list[dict[str, object]] = []
    for window, sid in dated:
        if layers and window[0] <= layers[-1]["window"][1]:
            last = layers[-1]
            last["window"] = (last["window"][0], max(last["window"][1], window[1]))
            last["source_ids"].append(sid)
        else:
            layers.append({"window": window, "source_ids": [sid]})
    undated = [sid for w, sid in windows if w is None]
    if undated:
        layers.append({"window": None, "source_ids": undated})
    for layer in layers:
        layer["label"] = _label(layer["window"])
        layer["source_ids"] = tuple(layer["source_ids"])
    return layers


def events_between(earlier: tuple[dt.date, dt.date], later: tuple[dt.date, dt.date],
                   events: Sequence[Mapping]) -> list[Mapping]:
    """Registered events dated after the earlier window ends and before the later one starts."""
    return [e for e in events if earlier[1] < _bound(e["date"], end=False) < later[0]]


def _epoch_note(layers: Sequence[Mapping], events: Sequence[Mapping]) -> str:
    dated = [layer for layer in layers if layer["window"] is not None]
    parts = []
    if len(dated) > 1:
        labels = [layer["label"] for layer in dated]
        parts.append("collection windows " + (" and ".join(labels) if len(labels) == 2 else ", ".join(labels))
                     + " do not overlap")
        for a, b in zip(dated, dated[1:]):
            found = events_between(a["window"], b["window"], events)
            if found:
                names = " and ".join(f"{e['name']} ({e['date']})" for e in found)
                where = "between them" if len(dated) == 2 else f"between {a['label']} and {b['label']}"
                parts.append(f"{names} {'falls' if len(found) == 1 else 'fall'} {where}")
    undated = [sid for layer in layers if layer["window"] is None for sid in layer["source_ids"]]
    if undated:
        parts.append(f"{', '.join(undated)} {'has' if len(undated) == 1 else 'have'} no collection window and "
                     "cannot be placed in time")
    return "; ".join(parts) + ": keep one layer per collection epoch and difference them before any merge"


@dataclass(frozen=True)
class PlatformPolicyResult:
    source_ids: tuple[str, ...]
    platform_classes: tuple[str, ...]
    surface_models: tuple[str, ...]
    vertical_datums: tuple[str, ...]
    merge_policy: str
    review_status: str
    reasons: tuple[str, ...]
    geoid_models: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    separated_by: tuple[str, ...] = ()
    epochs: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {k: list(v) if isinstance(v, tuple) else v for k, v in asdict(self).items()}


def evaluate_platform_mix(products: Sequence[Mapping], events: Sequence[Mapping] = ()) -> PlatformPolicyResult:
    """Merge policy for a selection of catalog products.

    ``events`` are the catalog's registered disturbances; any that fall between two
    collection windows are named in the result's notes.
    """
    ids = tuple(p["source_id"] for p in products)
    classes = tuple(sorted({p["platform_class"] for p in products}))
    surfaces = tuple(sorted({p["surface_model"] for p in products}))
    datums = tuple(sorted({p["vertical_datum"] for p in products}))
    geoids = tuple(sorted({geoid_of(p) for p in products}))
    if not products:
        return PlatformPolicyResult((), (), (), (), "no_sources", "review_required", ("no sources selected",))

    reasons: list[str] = []
    for p in products:
        if p["platform_status"] != "verified":
            reasons.append(f"{p['source_id']}: platform not verified from provider metadata")
        if p["vertical_datum"] in UNDECLARED_DATUMS:
            reasons.append(f"{p['source_id']}: vertical datum undeclared")
    if len(products) > 1:
        compiled = [p["source_id"] for p in products if p["platform_class"] == "compiled"]
        if compiled:
            reasons.append("compiled products cannot be merged as independent measurements: " + ", ".join(compiled))
        if len(classes) > 1:
            reasons.append("mixed platform classes: " + ", ".join(classes))
        if len(surfaces) > 1:
            reasons.append("mixed surface models: " + ", ".join(surfaces))
        if len(datums) > 1:
            reasons.append("mixed vertical datums: " + ", ".join(datums))

    layers = epoch_layers(products)
    epochs = tuple(layer["label"] for layer in layers)
    if reasons:
        return PlatformPolicyResult(ids, classes, surfaces, datums, "separate_layers_until_harmonization", "review_required",
                                    tuple(reasons), geoids, epochs=epochs)
    if len(products) > 1:
        separated_by, notes = [], []
        if len(geoids) > 1:
            separated_by.append("geoid_model")
            notes.append(f"{datums[0]} realized with {', '.join(geoids)}: keep one layer per geoid realization "
                         "and difference them before any merge")
        if len(layers) > 1:
            separated_by.append("acquisition_window")
            notes.append(_epoch_note(layers, events))
        if separated_by:
            return PlatformPolicyResult(ids, classes, surfaces, datums, "same_group_separate_layers", "pass", (), geoids,
                                        tuple(notes), tuple(separated_by), epochs)
    policy = "single_source" if len(products) == 1 else "same_platform_class_same_surface_same_datum"
    return PlatformPolicyResult(ids, classes, surfaces, datums, policy, "pass", (), geoids, epochs=epochs)


def layer_groups(products: Sequence[Mapping]) -> dict[tuple[str, str, str], dict[tuple[str, str], tuple[str, ...]]]:
    """Group products by (platform class, surface model, vertical datum).

    Within a group there is one layer per (geoid realization, collection epoch); epochs
    are the overlapping-window layers of that group.
    """
    members: dict[tuple[str, str, str], list[Mapping]] = {}
    for p in products:
        members.setdefault((p["platform_class"], p["surface_model"], p["vertical_datum"]), []).append(p)
    out = {}
    for key, group in sorted(members.items()):
        epoch_by_id = {sid: layer["label"] for layer in epoch_layers(group) for sid in layer["source_ids"]}
        layers: dict[tuple[str, str], list[str]] = {}
        for p in group:
            layers.setdefault((geoid_of(p), epoch_by_id[p["source_id"]]), []).append(p["source_id"])
        out[key] = {k: tuple(ids) for k, ids in sorted(layers.items())}
    return out


def shared_acquisition_roots(a: Mapping, b: Mapping, kinds: Iterable[str] = DEPENDENCY_KINDS) -> tuple[str, ...]:
    """Roots both products depend on. Empty means they corroborate independently."""
    kinds = tuple(kinds)
    return tuple(sorted(roots_of(a, kinds) & roots_of(b, kinds)))


def independent(a: Mapping, b: Mapping) -> bool:
    return not shared_acquisition_roots(a, b)


def geolocation_dependencies(product: Mapping, provider_ref: str) -> tuple[dict, ...]:
    """Products such as Landsat that use this DEM only to place pixels."""
    return tuple(
        c for c in product["consumed_by"]
        if c["provider_ref"] == provider_ref and c["dependency_kind"] == "geolocation"
    )


def pairwise_independence(products: Sequence[Mapping]) -> list[dict[str, object]]:
    rows = []
    for i, a in enumerate(products):
        for b in products[i + 1:]:
            shared = shared_acquisition_roots(a, b)
            rows.append({"a": a["source_id"], "b": b["source_id"], "independent": not shared, "shared_roots": list(shared)})
    return rows
