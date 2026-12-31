"""Combine separately built snapshots into one frozen snapshot.

Each part is verified against its own pinned hashes first, and its layer files are
copied byte for byte, so a layer keeps the hash it had in the part.  Composing never
merges features: two parts holding the same layer id or the same kind are refused,
and the usual duplicate-id and datum gates still run when the result is rendered.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .snapshot import freeze_snapshot, load_snapshot

PLANIMETRIC = "NOT_APPLICABLE"


class ComposeError(ValueError):
    """The parts cannot be combined without guessing."""


def compose(
    parts: list[str | Path],
    out_dir: str | Path,
    *,
    snapshot_id: str,
    version: str,
    extent: list[float] | None = None,
) -> dict[str, Any]:
    snaps = [load_snapshot(p) for p in parts]
    if not snaps:
        raise ComposeError("nothing to compose")
    frames = {(s.manifest["crs"], str(s.manifest["units"])) for s in snaps}
    if len(frames) > 1:
        raise ComposeError(f"parts differ in CRS or units: {sorted(frames)}")
    datums = {s.manifest["vertical_datum"] for s in snaps} - {PLANIMETRIC}
    if len(datums) > 1:
        raise ComposeError(f"parts differ in vertical datum: {sorted(datums)}")
    ids: set[str] = set()
    kinds: set[str] = set()
    for s in snaps:
        for e in s.manifest["layers"]:
            if e["layer_id"] in ids or e["kind"] in kinds:
                raise ComposeError(
                    f"layer {e['layer_id']} ({e['kind']}) appears in more than one part"
                )
            ids.add(e["layer_id"])
            kinds.add(e["kind"])
    if extent is None:
        dem = next((d for s in snaps if (d := s.layer("raster_dem"))), None)
        boxes = [dem["bbox"]] if dem else [s.manifest["extent"] for s in snaps]
        extent = [f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))]
    target = Path(out_dir) / "layers"
    if target.exists() and any(target.iterdir()):
        raise ComposeError(f"{target} is not empty")
    target.mkdir(parents=True, exist_ok=True)
    for s in snaps:
        for e in s.manifest["layers"]:
            shutil.copyfile(s.root / e["path"], target / f"{e['layer_id']}.json")
    first = snaps[0].manifest
    return freeze_snapshot(
        out_dir,
        snapshot_id=snapshot_id,
        version=version,
        crs=first["crs"],
        vertical_datum=datums.pop() if datums else PLANIMETRIC,
        extent=extent,
        horizontal_unit=first["units"]["horizontal"],
        vertical_unit=first["units"]["vertical"],
    )
