"""Writes a model as one binary glTF 2.0 file (.glb).

glTF has y up and faces +z: x stays east-ish, the recipe's y becomes -z. Each part is a
node named by its id, carrying its name, certainty and sources. Every corner also has a
_CERTAINTY number (index into recipe.CERTAINTIES) so a viewer can tint by it.
"""

from __future__ import annotations

import json
import struct

import numpy as np

from .geometry import corner_normals, pattern_uv
from .patterns import pattern, png
from .recipe import CERTAINTIES, Model


def _y_up(points: np.ndarray) -> np.ndarray:
    return np.stack([points[..., 0], points[..., 2], -points[..., 1]], -1).reshape(-1, 3) + 0.0


def _merge(*columns: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Identical corners stored once: which corners to keep, and the index of each corner."""
    raw = np.concatenate([np.ascontiguousarray(c).view(np.uint8).reshape(len(c), -1) for c in columns], 1)
    raw = np.ascontiguousarray(raw).view(np.dtype((np.void, raw.shape[1]))).ravel()
    _, first, inverse = np.unique(raw, return_index=True, return_inverse=True)
    order = np.argsort(first)
    rank = np.empty_like(order)
    rank[order] = np.arange(len(order))
    return first[order], rank[inverse.ravel()]


def write(model: Model) -> bytes:
    blob = bytearray()
    views: list[dict] = []
    accessors: list[dict] = []

    def view(data: bytes, **extra) -> int:
        blob.extend(b"\0" * (-len(blob) % 4))
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": len(data), **extra})
        blob.extend(data)
        return len(views) - 1

    def accessor(data: np.ndarray, component: int, kind: str, target: int, stride: int | None = None, **extra) -> int:
        extra_view = {"byteStride": stride} if stride else {}
        accessors.append({"bufferView": view(data.tobytes(), target=target, **extra_view), "componentType": component,
                          "count": len(data), "type": kind, **extra})
        return len(accessors) - 1

    used = [name for name in model.materials if any(name in p.surfaces for p in model.parts)]
    patterns = list(dict.fromkeys(model.materials[n].pattern for n in used if model.materials[n].pattern != "plain"))
    images = [{"name": n, "mimeType": "image/png", "bufferView": view(png(pattern(n)))} for n in patterns]
    materials = []
    for name in used:
        m = model.materials[name]
        # Colours are written the way screens use them; glTF wants linear light.
        linear = [round(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4, 5) for c in m.colour]
        look = {"baseColorFactor": [*linear, 1], "metallicFactor": m.metallic, "roughnessFactor": m.roughness}
        if m.pattern != "plain":
            look["baseColorTexture"] = {"index": patterns.index(m.pattern)}
        materials.append({"name": name, "pbrMetallicRoughness": look})

    nodes, meshes = [], []
    certain: dict[int, list[dict]] = {}
    for part in model.parts:
        primitives = []
        # Corners are whole steps of a grid laid over the part, which halves the file.
        # The node carries the grid's size and corner. A 60 m building is kept to 1 mm.
        every = np.concatenate([_y_up(t) for t in part.surfaces.values()])
        corner = np.round(every.min(0), 4)
        step = float(f"{max((every.max(0) - corner).max() / 65535, 1e-5) * 1.0001:.6g}")
        for name in used:
            tris = part.surfaces.get(name)
            if tris is None or not len(tris):
                continue
            m = model.materials[name]
            position = np.zeros((len(tris) * 3, 4), "<u2")
            position[:, :3] = np.round((_y_up(tris) - corner) / step).clip(0, 65535)
            normal = np.zeros((len(position), 4), np.int8)
            normal[:, :3] = np.round(_y_up(corner_normals(tris)) * 127)
            columns = [position, normal]
            if m.pattern != "plain":
                uv = np.round(pattern_uv(tris).reshape(-1, 2) / m.scale, 4)
                columns.append(np.stack([uv[:, 0], -uv[:, 1]], 1).astype("<f4") + 0.0)
            keep, index = _merge(*columns)
            position = position[keep]
            attributes = {
                "POSITION": accessor(position, 5123, "VEC3", 34962, 8,
                                     min=position[:, :3].min(0).tolist(), max=position[:, :3].max(0).tolist()),
                "NORMAL": accessor(normal[keep], 5120, "VEC3", 34962, 4, normalized=True),
            }
            if m.pattern != "plain":
                attributes["TEXCOORD_0"] = accessor(columns[2][keep], 5126, "VEC2", 34962)
            known = {"componentType": 5121, "count": len(keep), "type": "SCALAR"}
            accessors.append(known)
            attributes["_CERTAINTY"] = len(accessors) - 1
            certain.setdefault(CERTAINTIES.index(part.certainty), []).append(known)
            small = len(keep) < 65535
            primitives.append({"attributes": attributes, "material": used.index(name),
                               "indices": accessor(index.astype("<u2" if small else "<u4"), 5123 if small else 5125, "SCALAR", 34963)})
        meshes.append({"name": part.id, "primitives": primitives})
        extras = {"name": part.name, "certainty": part.certainty, "sources": part.sources}
        nodes.append({"name": part.id, "mesh": len(meshes) - 1, "scale": [step] * 3, "translation": corner.tolist(), "extras": {**extras, "note": part.note} if part.note else extras})

    # The same number at every corner, so all parts of one certainty read one shared run of it.
    for number, users in sorted(certain.items()):
        run = np.zeros((max(a["count"] for a in users), 4), np.uint8)
        run[:, 0] = number
        shared = view(run.tobytes(), target=34962, byteStride=4)
        for a in users:
            a["bufferView"] = shared

    sources = [{k: s[k] for k in ("id", "title", "url", "licence") if k in s} for s in model.raw["sources"]]
    gltf = {
        "asset": {"version": "2.0", "generator": "spiderweb model_builder",
                  "extras": {"id": model.id, "name": model.raw["name"], "shows": model.raw["shows"],
                             "place": model.raw["place"], "sources": sources}},
        "extensionsUsed": ["KHR_mesh_quantization"], "extensionsRequired": ["KHR_mesh_quantization"],
        "scene": 0, "scenes": [{"nodes": list(range(len(nodes)))}],
        "nodes": nodes, "meshes": meshes, "materials": materials, "accessors": accessors, "bufferViews": views,
    }
    if images:
        gltf |= {"images": images, "samplers": [{"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497}],
                 "textures": [{"source": i, "sampler": 0} for i in range(len(images))]}
    blob.extend(b"\0" * (-len(blob) % 4))
    gltf["buffers"] = [{"byteLength": len(blob)}]
    text = json.dumps(gltf, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    text += b" " * (-len(text) % 4)
    return (struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(text) + 8 + len(blob))
            + struct.pack("<I4s", len(text), b"JSON") + text + struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))
