# Reconstruction mode

The **Reconstruction** panel on the Spatial tab shows how one site changed over
time in the 3D view: pick a site, press Play or drag the date, and structures
appear, change and disappear while the camera flies to each step. "Compare"
puts two dates side by side behind a divider.

The one bundled site, **Plaza Imaginaria**, is made up: the place, the dates and
the sources. It lies in open sea south of Puerto Rico and is labelled as made up
wherever it is shown.

## What the picture claims

- Every step shows its date, its sources and "Digital reconstruction, geometry
  approximate".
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
| `parts[]` | `tone`, `footprint` (`[lon, lat]` corners), `baseM`, `topM` in metres above the site's ground |
| `ground[]` | Optional: `from`, `dataset` (a flight id from `configs/eri_imagery_sources.yaml`) |

A date is `"2024"`, `"2024-03"`, `"2024-03-19"`, or
`{ "from": "2025-03", "to": "2025-04-30", "label": "March to late April 2025" }`.
`until` is the first day a state is gone. Two built states of one structure may
not overlap; a planned state may be drawn over a built one.

`camera` is `target` (`[lon, lat]`), `targetHeightM`, `headingDegrees`,
`pitchDegrees` and `rangeM`, written for a full window. The app backs off and
shifts the view so the same scene fits the part no panel covers.

Where `ground` names a flight, its NOAA photo is draped from that date on, with
the date it was taken; dates without one stand on a plain base. A tile that fails
is retried twice. If it still fails the rest of the photo stays, and the caption
says part of it could not be loaded. Only when none of a photo loads does the plain
base take its place, for that date alone, and the caption says so. Reopening the
panel tries again.

## Limits

- Structures are footprints raised to a height: no textures, sloped roofs or
  interiors. Terrain is flat.
- There are no crowds, demolition effects, video export or automatic modelling
  from photographs.

### Review and parity qualification

The current and compared date now retain separate step and structure evidence,
including explicit left/right ground availability. Source lists remain visible
on the image at phone widths and the detail panel repeats the step description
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
