"""python -m model_builder <command>. See docs/MODEL_BUILDER.md."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from . import compare as comparing
from . import gather, glb, land, measure, schema
from .recipe import Model, RecipeError, load

ROOT = Path(__file__).resolve().parents[1]
RECIPES = Path(__file__).parent / "recipes"
MODELS = ROOT / "server" / "frontend" / "src" / "spatial" / "reconstruction" / "models"
WORK = ROOT / "outputs" / "model_builder"
LAND_RECIPES = Path(__file__).parent / "land_recipes"
SITES = MODELS.parent / "sites"
LARGEST = 1_000_000
#: Metres either side of a model that are compared. Farther out there are only cables and roads.
FARTHEST = 250.0


def work(name: str) -> Path:
    path = WORK / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def show(value) -> None:
    print(json.dumps(value, indent=1, ensure_ascii=False))


def points_for(name: str, lon: float, lat: float, half: float) -> measure.Points:
    """Points already fetched for this model, or fresh ones when it has moved out of them."""
    path = work(name) / "points.npz"
    if path.exists():
        have = measure.Points.open(path)
        ex, ny = measure.metres_per_degree(lat)
        off = max(abs(have.lon - lon) * ex, abs(have.lat - lat) * ny)
        if off + half <= abs(have.xyz[:, :2]).max() + 1:
            return have.around(lon, lat)
    points = measure.fetch(lon, lat, half, WORK / "lidar_files.json")
    points.save(path)
    return points


def do_gather(args) -> int:
    folder = work(args.id)
    found: dict = {"place": args.name, "sources": [], "problems": []}
    if args.at:
        lon, lat = args.at
    else:
        found["candidates"] = gather.locate(args.name)
        if not found["candidates"]:
            print("No position found for that name. Give one with --at LON LAT.", file=sys.stderr)
            return 1
        lon, lat = found["candidates"][0]["lon"], found["candidates"][0]["lat"]
    found["at"] = [lon, lat]
    steps = {
        "aerial photo": lambda: [gather.aerial(lon, lat, args.half, folder / "aerial.jpg")],
        "Library of Congress": lambda: gather.library(args.search or args.name, folder),
        "Wikimedia Commons": lambda: gather.commons(args.search or args.name),
    }
    for label, step in steps.items():
        try:
            found["sources"] += step()
        except (OSError, ValueError, KeyError) as error:
            found["problems"].append(f"{label}: {error}")
    try:
        measure.relief(points_for(args.id, lon, lat, args.half), folder / "relief.png")
        found["sources"].append(measure.SOURCE)
    except (OSError, LookupError) as error:
        found["problems"].append(f"lidar: {error}")
    (folder / "sources.json").write_text(json.dumps(found, indent=1, ensure_ascii=False))
    show(found)
    print(f"\nPictures and the relief map are in {folder}", file=sys.stderr)
    return 0


def do_measure(args) -> int:
    points = points_for(args.id, *args.at, args.half)
    result = measure.measure(points)
    measure.relief(points, work(args.id) / "relief.png", args.half)
    (work(args.id) / "measured.json").write_text(json.dumps(result, indent=1))
    show(result)
    return 0


def recipe_path(name: str) -> Path:
    return Path(name) if name.endswith(".json") else RECIPES / f"{name}.json"


def do_build(args) -> int:
    paths = [recipe_path(n) for n in args.recipes] or sorted(RECIPES.glob("*.json"))
    bad = 0
    for path in paths:
        model = load(path)
        data = glb.write(model)
        folder = MODELS if path.parent == RECIPES else work(model.id)
        files = {folder / f"{model.id}.glb": data, folder / f"{model.id}.json": glb.summary(model)}
        if len(data) > LARGEST:
            print(f"{model.id}: {len(data)} bytes; the most is {LARGEST}", file=sys.stderr)
            bad = 1
        elif args.check:
            for target, content in files.items():
                if not target.exists() or target.read_bytes() != content:
                    print(f"{target.name} does not match its recipe; run: python -m model_builder build {model.id}", file=sys.stderr)
                    bad = 1
        else:
            folder.mkdir(parents=True, exist_ok=True)
            for target, content in files.items():
                target.write_bytes(content)
            print(f"{folder / model.id}.glb: {len(data) // 1000} kB, {len(model.triangles())} triangles, {len(model.parts)} parts")
    return bad


def do_land(args) -> int:
    path = Path(args.recipe) if args.recipe.endswith(".json") else LAND_RECIPES / f"{args.recipe}.json"
    recipe = land.load(path)
    target = SITES / f"{recipe.id}.json"
    if not target.exists():
        print(f"Write {target} first, with everything but its land. Copy one that has land.", file=sys.stderr)
        return 1
    site = json.loads(target.read_text(encoding="utf-8"))
    if args.cut:
        if "land" not in site:
            print("Build the land before measuring a cut.", file=sys.stderr)
            return 1
        axis, at = args.cut[0], float(args.cut[1])
        if axis not in ("north-south", "east-west") or not 0 <= at <= 1:
            print("A cut is north-south or east-west, and a place from 0 to 1.", file=sys.stderr)
            return 1
        show(land.cut(site["land"], recipe.bounds, axis, at))
        return 0
    ground = land.fetch_ground(recipe.bounds, recipe.columns, recipe.rows)
    block = land.block(recipe, ground, land.read_map(recipe.raw["map"]["url"]))
    text = land.dump(land.fill(recipe, site, block), recipe.columns, recipe.rows)
    size = len(text.encode())
    if size > LARGEST:
        print(f"{recipe.id}: {size} bytes; the most is {LARGEST}. Use a larger spacingM", file=sys.stderr)
        return 1
    if args.check:
        same = target.read_text(encoding="utf-8") == text
        if not same:
            print(f"{target.name} does not match its recipe; run: python -m model_builder land {recipe.id}", file=sys.stderr)
        return 0 if same else 1
    target.write_text(text, encoding="utf-8")
    print(f"{target}: {size // 1000} kB, {recipe.columns} by {recipe.rows} points, ground {min(block['groundM'])} to {max(block['groundM'])} m")
    return 0


def do_land_compare(args) -> int:
    recipe = land.load(LAND_RECIPES / f"{args.id}.json")
    block = json.loads((SITES / f"{args.id}.json").read_text(encoding="utf-8"))["land"]
    show(land.compare(block, recipe.bounds, points_for(f"{args.id}-{args.at[0]}-{args.at[1]}", *args.at, args.half)))
    return 0


def do_compare(args) -> int:
    model: Model = load(recipe_path(args.recipe))
    place = model.raw["place"]
    half = min(FARTHEST, max(40.0, float(abs(model.triangles()[..., :2]).max()) * 1.5 + 12))
    points = points_for(model.id, place["lon"], place["lat"], half)
    picture = work(model.id) / "difference.png"
    result = comparing.compare(model, points, fit=not args.no_fit, picture=picture)
    if args.apply and not args.no_fit:
        path = recipe_path(args.recipe)
        best = {k: result["best_position"][k] for k in ("lon", "lat", "heading", "ground")}
        text = re.sub(r'"place"\s*:\s*\{[^}]*\}', lambda _: f'"place": {json.dumps(best)}', path.read_text(encoding="utf-8"), count=1)
        path.write_text(text, encoding="utf-8")
        result = {"moved_to": best, **comparing.compare(load(path), points, fit=False, picture=picture)}
    (work(model.id) / "compare.json").write_text(json.dumps(result, indent=1))
    show(result)
    return 0


def do_render(args) -> int:
    from . import render

    model = load(recipe_path(args.recipe))
    options = {"azimuth": args.azimuth, "elevation": args.elevation, "distance": args.distance, "eye": args.eye, "target": args.target,
               "fov": args.fov, "size": tuple(args.size), "certainty": args.certainty, "sun": tuple(args.sun), "floor": args.floor}
    path = Path(args.out) if args.out else work(model.id) / "view.png"
    render.save(render.picture(model, **options), path)
    print(path)
    return 0


def do_pieces(args) -> int:
    from .pieces import OPENING_FIELDS, PIECES

    unknown = [n for n in args.names if n not in PIECES]
    if unknown:
        print(f"No piece is called {', '.join(unknown)}. There are: {', '.join(PIECES)}", file=sys.stderr)
        return 1

    def fields(table, indent):
        for name, f in table.items():
            kind = " | ".join(f.choices) or f.kind
            print(f"{indent}{name}{'' if f.required else '?'}: {kind}{'  - ' + f.help if f.help else ''}")

    for name in args.names or PIECES:
        print(f"{name}  - {PIECES[name].help}")
        if args.names:
            fields(PIECES[name].fields, "  ")
            if name == "wall":
                print("  each opening:")
                fields(OPENING_FIELDS, "    ")
    return 0


def do_schema(args) -> int:
    path = ROOT / "schemas" / "model_recipe_v1.schema.json"
    text = json.dumps(schema.schema(), indent=2, ensure_ascii=False) + "\n"
    if args.check:
        same = path.exists() and path.read_text(encoding="utf-8") == text
        if not same:
            print(f"{path.name} is out of date; run: python -m model_builder schema", file=sys.stderr)
        return 0 if same else 1
    path.write_text(text, encoding="utf-8")
    print(path)
    return 0


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog="python -m model_builder", description="Build true-scale 3D models from recipes.")
    commands = top.add_subparsers(dest="command", required=True)

    def command(name, run, text):
        sub = commands.add_parser(name, help=text, description=text)
        sub.set_defaults(run=run)
        return sub

    c = command("gather", do_gather, "find a place's position, aerial photo, drawings and photographs")
    c.add_argument("id")
    c.add_argument("name", help="name of the place, with its town")
    c.add_argument("--at", nargs=2, type=float, metavar=("LON", "LAT"))
    c.add_argument("--search", help="different words to search the archives with")
    c.add_argument("--half", type=float, default=150.0, help="metres to each side")
    c = command("measure", do_measure, "measure the building nearest a spot in the 2016 lidar")
    c.add_argument("id")
    c.add_argument("--at", nargs=2, type=float, required=True, metavar=("LON", "LAT"))
    c.add_argument("--half", type=float, default=60.0, help="metres to each side")
    c = command("build", do_build, "make the .glb files of the named recipes, or of all")
    c.add_argument("recipes", nargs="*")
    c.add_argument("--check", action="store_true", help="only say whether the committed files match")
    c = command("compare", do_compare, "hold a model against the lidar")
    c.add_argument("recipe")
    c.add_argument("--no-fit", action="store_true", help="do not look for a better position")
    c.add_argument("--apply", action="store_true", help="write the best position into the recipe, then compare again")
    c = command("land", do_land, "build the ground and rock layers of a landform")
    c.add_argument("recipe")
    c.add_argument("--check", action="store_true", help="only say whether the site file matches")
    c.add_argument("--cut", nargs=2, metavar=("AXIS", "AT"), help="measure the valley on a cut (north-south or east-west, 0 to 1) and build nothing")
    c = command("land-compare", do_land_compare, "hold a landform against the full lidar around a spot")
    c.add_argument("id")
    c.add_argument("--at", nargs=2, type=float, required=True, metavar=("LON", "LAT"))
    c.add_argument("--half", type=float, default=100.0, help="metres to each side")
    c = command("render", do_render, "draw a picture of a model")
    c.add_argument("recipe")
    c.add_argument("--azimuth", type=float, default=215.0, help="where the camera stands, degrees clockwise from the model's +y")
    c.add_argument("--elevation", type=float, default=25.0)
    c.add_argument("--distance", type=float)
    c.add_argument("--eye", nargs=3, type=float, metavar=("X", "Y", "Z"), help="camera position, in place of azimuth and elevation")
    c.add_argument("--target", nargs=3, type=float, metavar=("X", "Y", "Z"))
    c.add_argument("--fov", type=float, default=35.0)
    c.add_argument("--size", nargs=2, type=int, default=[1200, 800])
    c.add_argument("--sun", nargs=2, type=float, default=[235.0, 42.0], metavar=("AZIMUTH", "ELEVATION"))
    c.add_argument("--floor", type=float, help="height of the ground in the picture")
    c.add_argument("--certainty", action="store_true", help="colour by how each part is known")
    c.add_argument("--out")
    c = command("pieces", do_pieces, "list the pieces, or the fields of the ones named")
    c.add_argument("names", nargs="*")
    c = command("schema", do_schema, "write the JSON schema of the recipe format")
    c.add_argument("--check", action="store_true")
    return top


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except RecipeError as error:
        print("The recipe was refused:", *error.problems, sep="\n  - ", file=sys.stderr)
    except (LookupError, OSError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
