"""Command line: ``python -m viz_engine snapshot|render|verify``."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .engine import VIEWS, render, verify_artifact
from .exports import FORMATS


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="viz_engine")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render", help="render a view from a frozen snapshot")
    r.add_argument("--view", choices=sorted(VIEWS), required=True)
    r.add_argument(
        "--snapshot", required=True, help="snapshot directory (contains snapshot.json)"
    )
    r.add_argument("--config", required=True, help="scene/config JSON")
    r.add_argument("--out", required=True)
    r.add_argument(
        "--format",
        nargs="+",
        default=[],
        choices=sorted({f for formats in FORMATS.values() for f in formats}),
        help="extra formats besides the SVG or glTF",
    )
    v = sub.add_parser("verify", help="check an artifact against its receipt hash")
    v.add_argument("--artifact", required=True)
    v.add_argument("--receipt", required=True)
    b = sub.add_parser(
        "snapshot",
        help="freeze a Puerto Rico snapshot from an AguaYLuz checkout and a DEM cache",
    )
    b.add_argument("--aguayluz", required=True, help="AguaYLuz checkout (read only)")
    b.add_argument("--dem-cache", default="data/viz_dem_3dep")
    b.add_argument(
        "--bbox", nargs=4, type=float, required=True, metavar=("W", "S", "E", "N")
    )
    b.add_argument(
        "--factor", type=int, default=1, help="average NxN arc-second DEM cells"
    )
    b.add_argument(
        "--include",
        nargs="+",
        choices=("hydro", "wells"),
        default=["hydro", "wells"],
        help="layers besides the terrain; use only 'wells' for a section",
    )
    b.add_argument("--id", required=True)
    b.add_argument("--version", required=True)
    b.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    if args.cmd == "snapshot":
        from .build import build_puerto_rico

        manifest = build_puerto_rico(
            args.aguayluz,
            args.dem_cache,
            args.out,
            bbox=args.bbox,
            factor=args.factor,
            snapshot_id=args.id,
            version=args.version,
            include=args.include,
        )
        for layer in manifest["layers"]:
            print(f"{layer['layer_id']} {layer['bytes']} {layer['sha256']}")
        return 0
    if args.cmd == "verify":
        ok = verify_artifact(args.artifact, args.receipt)
        print("OK" if ok else "HASH MISMATCH")
        return 0 if ok else 1
    config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    res = render(args.snapshot, args.view, config, args.out, args.format)
    print(f"{res.status} {res.artifact} {res.receipt['output']['sha256']}")
    for entry in res.receipt["outputs"]:
        print(f"{entry['format']} {Path(args.out) / entry['file']} {entry['sha256']}")
    return 0 if res.status == "PASS" else 3


if __name__ == "__main__":
    sys.exit(main())
