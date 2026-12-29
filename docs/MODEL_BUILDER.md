# Building a 3D model of a place

Spiderweb can hold detailed 3D models at their true size and position. This guide is
for the Claude session (or person) asked to **"build a model of ___"**. Follow it from
the top. It needs nothing beyond the name of the place; photos from the person help.

A model is made from a **recipe**: a readable file in `model_builder/recipes/` that puts
a building together from pieces. The tool turns it into a `.glb` file, which Spiderweb
and most 3D programs can open.

Two finished examples to copy from:

| Recipe | Shows how to do |
|---|---|
| `model_builder/recipes/porta-coeli.json` | Masonry: walls, arches, roofs, stairs, mouldings, sizes copied from drawings in feet and inches |
| `model_builder/recipes/arecibo-telescope.json` | Steel and concrete: trusses, a dish, cables, sizes read from the lidar |

## Before you start

```
pip install -e ".[models]"
python -m model_builder --help
```

Downloads and pictures go to `outputs/model_builder/<id>/`, which git ignores. Never
commit raw lidar or photos.

## 1. Gather

```
python -m model_builder gather <id> "<name>, <town>, Puerto Rico"
```

`<id>` is a short name in lower case with hyphens. This looks up the position and
collects an aerial photo, Library of Congress drawings and photos, a list of Wikimedia
Commons photos, and the 2016 lidar. Then:

1. Read `problems` in the answer. One source failing is normal; carry on with the rest.
2. **Look at `relief.png` and `aerial.jpg` and find the building.** The position from a
   name search can be hundreds of metres off, whatever score it claims. The map has
   metres east and north marked on it. Work out the true position and run the command
   again with `--at LON LAT` if it is outside the picture.
3. Look at every drawing and photo. Drawings with written dimensions are worth the most.
   Each has a `full_size` address when the small one can't be read. If the archive search
   finds nothing, try `--search` with other words, such as the Spanish name.
4. Search the web for published dimensions if there are no drawings.

If the person sent photos, use them the same way and list them as a source.

## 2. Measure

```
python -m model_builder measure <id> --at LON LAT
```

Gives the size, bearing, ground height, roof heights and roof slopes of the building
nearest that spot. It is a start, not the answer: check it against the relief map, since
trees and terraces can hide or add an edge. The points are saved in `points.npz`
(`model_builder.measure.Points.open`), and it is often worth plotting a slice of them.
That is how the shape of the telescope's towers and arm was found.

Heights are metres above mean sea level (PRVD02).

## 3. Write the recipe

Choose the model's own axes first: `x` along the main side, `y` to the left of it, and
0 at a floor or ground level the sources agree on. `place` ties that to the world:

| Field | Meaning |
|---|---|
| `lon`, `lat` | Where the model's 0, 0 is |
| `heading` | Which way +y points, in degrees clockwise from north |
| `ground` | Height above sea level of the model's 0 |

Lengths are metres, or feet and inches in quotes (`"12'-5 1/2"`, `"16'-8 + 4'"`), so
dimensions can be copied from a drawing as written.

List the pieces, and the fields of any piece, with:

```
python -m model_builder pieces
python -m model_builder pieces wall roof
```

Every piece also takes `material`, `turn`, `about`, `move`, `mirror` and `repeat`, applied
**in that order**. To mirror something and then turn it, put it in `components` and turn
the `use` of it. A wall's outer face is on the **right** of the direction from `from` to
`to`, so walk round a building with the outside on your right.

Materials have a colour and a pattern: `brick`, `stone`, `tile`, `planks`, `metal`,
`plaster` or `weathered`. Take colours from a photo.

### Say how each part is known

Each part has a `certainty`, and this is not optional:

| `certainty` | Use it when | It needs |
|---|---|---|
| `measured` | Its size was read from the lidar | A source |
| `sourced` | Its size comes from a drawing, photo or publication | A source |
| `guessed` | Neither. It is there to complete the shape | A `note` saying what was guessed |

Do not mark a guess as anything else. If part of a sourced piece is estimated by eye, say
so in its `note`. **If there are no drawings or photos, build only what the lidar shows**
and tell the person it is a plain massing model.

## 4. Build, compare, look, correct

```
python -m model_builder build <id>
python -m model_builder compare <id> --apply
python -m model_builder render <id> --eye X Y Z --target X Y Z --out view.png
```

`build` refuses a recipe with a mistake in it and says what is wrong. `compare --apply`
moves the model to where it fits the lidar best, writes that into the recipe and reports:

| Result | What to do with it |
|---|---|
| `moved_to` | Run it again if it moved far. A model whose shape is wrong can fit in the wrong place |
| `parts` | Height error of each surface seen from above. Aim for under 1 m |
| `outline` | Aim for a `typical_error_m` under 1.5 |
| `highest` | A gap here usually means a misread height. It caught a bell gable drawn 0.8 m too tall |
| `nearest_lidar_m` | The only check on walls and lattices. Around 0.5 to 1 is good. Parts the lidar missed score badly |
| `difference.png` | Red: the lidar is higher. Blue: it is lower. Green: something stands beside the model |

The lidar sees through lattices to what is below, so ignore `parts` for those.

Then **render the model from where each photo was taken, put the two side by side and
look.** Fix what differs and repeat. Two or three rounds are normal. `--certainty` colours
the picture by how each part is known.

Lidar shows 2016. For something lost or built since, skip `compare` and say that the model
rests on its sources alone.

## 5. Finish

1. Run `python -m model_builder build` and the tests:
   `pytest tests/test_model_builder.py tests/test_model_builder_measuring.py`.
2. To show it in Spiderweb's Reconstruction panel, add a site file. Copy
   `server/frontend/src/spatial/reconstruction/sites/porta-coeli.json`: change the
   names, `bounds`, sources and steps, and name the model in `parts`. Give only dates
   that a source supports. The format is in [RECONSTRUCTION_MODE.md](RECONSTRUCTION_MODE.md).
3. Commit the recipe, the site file, and the two files `build` writes: the `.glb` (1 MB
   at most) and the `.json` summary beside it. Nothing else.
4. Send the person pictures beside the real photos, with the errors `compare` reported,
   including any that miss the target, and what was guessed.

## Limits

- No photo textures, interiors or sculpted figures. A statue comes out as a rough shape.
- Patterns show what kind of surface it is, not the real one.
- One model holds 60,000 triangles at most.
- The lidar tools cover Puerto Rico only.

## Files

| File | Holds |
|---|---|
| `model_builder/pieces.py` | Every piece and its fields. Add a new kind here if none fits |
| `model_builder/recipe.py` | The recipe format and its checks |
| `schemas/model_recipe_v1.schema.json` | The same format as a schema, written by `python -m model_builder schema` |
| `model_builder/measure.py`, `model_builder/compare.py` | Reading the lidar |
| `server/frontend/src/spatial/reconstruction/models/` | The built `.glb` files, each with a `.json` summary |
