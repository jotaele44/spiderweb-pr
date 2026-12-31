"""Builds a block of real terrain, with the rock below it, for a Reconstruction site.

A land recipe names the area, the grid, a printed geologic map and the rock layers from
top to bottom. The numbers it leads to go into the site file; the words in that file are
written by hand. Heights are metres above sea level (PRVD02).

* Ground: USGS 3DEP elevation, bare earth.
* Rock at the surface: read by colour from the scanned map.
* Bottom of a layer: at the ground where the map puts its edge. Away from that edge it
  goes down at the layer's `dip`, which is an estimate taken from a cross-section.
"""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from scipy.ndimage import (
    binary_dilation,
    distance_transform_edt,
    label,
    map_coordinates,
    minimum_filter,
    uniform_filter,
)
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra

from .measure import GROUND, Points, metres_per_degree
from .recipe import RecipeError

FORMAT = "land_recipe_v1"
AGENT = "geodata-build/1.0"
PUERTO_RICO = (-68.0, 17.8, -65.1, 18.6)
MOST_CELLS = 400       # each way: what a site file accepts
MOST_POINTS = 90_000   # keeps a site file with one rock boundary under 1 MB
FINE = 5               # map cells per grid cell, each way
MAP_DPI = 200
COLOUR_TOLERANCE = 42.0
MIN_PATCH_M2 = 1_500.0  # smaller patches are lettering and contour lines
LAYER_WORDS = ("id", "name", "rock", "age", "color", "certainty", "description", "sources")
ELEVATION_URL = (
    "https://elevation.nationalmap.gov/arcgis/rest/services/3DEPElevation/ImageServer/exportImage"
    "?bbox={},{},{},{}&bboxSR=4326&imageSR=4326&size={},{}&format=tiff&pixelType=F32"
    "&interpolation=RSP_BilinearInterpolation&adjustAspectRatio=false&f=image"
)

Bounds = tuple[float, float, float, float]  # west, south, east, north


# -- reading public data -------------------------------------------------------------


def download(url: str) -> bytes:
    # pubs.usgs.gov refuses urllib's default client name.
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})  # noqa: S310 - https only, checked in `problems`
    with urllib.request.urlopen(request, timeout=90) as response:  # noqa: S310
        return response.read()


def fetch_ground(bounds: Bounds, columns: int, rows: int) -> np.ndarray:
    """Elevation in metres at the grid points, south row first."""
    import rasterio

    west, south, east, north = bounds
    half_x = (east - west) / (columns - 1) / 2
    half_y = (north - south) / (rows - 1) / 2
    asked = (west - half_x, south - half_y, east + half_x, north + half_y)
    raw = download(ELEVATION_URL.format(*asked, columns, rows))
    with rasterio.MemoryFile(raw) as memory, memory.open() as dataset:
        ground = dataset.read(1).astype(float)
        got = tuple(dataset.bounds)
    # Left to itself the server widens the area until its cells are square in degrees.
    if not np.allclose(got, asked, rtol=0, atol=min(half_x, half_y) / 10):
        raise LookupError(f"3DEP answered for another area: {got} in place of {asked}")
    if ground.shape != (rows, columns) or not np.isfinite(ground).all() or ground.min() < -100:
        raise LookupError("3DEP answered with an unusable elevation grid")
    return ground[::-1]


def read_map(url: str) -> np.ndarray:
    """A scanned map as pixels, at MAP_DPI."""
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = None
    with tempfile.TemporaryDirectory() as folder:
        pdf = Path(folder) / "map.pdf"
        pdf.write_bytes(download(url))
        subprocess.run(
            ["pdftoppm", "-r", str(MAP_DPI), "-singlefile", "-png", str(pdf), str(pdf.with_suffix(""))],
            check=True,
        )
        return np.asarray(Image.open(pdf.with_suffix(".png")).convert("RGB"))


def classify(pixels: np.ndarray, colours) -> np.ndarray:
    """Index of the nearest colour, or -1 for ink, shadow and paper."""
    distance = ((pixels[:, None, :].astype(float) - np.asarray(colours, float)) ** 2).sum(-1)
    unit = distance.argmin(-1)
    unit[np.sqrt(distance.min(-1)) > COLOUR_TOLERANCE] = -1
    return unit


def on_sheet(corners, u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pixel for a share of the way east (u) and south (v). Corners are NW, NE, SW, SE."""
    nw, ne, sw, se = corners
    x, y = ((1 - v) * ((1 - u) * nw[i] + u * ne[i]) + v * ((1 - u) * sw[i] + u * se[i]) for i in (0, 1))
    return x, y


def drop_small_patches(units: np.ndarray, cell_m2: float, count: int) -> np.ndarray:
    """Give patches too small to be mapped rock to the unit around them."""
    out = units.copy()
    for unit in range(count):
        patches, found = label(out == unit)
        sizes = np.bincount(patches.ravel(), minlength=found + 1)
        for patch in np.flatnonzero(sizes * cell_m2 < MIN_PATCH_M2):
            inside = patches == patch
            if patch == 0 or not inside.any():
                continue
            grown = uniform_filter(inside.astype(float), 3) > 1e-9
            around = out[grown & ~inside]
            if around.size:
                out[inside] = np.bincount(around).argmax()
    return out


def dump(site: dict, columns: int, rows: int) -> str:
    """JSON with every grid row on one line, so a change can be read in a diff."""
    grids: dict[str, str] = {}

    def swap(node):
        if isinstance(node, dict):
            return {key: swap(value) for key, value in node.items()}
        if isinstance(node, list):
            if len(node) == columns * rows:
                lines = [node[i : i + columns] for i in range(0, len(node), columns)]
                key = f"@grid{len(grids)}@"
                grids[key] = "[\n" + ",\n".join(",".join(f"{v:g}" for v in line) for line in lines) + "\n]"
                return key
            if all(isinstance(value, (int, float)) for value in node):
                key = f"@grid{len(grids)}@"
                grids[key] = json.dumps(node)
                return key
            return [swap(value) for value in node]
        return node

    text = json.dumps(swap(site), indent=1, ensure_ascii=False)
    for key, grid in grids.items():
        text = text.replace(f'"{key}"', grid)
    return text + "\n"


# -- the recipe ----------------------------------------------------------------------


@dataclass(frozen=True)
class LandRecipe:
    raw: dict
    bounds: Bounds
    columns: int
    rows: int

    @property
    def id(self) -> str:
        return self.raw["id"]


def grid_size(bounds: Bounds, spacing: float) -> tuple[int, int]:
    west, south, east, north = bounds
    ex, ny = metres_per_degree((south + north) / 2)
    return round((east - west) * ex / spacing) + 1, round((north - south) * ny / spacing) + 1


def _numbers(value, count: int) -> bool:
    return (isinstance(value, list) and len(value) == count
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in value))


def _inside(place, bounds) -> bool:
    return _numbers(place, 2) and bounds[0] <= place[0] <= bounds[2] and bounds[1] <= place[1] <= bounds[3]


def problems(raw) -> list[str]:
    """Everything wrong with a recipe; an empty list means it can be built."""
    if not isinstance(raw, dict):
        return ["a land recipe is a JSON object"]
    found = [f'"{key}" is missing' for key in ("id", "bounds", "spacingM", "floorM", "groundNote", "groundSources", "map", "layers") if key not in raw]
    if raw.get("schema") != FORMAT:
        found.append(f'schema must be "{FORMAT}"')
    if found:
        return found

    bounds, layers, sheet = raw["bounds"], raw["layers"], raw["map"]
    if not _numbers(bounds, 4) or bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
        return ["bounds must be [west, south, east, north] in degrees"]
    if bounds[0] < PUERTO_RICO[0] or bounds[1] < PUERTO_RICO[1] or bounds[2] > PUERTO_RICO[2] or bounds[3] > PUERTO_RICO[3]:
        found.append("bounds lie outside Puerto Rico, where the elevation is not checked")
    if not _numbers([raw["spacingM"]], 1) or raw["spacingM"] <= 0:
        found.append("spacingM must be a positive number of metres")
    else:
        columns, rows = grid_size(bounds, raw["spacingM"])
        if min(columns, rows) < 2 or max(columns, rows) > MOST_CELLS or columns * rows > MOST_POINTS:
            found.append(f"the grid would be {columns} by {rows} points; the most is {MOST_CELLS} each way and {MOST_POINTS} in all. Use a larger spacingM or a smaller area")
    if not _numbers([raw["floorM"]], 1):
        found.append("floorM must be a number")

    if not isinstance(layers, list) or not layers or not all(isinstance(layer, dict) for layer in layers):
        return [*found, "layers must list at least one rock layer, top first"]
    for i, layer in enumerate(layers):
        name = f'layer "{layer.get("id", i + 1)}"'
        found += [f"{name} needs {word}" for word in LAYER_WORDS if not layer.get(word)]
        last = i == len(layers) - 1
        if last and "dip" in layer:
            found.append(f"{name} is the lowest and ends at floorM, so it takes no dip")
        if not last and (not _numbers([layer.get("dip")], 1) or not 0 < layer["dip"] <= 2):
            found.append(f"{name} needs a dip: how far its bottom goes down per metre away from its mapped edge, above 0 and at most 2")
    ids = [layer.get("id") for layer in layers]
    if len(set(ids)) != len(ids):
        found.append("a layer id is used twice")

    if not isinstance(sheet, dict) or not all(key in sheet for key in ("url", "bounds", "corners", "shiftM", "colours")):
        return [*found, "map needs url, bounds, corners, shiftM and colours"]
    if not str(sheet["url"]).startswith("https://"):
        found.append("map url must start with https://")
    corners = sheet["corners"]
    if not isinstance(corners, list) or len(corners) != 4 or not all(_numbers(c, 2) for c in corners):
        found.append("map corners must be four pixel positions: NW, NE, SW, SE")
    if not _numbers(sheet["shiftM"], 2):
        found.append("map shiftM must be metres east and north from the map's position to the true one")
    if not _numbers(sheet["bounds"], 4):
        found.append("map bounds must be [west, south, east, north] in the map's own degrees")
    elif _numbers(sheet["shiftM"], 2):
        ex, ny = metres_per_degree((bounds[1] + bounds[3]) / 2)
        dx, dy = sheet["shiftM"][0] / ex, sheet["shiftM"][1] / ny
        w, s, e, n = sheet["bounds"]
        if bounds[0] - dx < w or bounds[1] - dy < s or bounds[2] - dx > e or bounds[3] - dy > n:
            found.append("the area reaches off the geologic map")
    colours = sheet["colours"]
    if not isinstance(colours, list) or not colours:
        return [*found, "map colours must be a list"]
    for entry in colours:
        if not isinstance(entry, dict) or not _numbers(entry.get("rgb"), 3) or "layer" not in entry:
            found.append("each map colour needs rgb and a layer (null for thin cover, which takes the rock around it)")
        elif entry["layer"] is not None and entry["layer"] not in ids:
            found.append(f'a map colour names unknown layer "{entry["layer"]}"')
    named = {entry.get("layer") for entry in colours if isinstance(entry, dict)}
    found += [f'no map colour leads to layer "{i}"' for i in ids if i not in named]
    for river in raw.get("rivers", []):
        if not isinstance(river, dict) or not river.get("structure") or not _inside(river.get("from"), bounds) or not _inside(river.get("to"), bounds):
            found.append("each river needs the structure it draws, and from and to as [lon, lat] inside the area")
    return found


def load(path: Path) -> LandRecipe:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise RecipeError([f"{path.name} is not valid JSON: {error}"]) from error
    return check(raw)


def check(raw) -> LandRecipe:
    found = problems(raw)
    if found:
        raise RecipeError(found)
    bounds = tuple(raw["bounds"])
    return LandRecipe(raw, bounds, *grid_size(bounds, raw["spacingM"]))


# -- from data to grids ----------------------------------------------------------------


def surface_units(recipe: LandRecipe, pixels: np.ndarray) -> np.ndarray:
    """Which layer (0 is the top one) the map shows at each grid point, south row first."""
    west, south, east, north = recipe.bounds
    columns, rows = (recipe.columns - 1) * FINE + 1, (recipe.rows - 1) * FINE + 1
    lon, lat = np.meshgrid(np.linspace(west, east, columns), np.linspace(south, north, rows))
    ex, ny = metres_per_degree((south + north) / 2)
    sheet = recipe.raw["map"]
    w, s, e, n = sheet["bounds"]
    u = (lon - sheet["shiftM"][0] / ex - w) / (e - w)
    v = (n - (lat - sheet["shiftM"][1] / ny)) / (n - s)
    x, y = (axis.round().astype(int) for axis in on_sheet(sheet["corners"], u, v))
    inside = (x >= 0) & (y >= 0) & (x < pixels.shape[1]) & (y < pixels.shape[0])
    if not inside.all():
        raise LookupError("the map's corners lead outside its picture")
    ids = [layer["id"] for layer in recipe.raw["layers"]]
    # One more unit than there are layers: thin cover, which then takes the rock nearest to it.
    unit_of = np.array([len(ids) if c["layer"] is None else ids.index(c["layer"]) for c in sheet["colours"]])
    colour = classify(pixels[y, x].reshape(-1, 3), [c["rgb"] for c in sheet["colours"]])
    unit = np.where(colour < 0, -1, unit_of[colour]).reshape(rows, columns)
    # Counting each colour in a small window sees through contour lines and hatching.
    votes = np.stack([uniform_filter((unit == k).astype(float), 9) for k in range(len(ids) + 1)])
    rock = votes.argmax(0)
    unclear = (rock == len(ids)) | (votes.max(0) < 0.05)
    if unclear.all():
        raise LookupError("none of the map's colours were found in the area")
    nearest = distance_transform_edt(unclear, return_distances=False, return_indices=True)
    rock = rock[tuple(nearest)]
    cell = (east - west) * ex / (columns - 1) * (north - south) * ny / (rows - 1)
    return drop_small_patches(rock, cell, len(ids))[::FINE, ::FINE]


def layer_bottoms(recipe: LandRecipe, ground: np.ndarray, units: np.ndarray) -> list[np.ndarray]:
    """Altitude of the bottom of every layer but the lowest, top layer first."""
    west, south, east, north = recipe.bounds
    ex, ny = metres_per_degree((south + north) / 2)
    x, y = np.meshgrid(np.linspace(0, (east - west) * ex, recipe.columns), np.linspace(0, (north - south) * ny, recipe.rows))
    bottoms: list[np.ndarray] = []
    above = ground
    for k, layer in enumerate(recipe.raw["layers"][:-1]):
        below = units > k
        # Where rock from under this layer reaches the surface, next to rock that is still above it.
        edge = below & binary_dilation(~below)
        surface = np.full(ground.shape, float(recipe.raw["floorM"]))
        for px, py, altitude in zip(x[edge], y[edge], ground[edge], strict=True):
            np.maximum(surface, altitude - layer["dip"] * np.hypot(x - px, y - py), out=surface)
        # A mapped rock is at least a metre thick where the map shows it.
        surface = np.where(below, ground, np.minimum(surface, ground - 1))
        surface = np.clip(surface, recipe.raw["floorM"], above)
        bottoms.append(surface)
        above = surface
    return bottoms


def river_path(ground: np.ndarray, bounds: Bounds, start, end) -> list[list[float]]:
    """The way down the valley floor between two places, as [lon, lat, altitude] at grid points."""
    rows, columns = ground.shape
    west, south, east, north = bounds
    ex, ny = metres_per_degree((south + north) / 2)
    dx, dy = (east - west) * ex / (columns - 1), (north - south) * ny / (rows - 1)
    index = np.arange(rows * columns).reshape(rows, columns)
    # Going up costs a lot and falling costs nothing, so waterfalls are no obstacle. Being
    # above the lowest ground nearby costs a little, which keeps the path in the channel.
    size = 2 * max(1, round(60 / dx)) + 1
    off_floor = np.minimum(ground - minimum_filter(ground, size), 10)
    a, b, cost = [], [], []
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            if not (i or j):
                continue
            here = (slice(max(0, -i), rows - max(0, i)), slice(max(0, -j), columns - max(0, j)))
            there = (slice(max(0, i), rows + min(0, i)), slice(max(0, j), columns + min(0, j)))
            up = np.maximum(ground[there] - ground[here], 0)
            a.append(index[here].ravel())
            b.append(index[there].ravel())
            cost.append((math.hypot(i * dy, j * dx) * (1 + off_floor[there]) + 100 * up).ravel())
    graph = coo_matrix((np.concatenate(cost), (np.concatenate(a), np.concatenate(b))), shape=(index.size,) * 2).tocsr()

    def cell(place) -> int:
        """The lowest point within about 60 m: a place read off a map is rarely right in the channel."""
        i, j = round((place[1] - south) / (north - south) * (rows - 1)), round((place[0] - west) / (east - west) * (columns - 1))
        near = (slice(max(0, i - size // 2), i + size // 2 + 1), slice(max(0, j - size // 2), j + size // 2 + 1))
        return int(index[near].ravel()[ground[near].argmin()])

    first, last = cell(start), cell(end)
    _, back = dijkstra(graph, indices=first, return_predecessors=True)
    path = [last]
    while path[-1] != first:
        path.append(int(back[path[-1]]))
    cells = path[::-1]
    # A metre above the drawn ground, so that the ground never hides the water. Where the grid
    # is too coarse for the channel the line therefore climbs a little, which water does not.
    level = ground.ravel()[cells]
    return [[round(west + (c % columns) / (columns - 1) * (east - west), 6), round(south + (c // columns) / (rows - 1) * (north - south), 6), round(float(z) + 1, 1)]
            for c, z in zip(cells, level, strict=True)]


def block(recipe: LandRecipe, ground: np.ndarray, pixels: np.ndarray) -> dict:
    """The `land` part of a site file."""
    raw = recipe.raw
    if ground.min() < raw["floorM"]:
        raise RecipeError([f"floorM is {raw['floorM']}, but the ground goes down to {ground.min():.1f}"])
    ground = ground.round(1)
    bottoms = layer_bottoms(recipe, ground, surface_units(recipe, pixels))
    layers = []
    for k, layer in enumerate(raw["layers"]):
        entry = {word: layer[word] for word in LAYER_WORDS}
        if k < len(bottoms):
            # Rounding must not lift the bottom over what lies on top of it.
            entry["baseM"] = np.minimum(bottoms[k].round(1), ground).ravel().tolist()
        layers.append(entry)
    return {"columns": recipe.columns, "rows": recipe.rows, "floorM": raw["floorM"], "groundNote": raw["groundNote"],
            "sources": raw["groundSources"], "groundM": ground.ravel().tolist(), "layers": layers}


def fill(recipe: LandRecipe, site: dict, land: dict) -> dict:
    """The site with its ground, bounds and rivers replaced."""
    ground = np.array(land["groundM"]).reshape(recipe.rows, recipe.columns)
    structures = {s["id"]: s for s in site.get("structures", [])}
    out = {**site, "bounds": list(recipe.bounds), "land": land}
    for river in recipe.raw.get("rivers", []):
        target = structures.get(river["structure"])
        if target is None:
            raise RecipeError([f'the site has no structure "{river["structure"]}" for its river'])
        path = river_path(ground, recipe.bounds, river["from"], river["to"])
        for state in target["states"]:
            state["parts"] = [{"shape": "cable", "tone": "water", "paths": [path]}]
    return out


# -- measuring -------------------------------------------------------------------------


def cut(land: dict, bounds: Bounds, axis: str, at: float, reach: float = 600.0) -> dict:
    """Depth and width of the valley on a cut, as a site's `slice` gives it.

    The sides are the highest ground within `reach` metres of the bottom on each hand. Depth
    is measured from the lower of the two, and width at the height of that one.
    """
    west, south, east, north = bounds
    ground = np.array(land["groundM"]).reshape(land["rows"], land["columns"])
    ex, ny = metres_per_degree((south + north) / 2)
    if axis == "north-south":
        line, step = ground[:, round(at * (land["columns"] - 1))], (north - south) * ny / (land["rows"] - 1)
    else:
        line, step = ground[round(at * (land["rows"] - 1))], (east - west) * ex / (land["columns"] - 1)
    low, n = int(line.argmin()), max(1, round(reach / step))
    left, right = line[max(0, low - n) : low + 1], line[low : low + n + 1]
    rim = min(left.max(), right.max())
    across = (int((left[::-1] >= rim).argmax()) + int((right >= rim).argmax())) * step
    place = at * (east - west) + west, south + low / (len(line) - 1) * (north - south)
    if axis != "north-south":
        place = west + low / (len(line) - 1) * (east - west), south + at * (north - south)
    return {"bottom": [round(place[0], 6), round(place[1], 6)], "bottom_m": float(line[low]), "lower_rim_m": float(rim),
            "depth_m": round(float(rim - line[low]), 1), "width_m": round(across)}


def height_at(land: dict, bounds: Bounds, lon: np.ndarray, lat: np.ndarray) -> np.ndarray:
    """Height of the drawn ground, between grid points too."""
    west, south, east, north = bounds
    ground = np.array(land["groundM"]).reshape(land["rows"], land["columns"])
    return map_coordinates(ground, [(lat - south) / (north - south) * (land["rows"] - 1), (lon - west) / (east - west) * (land["columns"] - 1)], order=1, mode="nearest")


STEEP = 1.0  # rise over run, 45 degrees


def compare(land: dict, bounds: Bounds, points: Points) -> dict:
    """How far the drawn ground is from the lidar's ground points, on slopes and on cliffs apart."""
    ex, ny = metres_per_degree(points.lat)
    xyz = points.xyz[points.kind == GROUND]
    lon, lat = points.lon + xyz[:, 0] / ex, points.lat + xyz[:, 1] / ny
    inside = (lon >= bounds[0]) & (lon <= bounds[2]) & (lat >= bounds[1]) & (lat <= bounds[3])
    lon, lat, z = lon[inside], lat[inside], xyz[inside, 2]
    if not len(z):
        raise LookupError("no lidar ground points of this spot lie inside the landform")
    off = height_at(land, bounds, lon, lat) - z
    half = 5.0
    slope = np.hypot(
        height_at(land, bounds, lon + half / ex, lat) - height_at(land, bounds, lon - half / ex, lat),
        height_at(land, bounds, lon, lat + half / ny) - height_at(land, bounds, lon, lat - half / ny),
    ) / (2 * half)

    def error(which) -> dict | None:
        e = np.abs(off[which])
        return {"points": len(e), "typical_error_m": round(float(np.median(e)), 2), "nine_in_ten_within_m": round(float(np.percentile(e, 90)), 2)} if len(e) else None

    return {"slopes": error(slope < STEEP), "cliffs": error(slope >= STEEP), "drawn_too_high_by_m": round(float(off.mean()), 2)}
