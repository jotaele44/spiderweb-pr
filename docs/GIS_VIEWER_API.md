# GIS viewer API (`/gis/*`) and map viewer tools

The `/gis/*` API is the backend for the viewer functions in the Spatial
Intelligence map. These are the functions a public GIS viewer offers, such as
the Junta de Planificación viewer at `gis.jp.pr.gov`: a layer catalog,
identify, search, area-of-interest query, export, saved views and print. It
works over the layers this backend already serves at `/geo/{layer}.geojson`.
It adds no new data sources.

Spiderweb owns the federation spatial contracts, so it authors the three
contracts below. The other PRII producers (moneysweep-pr, aguayluz-pr,
skywatcher-pr, ovnis-pr) mirror them byte for byte, along with the
producer-agnostic router (`server/backend/gis_api.py`) and the stdlib-only
geometry module (`spiderweb/gis_query.py`).

## Contracts

| Schema | Contract | Used by |
|---|---|---|
| `schemas/gis_layer_catalog_v1.schema.json` | `gis-layer-catalog/1.0` | `GET /gis/catalog` |
| `schemas/gis_query_v1.schema.json` | `gis-query/1.0` | `POST /gis/query`, `POST /gis/export` (request) |
| `schemas/gis_scenario_result_v1.schema.json` | `gis-scenario-result/1.0` | `POST /gis/scenario` in producers that hold a dependency network (not spiderweb) |

The AOI geometry vocabulary (`point`, `radius`, `bbox`, `polygon`/`geojson`)
is copied from `schemas/location_query.schema.json`, so both APIs read the
same JSON. The two APIs have different jobs:
[LOCATION_QUERY](LOCATION_QUERY.md) plans *acquisition* of source data for an
AOI, while `gis-query` reads *features the producer already holds*.

Scenario results are always `evidence_state: HYPOTHESIS` and `persisted:
false`. They never enter canonical exports or federation streams. Each
impacted feature can carry the `edge_id` that first reached it, plus the
`confidence` and `evidence_required` of the weakest link on that path. When
any link used is a proxy that still needs evidence, the result sets
`unverified_links_used: true`, and consumers must label it as relying on
unverified dependencies.

## Catalog derivation

`GET /gis/catalog` is built by `spiderweb/gis_catalog.py` from three
registries. None of them is replaced:

1. `configs/layer_catalog.yaml` supplies the folder tree, labels, registry
   status and visibility class (V1/V2/V3 → `access_default`).
2. `configs/spatial_layer_bindings.yaml` supplies the rendering binding
   (format → `source.kind`).
3. `configs/gis_layer_interaction.yaml` supplies the identify, search and
   query fields, plus optional classification and temporal fields.

Every layer in `layer_catalog.yaml` appears in the catalog. Layers that have
no interaction entry show every property on identify and are not
searchable. `min_zoom`/`max_zoom` stay `null` until zoom thresholds are
measured against rendered output, the same rule `spatial_layer_bindings.yaml`
applies to camera heights. `data_available` is computed at request time.

## Endpoints

| Endpoint | What it does |
|---|---|
| `GET /gis/catalog` | Returns the `gis-layer-catalog/1.0` document. |
| `GET /gis/identify?lon&lat&tol_m=25&layers=a,b&limit=10` | Returns features within `tol_m` of the point, nearest first, showing only the layer's `identify_fields`. It also returns location context: the municipio and barrio that contain the point (when TIGER layers are ingested), and the PR Grid V2 cell under the cursor. |
| `GET /gis/search?q&layers&limit` | Ranks matches on each layer's `search_fields`: exact, then prefix, then word prefix, then substring. Matching ignores case and accents. It also parses typed coordinates (decimal degrees in either order, or DMS with hemisphere letters). |
| `POST /gis/query` | Runs a `gis-query/1.0` AOI query and returns per-layer `matched_count`, `returned_count`, `excluded_count` and `truncated`, plus a summary of classification-field value counts. The result has `evidence_state: COMPUTED`. |
| `POST /gis/export` | Takes the same body plus `format: geojson\|csv` and returns the AOI selection as a download. Only `PUBLIC` layers can be exported: `RESTRICTED` and `OBSERVE_ONLY` layers return 403, though they can still be viewed, identified and queried. |

Integrity rules carried by every response:

- **Missing geometry is counted, never guessed.** Features without usable
  geometry, or without a parseable time when a `time_range` is given, are
  counted in `excluded_count`. They are never dropped silently.
- **A missing artifact is not an error.** A layer with no backing artifact
  on this deployment returns `matched_count: 0` with `error: "no backing
  artifact on this deployment"`, not a 500.
- **The grid lookup is not a binding.** The PR Grid V2 identify lookup is
  marked `binding: CURSOR_LOOKUP_NOT_RECORD_BINDING`, because a click is not
  a `VERIFIED_SOURCE_COORDINATE`. Record-cell bindings still go only through
  `spiderweb/grid_v2_source_coordinates.py`. The lookup needs `pyproj`; when
  `pyproj` is missing it reports `status: UNAVAILABLE`.
- **Matches are not identities.** Identify, search and query report spatial
  relations, not identities. `total_matched` sums the per-layer matched counts,
  not unique features across layers; duplicate layer requests are rejected
  before loading records.
- **Polygon AOI rings are validated before querying or exporting.** Requests
  may close a ring explicitly or implicitly; each ring must have three or more
  distinct numeric vertices, non-negligible planar area (twice-area greater than
  1e-12 square degrees), no retraced or crossing/touching nonadjacent edges, and
  no unsupported longitude span over 180 degrees. A request has a combined
  maximum of 1,024 non-closing vertices across all rings. An invalid request
  returns HTTP 422 before any feature loader runs. Cross-ring admission also
  requires holes strictly inside their own shell, no overlapping or nested
  holes, and disjoint MultiPolygon filled areas. A separate component entirely
  inside another component's hole is valid. Ring-to-ring boundary contact
  (including isolated point contact otherwise valid in some OGC geometries)
  is conservatively unsupported by this PR-scoped planar AOI API. This is not
  a general GIS topology engine, and producer feature parsing is unchanged.
  The drawn single-ring viewer shows an explicit warning, hides the fill and
  numeric area, and disables Run query for invalid geometry. Clear and redraw
  to recover.

## Map viewer tools (Spatial Intelligence, MapLibre runtime)

| Tool | Where |
|---|---|
| Layer tree: every catalog layer the backend serves as GeoJSON, grouped by category | `server/frontend/src/spatial/layers/` (`layerAdapter.ts`, `layerStyles.ts`, `LayerTree.tsx`) |
| Search (places, features, coordinates) → fly/fit to result | `server/frontend/src/modules/GisViewerControls.tsx` |
| Home extent, previous/next extent, Shift-drag zoom to box, scale bar, cursor coordinates | `GisViewerControls.tsx`, `src/spatial/gis/extentHistory.ts` |
| Per-layer opacity | `GisViewerControls.tsx`, `src/spatial/gis/opacity.ts` |
| Save view to URL hash and named bookmarks | `src/spatial/gis/mapState.ts` |
| Print to PNG (with scale bar, north, extent and attribution) plus a JSON sidecar recording extent, zoom, layers and time | `src/spatial/gis/printMap.ts` |
| Identify, with Google Maps / Street View hand-off | `src/modules/SpatialToolsPanel.tsx`, `src/spatial/gis/externalLinks.ts` |
| Area query (drawn polygon, current map view, or radius around a clicked point) with GeoJSON/CSV export | `SpatialToolsPanel.tsx`, `src/spatial/gis/gisApi.ts` |
| Area measurement (spherical-excess ring area) | `SpatialToolsPanel.tsx`, `src/spatial/gis/measure.ts` |

The MapLibre runtime owns a single metric scale control; the viewer records
its initial extent before Home is enabled. Saved views restore the entire **catalog layer selection**, including an explicitly
empty selection, and replace saved opacity factors. A legacy camera-only link
does not alter layer visibility. Invalid or duplicate layer entries do not
clear the current selection; the original link is read before the imagery
controller can rewrite the camera. Marker, imagery and other overlay state is
separate from named GIS bookmarks. Bookmarks retain the existing storage
admission and readback semantics.

Print captures the actual MapLibre canvas (not DOM marker overlays) and emits the
existing `spiderweb-map-print/1.0` JSON alongside PNG. Selected catalog sources
must be loaded and represented in the style; unavailable layers or an in-flight
camera refuse printing rather than recording a misleading sidecar. The footer
wraps extent, generated time and configured source attribution on narrow
screens, with a rotated north indicator and an approximate center scale for
tilted views. Direct public administrative layers identify Census TIGER/Line
2025. The sidecar is not a complete evidence manifest for imagery, tiles,
separate overlays or protected records.

The layer tree lists a catalog layer when its `source` is GeoJSON under
`/geo/` and it is not blocked; a layer whose `data_available` is false is
listed as "no data". The adapter adds no tile sources: vector tiles remain the
single municipios source. If the catalog cannot be fetched, the tree falls back
to the five layers the map has always drawn.

Identify and area query run against exactly the catalog layers switched on
in the layer control. The three query areas are the `polygon`, `bbox` and
`radius` geometries of `gis-query/1.0`; "current view" sends the map bounds at
the moment the query is run, and an export always covers the area of the query
whose counts are on screen, even if the map has moved since. Editing the
drawn vertices, radius or centre, changing the active catalog selection or
export eligibility, starting a new query, or clearing/changing the tool revokes
the prior result and its pending export. Only the newest admitted read-only
request can update the display; an old network completion cannot revive a
cleared result or trigger a download. Closing the tools panel, leaving the 2D
runtime or unmounting releases map interaction and retires tool state.
Measurement and area are local spherical computations; query results are
spatial relations, not identity promotion. These tools are not available in the Cesium 3D mode,
the same as the existing measure, buffer and nearest tools.

## Tests

- `tests/test_gis_query.py` covers geometry, time, search and CSV primitives.
- `tests/test_gis_catalog.py` covers registry joins and validates the
  schemas.
- `tests/test_gis_location.py` covers boundary membership and the grid
  lookup.
- `tests/test_gis_api.py` runs the endpoints against the committed
  natural-features gazetteer.
- `server/frontend/src/spatial/gis/gis.test.ts` and
  `src/modules/SpatialToolsPanel.gis.test.tsx` cover the frontend.

Change impact is recorded in
`reports/federation_spatial_impact_gis_viewer_v1.json`.

### Frozen public administrative reference (Spiderweb producer)

For the five pinned TIGER2025 administrative layers, Spiderweb serves only
the canonical `data/<layer>.geojson` path and verifies the actual bytes
against the existing `data/tiger/2025/manifest.json` on each read. An
alternative `outputs/` artifact cannot shadow it. Successful HTTP geometry
delivery preserves the original bytes and carries the reference state,
SHA-256, feature count, and vintage headers. Missing canonical files retain
the empty-collection transport with an explicit unavailable header and
catalog availability false; an unreadable or mismatched artifact returns
503 rather than serving substituted or unverified geometry.

Computed GIS search, identify, query and export responses use the admitted
source GEOID as the feature identifier, not the ingestor's serialization row
index. This does not alter the frozen GeoJSON or create a record identity
binding. The layer control distinguishes unavailable geometry, and the query
UI excludes unavailable layer results from export. Browser verification is
limited to the isolated public administrative catalog; other layer access
policy, live Martin, native/true offline package, and direct export semantics
on a source disappearing between requests are separately unqualified. No
shared router/schema or consumer mirrors are changed.

To replay the bounded public-only qualification, rebuild the five source
archives with the existing TIGER ingestion functions using an isolated
directory and the manifest's exact input/output lengths and SHA-256 values
(no site join). Copy only verified administrative GeoJSONs and the frozen
manifest into a disposable fixture root, under `data/` and
`data/tiger/2025/manifest.json`; create `outputs/` and the explicit
`.public-admin-fixture` marker. Do not point the fixture at the live producer
root. With the locked geo/server dependencies and the repository plus
`tests/fixtures` on PYTHONPATH, set `PUBLIC_FIXTURE_ROOT` and `EVIDENCE` to
the separate fixture and receipt directories and execute
`python tests/fixtures/public_admin_replay.py`. This temporarily tests a
stale shadow, a same-length altered disposable copy, and an absent artifact;
it restores the original fixture bytes.

For browser replay, start `uvicorn public_admin_fixture:app --host 127.0.0.1
--port 8000` under the same fixture environment and Vite from
`server/frontend` with `VITE_API_BASE=http://127.0.0.1:8000
VITE_MUNICIPIOS_DELIVERY=geojson npm run dev -- --host 127.0.0.1`. From the repository root, run
`node server/frontend/tests/public-admin-runtime.mjs` with the approved Chromium executable
(`CHROME_BIN` or Playwright's installed browser). The fixture allows only
the six scoped public surface paths and refuses other sources. The app
shell uses explicit demo fallback, marker layers are disabled, and the
browser verifies the actual public response bytes and computed relations.
The scoped manifest is `.federation/public-admin-gui-capabilities.json`.
