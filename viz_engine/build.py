"""Build one frozen Puerto Rico snapshot from an AguaYLuz checkout and a DEM cache."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Sequence

from .adapters import AguaYLuzAquiferAdapter, AguaYLuzHydroAdapter, Dem3depAdapter
from .adapters.base import AdapterError
from .compose import compose

BANDS = "data/aquifer_band_registry.jsonl"
BANDS_RECEIPT = "data/aquifer_band_receipt.json"
SITES = "data/hydro/claims_usgs_sites.jsonl"
LAYERS = ("hydro", "wells")


def _commit(root: Path) -> str:
    """HEAD of the AguaYLuz checkout, marked when its data differs from that commit."""

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(root), *args], capture_output=True, text=True, check=False
        )
        return done.stdout.strip() if done.returncode == 0 else ""

    head = git("rev-parse", "HEAD")
    if not head:
        return "unknown"
    return f"{head}+modified" if git("status", "--porcelain", "--", "data") else head


def build_puerto_rico(
    aguayluz: str | Path,
    dem_cache: str | Path,
    out_dir: str | Path,
    *,
    bbox: list[float],
    factor: int,
    snapshot_id: str,
    version: str,
    include: Sequence[str] = LAYERS,
) -> dict[str, Any]:
    """Terrain, plus NHD water (``hydro``) and aquifer-band ``wells`` inside *bbox*.

    Every layer in a snapshot is validated, drawn or not.  A section draws terrain and
    wells only, so it is built with ``include=["wells"]``: its receipt then lists, and
    vouches for, exactly what it shows.
    """
    if unknown := sorted(set(include) - set(LAYERS)):
        raise ValueError(f"unknown layer(s) {unknown}; expected {list(LAYERS)}")
    root = Path(aguayluz)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        parts: list[str | Path] = []

        def add(name: str, adapter: Any) -> None:
            adapter.build(work / name, snapshot_id=name, version=version)
            parts.append(work / name)

        terrain = Dem3depAdapter(dem_cache, bbox=bbox, factor=factor)
        add("dem", terrain)
        if "hydro" in include:
            add(
                "hydro",
                AguaYLuzHydroAdapter(
                    root,
                    bbox=bbox,
                    commit=_commit(root),
                    terrain=terrain.full_resolution,
                ),
            )
        if "wells" not in include:
            return compose(parts, out_dir, snapshot_id=snapshot_id, version=version)
        try:
            receipt = root / BANDS_RECEIPT
            add(
                "wells",
                AguaYLuzAquiferAdapter(
                    root / BANDS,
                    sites=root / SITES,
                    receipt=receipt if receipt.is_file() else None,
                    bbox=bbox,
                ),
            )
        except AdapterError as exc:
            # A map without one of the five banded wells is still a valid map.
            if "hydro" not in include or "no well has coordinates" not in str(exc):
                raise
        return compose(parts, out_dir, snapshot_id=snapshot_id, version=version)
