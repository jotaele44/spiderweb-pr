"""Read-only adapters that turn already-wired sources into frozen viz snapshots.

Each adapter opens its inputs read-only, writes a new snapshot directory and pins
it with ``freeze_snapshot``.  Nothing is invented: a record that lacks what the
renderer needs (coordinates, geometry) is left out and listed under the layer's
``source.skipped`` so the receipt says what was not drawn and why.
"""

from .aguayluz import AguaYLuzAquiferAdapter
from .aguayluz_hydro import AguaYLuzHydroAdapter
from .base import AdapterError, SnapshotAdapter
from .dem_3dep import Dem3depAdapter
from .ilap import IlapClusterAdapter

__all__ = [
    "AdapterError",
    "AguaYLuzAquiferAdapter",
    "AguaYLuzHydroAdapter",
    "Dem3depAdapter",
    "IlapClusterAdapter",
    "SnapshotAdapter",
]
