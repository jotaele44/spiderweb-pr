"""Small repeating surface patterns, drawn by rule: brick, stone, tile, planks, metal, plaster.

Each is a square grey picture that multiplies the colour of its material. They show what
kind of surface it is. They are not photographs of the real one.
"""

from __future__ import annotations

import struct
import zlib
from functools import lru_cache

import numpy as np

SIZE = 128


def _noise(cells: int, seed: int) -> np.ndarray:
    """Smooth noise from 0 to 1 that repeats at the edges."""
    grid = np.random.Generator(np.random.PCG64(seed)).random((cells, cells))
    t = np.arange(SIZE) * cells / SIZE
    i = t.astype(int)
    f = t - i
    f = f * f * (3 - 2 * f)
    j = (i + 1) % cells
    rows = grid[i] * (1 - f)[:, None] + grid[j] * f[:, None]
    return rows[:, i] * (1 - f) + rows[:, j] * f


def _courses(rows: int, across: int, joint: int, seed: int, spread: float) -> np.ndarray:
    """Blocks in rows, every other row shifted by half a block."""
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    tall, wide = SIZE // rows, SIZE // across
    row = y // tall
    shifted = (x + (row % 2) * (wide // 2)) % SIZE
    tone = np.random.Generator(np.random.PCG64(seed)).random((rows, across))[row, shifted // wide]
    out = 1 - spread * tone
    out[(y % tall < joint) | (shifted % wide < joint)] = 0.62
    return out


@lru_cache
def pattern(name: str) -> np.ndarray:
    """(SIZE, SIZE) greys from 0 to 255."""
    y, x = np.mgrid[0:SIZE, 0:SIZE]
    fine = _noise(32, 7)
    if name == "brick":
        out = _courses(8, 2, 2, 1, 0.24) - 0.08 * fine
    elif name == "stone":
        out = _courses(4, 2, 2, 2, 0.18) - 0.10 * fine
    elif name == "tile":
        # Rounded rows of tiles running up the slope, each course lapping the next.
        across = np.abs(np.sin(np.pi * x * 4 / SIZE))
        out = 0.55 + 0.45 * across - 0.22 * (y % 32 < 3) - 0.08 * fine
    elif name == "planks":
        tone = np.random.Generator(np.random.PCG64(3)).random(4)[x // 32]
        out = 1 - 0.16 * tone - 0.10 * _noise(16, 4)[y // 8, x]
        out[x % 32 < 2] = 0.45
    elif name == "metal":
        out = 0.97 - 0.05 * fine
        out[(x % 64 < 1) | (y % 64 < 1)] = 0.78
    elif name == "weathered":
        # Old limewash: dark growth in broad patches, streaked downwards.
        patch = 0.55 * _noise(4, 5) + 0.3 * _noise(9, 6) + 0.15 * _noise(24, 8)
        streak = np.mean([np.roll(_noise(32, 9), k, axis=0) for k in range(24)], axis=0)
        grain = np.random.Generator(np.random.PCG64(11)).random((SIZE, SIZE))
        stain = np.clip((patch + 0.5 * streak + 0.12 * grain - 0.7) * 2.6, 0, 1)
        out = 1 - 0.4 * stain - 0.08 * _noise(16, 10) - 0.08 * grain
    else:  # plaster: nearly even
        out = 1 - 0.09 * _noise(5, 5) - 0.06 * _noise(11, 6) - 0.05 * fine
    return np.round(np.clip(out, 0, 1) * 255).astype(np.uint8)


def png(grey: np.ndarray) -> bytes:
    """A grey PNG. Stored uncompressed: compressed bytes differ between zlib versions."""
    height, width = grey.shape

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\0" + row.tobytes() for row in grey)
    blocks = [rows[i:i + 65535] for i in range(0, len(rows), 65535)]
    stream = b"\x78\x01" + b"".join(
        struct.pack("<BHH", i == len(blocks) - 1, len(b), 65535 - len(b)) + b for i, b in enumerate(blocks)
    ) + struct.pack(">I", zlib.adler32(rows))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", stream) + chunk(b"IEND", b"")
