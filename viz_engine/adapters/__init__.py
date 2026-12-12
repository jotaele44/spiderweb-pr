"""Read-only adapters that turn already-wired sources into frozen viz snapshots.

Each adapter opens its inputs read-only, writes a new snapshot directory and pins
it with ``freeze_snapshot``.  Nothing is invented: a record that lacks what the
renderer needs (coordinates, geometry) is left out and listed under the layer's
``source.skipped`` so the receipt says what was not drawn and why.
"""

from .aguayluz import AguaYLuzAquiferAdapter
from .base import AdapterError, SnapshotAdapter
from .ilap import IlapClusterAdapter

__all__ = [
    "AdapterError",
    "AguaYLuzAquiferAdapter",
    "IlapClusterAdapter",
    "SnapshotAdapter",
]
