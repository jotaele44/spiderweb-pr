#!/usr/bin/env python3
"""Pre-render NOAA ERI imagery tiles into the disk cache.

The map's imagery tiles are rendered on request from remote GeoTIFFs, which
takes seconds per tile the first time. This command renders an area ahead of
time into the same disk cache the backend reads (server/backend/eri_imagery.py),
so those tiles load instantly, and offline, afterwards.

Examples:

    # What would it cost? Nothing is rendered.
    python3 scripts/prewarm_eri_tiles.py --dataset pre_event_2022_cb2201a \\
        --bbox=-66.125,18.455,-66.095,18.47 --zooms 14-17 --dry-run

    # Render it.
    python3 scripts/prewarm_eri_tiles.py --dataset pre_event_2022_cb2201a \\
        --bbox=-66.125,18.455,-66.095,18.47 --zooms 14-17

Write the bbox as ``--bbox=W,S,E,N``: Puerto Rico's west longitudes start with
"-", which argparse would otherwise read as another option.

The cache directory and budget are the backend's: SPIDERWEB_DATA_HOME selects
the desktop workspace, ERI_TILE_CACHE_MAX_BYTES the budget (default 500 MiB).
A run whose estimated size exceeds the budget is refused, because it would
evict its own output; pass --force to run it anyway.
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.backend import eri_imagery as eri  # noqa: E402

# Mean size of the tiles measured when the imagery layer was built; real tiles
# vary by scene, so the estimate is a planning figure, not a guarantee.
ESTIMATED_TILE_BYTES = 150_000
PROGRESS_EVERY = 25

BBox = tuple[float, float, float, float]
Tile = tuple[int, int, int]


def parse_bbox(text: str) -> BBox:
    try:
        west, south, east, north = (float(part) for part in text.split(","))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("bbox must be W,S,E,N in degrees") from exc
    if not (west < east and south < north):
        raise argparse.ArgumentTypeError("bbox must have W < E and S < N")
    if not (-180 <= west and east <= 180 and -85 <= south and north <= 85):
        raise argparse.ArgumentTypeError("bbox is outside the Web-Mercator range")
    return west, south, east, north


def parse_zooms(text: str) -> range:
    try:
        low, _, high = text.partition("-")
        first, last = int(low), int(high or low)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("zooms must be N or N-M") from exc
    if not 0 <= first <= last <= 24:
        raise argparse.ArgumentTypeError("zooms must lie in 0-24 with N <= M")
    return range(first, last + 1)


def intersect(a: BBox, b: BBox) -> BBox | None:
    west, south = max(a[0], b[0]), max(a[1], b[1])
    east, north = min(a[2], b[2]), min(a[3], b[3])
    return (west, south, east, north) if west < east and south < north else None


def _tile_x(lon: float, n: int) -> int:
    return min(n - 1, max(0, math.floor((lon + 180) / 360 * n)))


def _tile_y(lat: float, n: int) -> int:
    rad = math.radians(lat)
    row = (1 - math.asinh(math.tan(rad)) / math.pi) / 2 * n
    return min(n - 1, max(0, math.floor(row)))


def tiles_in_bbox(bbox: BBox, z: int) -> Iterable[Tile]:
    n = 1 << z
    west, south, east, north = bbox
    for x in range(_tile_x(west, n), _tile_x(east, n) + 1):
        for y in range(_tile_y(north, n), _tile_y(south, n) + 1):
            yield z, x, y


def plan_tiles(
    dataset: eri.Dataset,
    footprints: list[eri.Footprint],
    bbox: BBox | None,
    zooms: range,
) -> tuple[list[Tile], int]:
    """Tiles with imagery under them, and how many were skipped as too dense."""
    area = intersect(bbox, dataset.bbox) if bbox is not None else dataset.bbox
    if area is None:
        return [], 0
    tiles: list[Tile] = []
    too_dense = 0
    for z in zooms:
        if not dataset.min_zoom <= z <= dataset.max_zoom:
            continue
        for tile in tiles_in_bbox(area, z):
            hits = len(eri.footprints_for_tile(footprints, *tile))
            if hits == 0:
                continue
            if hits > eri.MAX_IMAGES_PER_TILE:
                too_dense += 1
                continue
            tiles.append(tile)
    return tiles, too_dense


def run(
    datasets: Sequence[eri.Dataset],
    service: eri.TileService,
    bbox: BBox | None,
    zooms: range,
    *,
    workers: int = 2,
    dry_run: bool = False,
    force: bool = False,
    out: Callable[[str], None] = print,
) -> int:
    """Plan, check the budget, render. Returns a process exit code."""
    disk = service.disk
    if not disk.enabled:
        out(
            f"The disk tile cache is disabled ({eri.TILE_CACHE_BUDGET_ENV}=0);"
            " nothing to fill."
        )
        return 2

    jobs: list[tuple[eri.Dataset, Tile]] = []
    already = 0
    for dataset in datasets:
        try:
            footprints = service.footprints(dataset)
        except eri.FootprintsUnavailable as exc:
            out(f"{dataset.id}: bucket listing unavailable ({exc})")
            return 1
        tiles, too_dense = plan_tiles(dataset, footprints, bbox, zooms)
        todo = [t for t in tiles if not disk.contains(dataset, *t)]
        already += len(tiles) - len(todo)
        jobs.extend((dataset, t) for t in todo)
        line = f"{dataset.id}: {len(tiles)} tiles with imagery, {len(todo)} to render"
        if too_dense:
            cap = eri.MAX_IMAGES_PER_TILE
            line += f", {too_dense} skipped (over {cap} images; zoom in)"
        out(line)

    estimate = len(jobs) * ESTIMATED_TILE_BYTES
    budget = disk.budget
    budget_text = "unlimited" if budget is None else f"{budget / 1e6:.0f} MB"
    out(
        f"Total: {len(jobs)} to render, {already} already cached, "
        f"~{estimate / 1e6:.0f} MB estimated, budget {budget_text},"
        f" cache {disk.directory}"
    )
    if dry_run or not jobs:
        return 0
    if budget is not None and estimate > budget and not force:
        out(
            "Refusing: the estimate exceeds the cache budget, so the run would evict "
            f"its own tiles. Narrow --bbox/--zooms, raise {eri.TILE_CACHE_BUDGET_ENV}, "
            "or pass --force."
        )
        return 2

    rendered = failed = 0
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = {
            pool.submit(service.tile, dataset, *tile): (dataset, tile)
            for dataset, tile in jobs
        }
        for done, future in enumerate(as_completed(futures), start=1):
            dataset, tile = futures[future]
            try:
                future.result()
                rendered += 1
            except eri.RendererUnavailable:
                out("Rendering needs rasterio (install the 'server' extra).")
                pool.shutdown(cancel_futures=True)
                return 2
            except Exception as exc:  # noqa: BLE001 - keep going; report at the end
                failed += 1
                out(f"  failed {dataset.id} {tile[0]}/{tile[1]}/{tile[2]}: {exc}")
            if done % PROGRESS_EVERY == 0 or done == len(jobs):
                elapsed = time.monotonic() - started
                out(f"  {done}/{len(jobs)} done, {elapsed:.0f} s elapsed")

    stats = disk.stats()
    out(
        f"Rendered {rendered}, failed {failed}, already cached {already}. "
        f"Cache now {stats['entries']} tiles, {stats['bytes'] / 1e6:.1f} MB."
    )
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--dataset", action="append", help="dataset id (repeatable)")
    target.add_argument("--all", action="store_true", help="every registered dataset")
    parser.add_argument(
        "--bbox",
        type=parse_bbox,
        help=(
            "--bbox=W,S,E,N (use '=': longitudes start with '-');"
            " default: each dataset's extent"
        ),
    )
    parser.add_argument(
        "--zooms",
        type=parse_zooms,
        default=parse_zooms("14-16"),
        help="N or N-M (default 14-16); clamped to each dataset's range",
    )
    parser.add_argument(
        "--workers", type=int, default=2, help="parallel renders (default 2)"
    )
    parser.add_argument("--dry-run", action="store_true", help="plan and estimate only")
    parser.add_argument(
        "--force", action="store_true", help="run even if over the budget"
    )
    args = parser.parse_args(argv)

    registered = eri.datasets_from_registry(eri.load_registry())
    if not registered:
        print("The ERI registry is unavailable (configs/eri_imagery_sources.yaml).")
        return 2
    if args.all:
        datasets = list(registered.values())
    else:
        unknown = [d for d in args.dataset if d not in registered]
        if unknown:
            print(
                f"Unknown dataset(s): {', '.join(unknown)}."
                f" Known: {', '.join(registered)}"
            )
            return 2
        datasets = [registered[d] for d in args.dataset]

    service = eri.TileService(
        index=eri.FootprintIndex(),
        disk=eri.DiskTileCache(eri.cache_root(), eri.tile_cache_budget()),
    )
    return run(
        datasets,
        service,
        args.bbox,
        args.zooms,
        workers=args.workers,
        dry_run=args.dry_run,
        force=args.force,
    )


if __name__ == "__main__":
    sys.exit(main())
