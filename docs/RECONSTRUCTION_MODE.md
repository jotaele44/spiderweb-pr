# Reconstruction mode

The **Reconstruction** panel on the Spatial tab shows how one site changed over
time in the 3D view: pick a site, press Play or drag the date, and structures
appear, change and disappear while the camera flies to each step. "Compare"
puts two dates side by side behind a divider.

Three sites are bundled:

- **Arecibo Observatory sinkhole**: real terrain, the rock below it, and the
  telescope from before 1960 to its collapse in 2020. See
  [Slicing the ground](#slicing-the-ground).
- **Porta Coeli, San Germán**: a detailed 3D model of the church, from its 1935
  drawings and the 2016 lidar.
- **Plaza Imaginaria** is made up: the place, the dates and the sources. It lies
  in open sea south of Puerto Rico and is labelled as made up wherever it is
  shown.

## What the picture claims

- Every step shows its date and "Digital reconstruction, geometry approximate" on
  the picture, and its text and sources in the panel. On a wide window (2200
  pixels and up) the picture carries the text and sources too.
- A date is shown as precisely as its source gives it. "March to late April 2025"
  stays that; a structure is drawn from the earliest day the date can mean, and
  listed as "timing uncertain" until the latest.
- Certainty is visible: **documented** structures are solid, **inferred** ones
  amber and see-through, **planned** ones translucent blue.
- A structure or step without a source is refused, together with its whole file,
  and the panel says why. Dropping only the bad entry would leave a scene that
  looks complete and is not.
- It is a display tool. Nothing here is written to the graph, exported to the
  hub, or used as evidence.

Google's 3D buildings show the present, so they are hidden while the panel is
open: all of them, not only those at the site, because Google content must not be
combined with another base map. They return, with the camera where it was, when
the panel closes.

## Detailed 3D models

The telescope, up to its collapse, and Porta Coeli are detailed models made with the
[model builder](MODEL_BUILDER.md). They have their own colours and cast shadows. The
panel lists their parts. Click a part, in the scene or in the list, to see how it is
known and its sources. **Colour by how each part is known** paints them blue
(measured by lidar), green (from drawings, photos or publications) or orange
(guessed). Models are sliced and compared like everything else. If a file cannot be
loaded, the caption says so.

## Slicing the ground

A site with `land` stands on a block of real terrain with rock layers below it.
**Slice the ground** cuts it north-south or east-west; drag the position to move
the cut. A north-south cut takes away the part to the east, an east-west cut the
part to the south, and structures are cut with the ground. Click a layer, in the
scene or in the list, for its rock, age, sources and altitudes on that cut. A
step can bring its own slice and a measuring line with the height in metres and
feet.

A solid boundary is mapped, a dashed one is estimated, and grey means the evidence
does not reach there. For the Arecibo site:

| Part | Basis |
|---|---|
| Terrain | USGS lidar on a grid of about 12.5 m. It is recent on every date, so it shows the bowl shaped for the telescope. It is lowered where the coarse grid would poke through the dish: mostly by less than 7 m, and by up to 24 m at a few points of the steep bank round the rim |
| Rock at the surface | USGS maps I-525 (1968) and I-480 (1967), read by colour from the printed sheets |
| Cibao/Lares boundary | A smooth surface that keeps every mapped rock where the maps put it |
| Everything deeper | **Estimated** from the USGS cross-section on map I-480, 3 km to the east. No rock log of the 1961 well on the site was found; one would settle much of this |
| The well | Drawn from the terrain with its recorded depths. The record gives the ground there as 280 m; lidar shows about 311 m, so its position or its height is off |
| Telescope | Measured from lidar flown between 2015 and 2017, so every earlier date shows it in that shape. Many cables are placed by symmetry, and which main cable of Tower 4 broke is a guess. The gash and the wreck of 2020 are simple shapes, and approximate |

`python3 tools/build_reconstruction_land.py` rebuilds the terrain and layer grids
from the USGS sources; `--check` only reports what would change.

## Adding a site

Add one JSON file to `server/frontend/src/spatial/reconstruction/sites/`. It is
picked up at build time. `demo-plaza.json` there is a complete example; the
rules are in `server/frontend/src/spatial/reconstruction/site.ts`.

| Field | Content |
|---|---|
| `schema` | `"reconstruction_site_v1"` |
| `id`, `name` | Unique id; name shown in the panel |
| `synthetic` | `true` for an invented site, which is then labelled as made up |
| `bounds` | `[west, south, east, north]`; every footprint must lie inside |
| `sources[]` | `id`, `title`, optional `url` (http or https) |
| `steps[]` | `id`, `date`, `title`, `description`, `sources`, `camera`; in date order |
| `structures[]` | `id`, `name`, `states[]` |
| `structures[].states[]` | `label`, `from`, optional `until`, `certainty`, `sources`, `parts[]` |
| `parts[]` | `tone`, `footprint` (`[lon, lat]` corners), `baseM`, `topM` in metres above the site's ground, or above sea level when the site has `land` |
| `parts[]` with `shape: "dish"` | `tone`, `center`, `lowestM`, `radiusM`, `curvatureRadiusM`, optional `gaps[]` (outlines left out) |
| `parts[]` with `shape: "cable"` | `tone`, `paths[]` of `[lon, lat, metres]` points |
| `parts[]` with `shape: "model"` | `model`, the id of a built model, and optional `parts[]`, the ids of the parts to show (all if left out). Position, size and colours come from the model. Without `land` it stands on the flat ground |
| `steps[].slice` | Optional, needs `land`: `axis` (`"north-south"` or `"east-west"`) and `at`, 0 to 1 from the west or south edge |
| `steps[].measure` | Optional measuring line: `label`, `at`, `fromM`, `toM` |
| `land` | Optional: `columns`, `rows`, `floorM`, `groundM[]`, `groundNote`, `sources`, `layers[]`. Not together with `ground` |
| `land.layers[]` | Top to bottom: `id`, `name`, `rock`, `age`, `color`, `certainty` (`documented`, `inferred`, `unknown`), `baseCertainty`, `description`, `sources`, and `baseM[]` for all but the lowest |
| `ground[]` | Optional: `from`, `dataset` (a flight id from `configs/eri_imagery_sources.yaml`) |

Grids run row by row from the south, each row from the west. A file whose layers
cross, or rise above the ground, is refused.

A date is `"2024"`, `"2024-03"`, `"2024-03-19"`, or
`{ "from": "2025-03", "to": "2025-04-30", "label": "March to late April 2025" }`.
`until` is the first day a state is gone. Two built states of one structure may
not overlap; a planned state may be drawn over a built one.

`camera` is `target` (`[lon, lat]`), `targetHeightM`, `headingDegrees`,
`pitchDegrees` and `rangeM`, written for a full window. The app backs off and
shifts the view so the same scene fits the part no panel covers.

Where `ground` names a flight, its NOAA photo is draped from that date on, with
the date it was taken; dates without one stand on a plain base. The photo covers
only the site's `bounds`; beyond them is plain background. A tile that fails is
retried twice. If it still fails the rest of the photo stays, and the caption
says part of it could not be loaded. Only when none of a photo loads does the
plain base take its place, for that date alone, and the caption says so.
Reopening the panel tries again.

## Limits

- Apart from detailed models, structures are footprints raised to a height, dishes
  and straight cables. Models show simple surface patterns, not photo textures.
  Without `land` the terrain is flat.
- A model is built in a Claude session with the model builder, not from a button in
  the app.
- A slice works only where a site file has `land`; it is not available anywhere on
  the island. No caves are drawn.
- There are no crowds, demolition effects or video export.

### Review and parity qualification

The current and compared date now retain separate step and structure evidence,
including explicit left/right ground availability. Synthetic-demo source lists remain visible
on the image at phone widths; land-site descriptions and source lists are in the panel and the detail panel repeats the step description
and citations. A source's imprecise replacement date is identified by its
actual range rather than relabelled as the next state's start. Playback stops
when the tool closes, the tab changes, or the renderer changes; reopening
preserves the selected date but never resumes a timer implicitly. The divider
supports keyboard and pointer control with a 44 px reconstruction hit area;
closing restores the prior camera, entity visibility and split position.

The local browser qualification uses the one bundled synthetic site with
external requests blocked. It is not a qualification of real aerial imagery,
source provenance, native rendering, or true offline packages.

Replay using the project's locked frontend dependencies and local Cesium assets:
from `server/frontend` start the isolated Vite server with
`VITE_MUNICIPIOS_DELIVERY=geojson npm run dev -- --host 127.0.0.1`. In a second
terminal run `GUI_BASE_URL=http://127.0.0.1:5173 EVIDENCE=ARTIFACT_DIR node
tests/reconstruction-runtime.mjs` with the approved Playwright Chromium
executable (or set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH`). The script uses actual
Cesium, software WebGL when needed, no external API or imagery responses, and
fresh demo browser contexts. It writes screenshots and a machine-readable
receipt, failing on unsuccessful controls or non-GET requests.
