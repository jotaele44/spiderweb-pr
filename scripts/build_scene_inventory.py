#!/usr/bin/env python3
"""Build a metadata-only scene inventory: which dated scenes a catalog lists per site.

For each site in a frozen site list, and each collection, this lists the scenes the
Microsoft Planetary Computer STAC catalog holds for the site's chip in a window and
admits or excludes each under the site timeline's own rule (so the ledger closes:
considered = admitted + excluded). It fetches no pixel, requests no asset link, signs
nothing and reads no credential; its own code reads no environment variable.

Exactly one source is required, and neither is the default:

* ``--catalog-fixture FILE`` replays recorded catalog exchanges. Offline.
* ``--live`` makes anonymous, metadata-only requests to the catalog's search
  endpoint (https, its own host only). It needs network access and nothing else.

**Nothing is written unless ``--out`` is given**, and an existing file is never
replaced without ``--overwrite``.

A scene listed in a catalog is not evidence of waste receipt, operation or closure at a
site. This is an interim reader: hub ADR 0006 moves satellite-provider access into the
hub. See ``docs/contracts/SITE_IMAGERY_TIMELINE.md``.

Exit codes: 0 ok, 2 invalid input or document, 3 catalog unavailable.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from spiderweb.site_timeline.adapters import AcquisitionUnavailable  # noqa: E402
from spiderweb.site_timeline.catalog_stac import (  # noqa: E402
    CATALOG_NAME,
    COLLECTIONS,
    PAGE_LIMIT,
    SEARCH_URL,
    RecordedTransport,
    search_site,
)
from spiderweb.site_timeline.fixtures import load_sites  # noqa: E402
from spiderweb.site_timeline.inventory import (  # noqa: E402
    build_inventory,
    build_site_inventory,
    parse_stamp,
    to_json,
    validate_inventory,
)
from spiderweb.site_timeline.series import DEFAULT_CLOUD_CUTOFF_PCT  # noqa: E402


def _utc_day(value: str, flag: str) -> str:
    """The UTC calendar day of an ISO date or timestamp (the window is UTC days)."""
    when = parse_stamp(value)
    if when is None:
        raise ValueError(f"{flag} must be an ISO date or timestamp")
    return when.date().isoformat()


def _utc_now() -> str:
    return (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


def _summary(document: dict[str, Any], wrote: str | None) -> dict[str, Any]:
    return {
        "schema_version": document["schema_version"],
        "adapter": document["adapter"],
        "metadata_only": document["metadata_only"],
        "pixels_fetched": document["pixels_fetched"],
        "window": document["window"],
        "wrote": wrote,
        "sites": [
            {
                "external_site_id": s["site"]["external_site_id"],
                "name": s["site"]["name"],
                "collections": {
                    name: {
                        "ledger": body["ledger"],
                        "admitted_by_year": {
                            y: v["admitted_items"] for y, v in body["per_year"].items()
                        },
                    }
                    for name, body in s["collections"].items()
                },
            }
            for s in document["sites"]
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--sites", required=True, help="frozen site list (JSON)")
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--catalog-fixture", help="recorded catalog exchanges (JSON); offline"
    )
    source.add_argument(
        "--live",
        action="store_true",
        help="query the catalog (anonymous, metadata only); needs network access",
    )
    ap.add_argument(
        "--collections",
        default=",".join(COLLECTIONS),
        help="comma-separated; default: all of " + ", ".join(COLLECTIONS),
    )
    ap.add_argument("--start", required=True, help="first day, ISO date")
    ap.add_argument("--end", default=None, help="last day, ISO date; default: today")
    ap.add_argument(
        "--cloud-cutoff",
        type=float,
        default=DEFAULT_CLOUD_CUTOFF_PCT,
        help="exclude scenes above this cloud cover %% (uncalibrated heuristic)",
    )
    ap.add_argument(
        "--page-limit",
        type=int,
        default=PAGE_LIMIT,
        help="items per catalog page (a replayed fixture must match its recording)",
    )
    ap.add_argument("--now", default=None, help="timestamp to stamp the document with")
    ap.add_argument("--out", default=None, help="write the document here (opt-in)")
    ap.add_argument(
        "--overwrite",
        action="store_true",
        help="allow --out to replace an existing file",
    )
    ap.add_argument(
        "--print",
        dest="print_document",
        action="store_true",
        help="print the whole document instead of the summary",
    )
    args = ap.parse_args(argv)

    now = args.now or _utc_now()
    collections = [c.strip() for c in args.collections.split(",") if c.strip()]

    try:
        # The window is whole UTC days, and the document records the days searched.
        start = _utc_day(args.start, "--start")
        end = _utc_day(args.end or now, "--end")
        if not collections or len(set(collections)) != len(collections):
            raise ValueError("--collections needs distinct collection names")
        unknown = [c for c in collections if c not in COLLECTIONS]
        if unknown:
            raise ValueError(f"unknown collections {unknown}; known: {COLLECTIONS}")
        if not 0 <= args.cloud_cutoff <= 100:
            raise ValueError("--cloud-cutoff must be from 0 to 100")
        sites = load_sites(json.loads(Path(args.sites).read_text()))
        transport = None
        if args.catalog_fixture:
            transport = RecordedTransport.from_document(
                json.loads(Path(args.catalog_fixture).read_text())
            )
    except (OSError, ValueError, AcquisitionUnavailable) as exc:
        # FixtureError and json.JSONDecodeError are ValueErrors.
        print(f"FAIL — input rejected: {exc}", file=sys.stderr)
        return 2

    try:
        entries = [
            build_site_inventory(
                site,
                {
                    collection: search_site(
                        site,
                        collection,
                        start,
                        end,
                        transport=transport,
                        page_limit=args.page_limit,
                    )
                    for collection in collections
                },
                args.cloud_cutoff,
            )
            for site in sites
        ]
    except AcquisitionUnavailable as exc:
        print(f"FAIL — catalog unavailable: {exc}", file=sys.stderr)
        return 3
    except ValueError as exc:
        print(f"FAIL — input rejected: {exc}", file=sys.stderr)
        return 2

    document = build_inventory(
        entries,
        now=now,
        adapter_name="catalog-replay" if args.catalog_fixture else "catalog-stac",
        catalog_name=CATALOG_NAME,
        catalog_endpoint=SEARCH_URL,
        start=start,
        end=end,
        cloud_cutoff_pct=args.cloud_cutoff,
    )
    problems = validate_inventory(document)
    if problems:
        print(f"FAIL — document invalid ({len(problems)} problems):", file=sys.stderr)
        for problem in problems[:20]:
            print(f"  - {problem}", file=sys.stderr)
        return 2

    wrote = None
    if args.out:
        target = Path(args.out)
        if target.exists() and not args.overwrite:
            print(
                f"FAIL — {target} exists; pass --overwrite to replace it",
                file=sys.stderr,
            )
            return 2
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(to_json(document))
        except OSError as exc:
            print(f"FAIL — could not write {target}: {exc}", file=sys.stderr)
            return 2
        wrote = str(target)

    print(
        to_json(document)
        if args.print_document
        else json.dumps(_summary(document, wrote), indent=2, sort_keys=True)
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
