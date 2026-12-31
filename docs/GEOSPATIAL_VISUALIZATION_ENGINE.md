# Geospatial Visualization Engine

`viz_engine/` renders reproducible, source-bound views of already-wired geospatial
data: a top-down map, a vertical cross-section along a transect, and a bounded 3D
scene. Every output ships with a machine-readable receipt. **A rendered picture is
never evidence of a connection.**

## Status

`DESIGN-IMPLEMENTED / FIXTURE-CERTIFIED / NOT ACTIVATED`. Automated tests use synthetic
data only (`tests/fixtures/viz/`; it says nothing about real Puerto Rico hydrology). An
operator can also freeze a snapshot from real data (USGS 3DEP terrain, NHD streams and
waterbodies and aquifer-band wells from AguaYLuz) with the `snapshot` command below; none
is committed. The adapters are read-only helpers that nothing calls in production. An HTTP
API and a Spatial-map panel exist (below) but are off by default and have no snapshot to
show until an operator points them at one. ILAP cluster geometry does not exist yet.

## Ownership

- Spiderweb-PR owns the renderer, its contracts and the presentation layer.
- AguaYLuz keeps hydrologic analysis and measurements; it is consumed through a
  read-only snapshot, never copied into a second hydrologic database.
- The engine never writes to a snapshot. Rendering is covered by a test that the
  input bytes are unchanged afterwards.

## Pipeline

```text
snapshot dir (snapshot.json + layers/*.json, every layer pinned by sha256)
  -> load_snapshot        refuses changed bytes (SnapshotIntegrityError)
  -> validate_snapshot    reference frames, identities, network, connections, wells
  -> render xy | section | 3d
  -> receipt              <artifact>.receipt.json next to the artifact
```

CLI:

```bash
python -m viz_engine.adapters.dem_3dep --acknowledge-no-commit   # downloads the terrain tiles
python -m viz_engine snapshot --aguayluz AGUAYLUZ_CHECKOUT --bbox W S E N --id ID --version V --out DIR
python -m viz_engine render --view xy|section|3d --snapshot DIR --config scene.json --out OUT
python -m viz_engine verify --artifact OUT/x.svg --receipt OUT/x.svg.receipt.json
```

See [Real-data snapshots](#real-data-snapshots). `render` exits 0 on `PASS` and 3 on `FAIL` (the artifact is still written, but
watermarked `VALIDATION FAILED - NOT FOR PUBLICATION`).

## Views

| View | Output | Controls (`schemas/viz_scene_v1.schema.json`) |
|---|---|---|
| `xy` | SVG: Horn hillshade (one embedded PNG, at most 1,000,000 DEM cells), waterbody, flow network, wells, connections | `extent`, `layers`, `date`, `width` |
| `section` | SVG: DEM profile along a transect, wells to depth, water level, connections | `transect`, `vertical_exaggeration`, `buffer_m`, `samples`, `date` |
| `3d` | glTF 2.0 (self-contained): terrain mesh, streams draped on it, well lines, connections | `vertical_exaggeration`, `date`; capped at 250,000 DEM cells |

`date` selects one measurement date in every view: features (wells and connections alike) whose
`observation_date` differs are left out; features with no date are always shown.

The section refuses (rather than clamps) a vertical exaggeration that would exceed
1,600 px. Well depths are read as feet below land surface, positive down, and
converted to metres (x0.3048); any other depth reference fails validation.

## Evidence classes and the drawing rule

Every feature carries `properties.evidence` in `observed | inferred | modeled |
unknown`; a missing or unrecognised value is treated as `unknown`.

| Class | Connection drawn as | Requires |
|---|---|---|
| `observed` | solid | `observation_ref` |
| `modeled` | long dash | `model_id` |
| `inferred` | dotted, labelled hypothesis | nothing (it is not evidence) |
| `unknown` | **never drawn as a link** | n/a |

A connection claiming `observed` or `modeled` without that backing fails
validation (`UNSUPPORTED_CONNECTION`); one whose endpoints are not snapshot
features fails (`CONNECTION_ENDPOINT_MISSING`).

## Validation gates

Any `error` issue makes the receipt `FAIL` and `publication_ready` false;
`export_publication()` then raises `PublicationBlocked`. It also re-checks the files on disk
against the validated render (artifact sha256 and receipt hash), so a later render into the same
output directory cannot be exported under an earlier run's `PASS`.

| Code | Trips when |
|---|---|
| `CRS_MISMATCH` / `DATUM_MISMATCH` / `UNIT_MISMATCH` | a layer's CRS, vertical datum or vertical unit differs from the snapshot's; nothing is silently reprojected |
| `UNSUPPORTED_VERTICAL_UNIT` | the snapshot's vertical unit is not metres; the renderers compute in metres and never convert elevations, so a consistently declared feet-based snapshot is refused rather than rendered wrongly |
| `DUPLICATE_FEATURE_ID` | one feature id appears more than once across layers |
| `MERGED_ID_WITHOUT_ADJUDICATION` | `merged_from` is set without `identity_adjudication` (proximity never merges identities: `CANDIDATE_NOT_IDENTITY`) |
| `REVERSED_FLOW` | a segment digitised downstream rises more than 1 m against the DEM. When the layer states `horizontal_accuracy_m`, the lowest ground within that distance of its lower end must exceed the highest ground within it of its upper end by more than 1 m. Pressurised pipelines are not tested |
| `DISCONNECTED_SEGMENT` | a segment is not in the main network and is not `network_role: isolated_declared` |
| `FRAGMENTED_NETWORK` (warning) | replaces `DISCONNECTED_SEGMENT` for a layer that declares `network_scope: multi_basin`, because separate rivers are not connected; gives the number of networks and lists segments touching no other |
| `MISSING_RASTER_COVERAGE` / `NO_RASTER` | the map extent, transect or a well falls outside the DEM or on nodata, or there is no DEM (a 3D run without a DEM still writes an empty glTF scene and a `FAIL` receipt) |
| `UNSUPPORTED_CONNECTION` / `CONNECTION_ENDPOINT_MISSING` | see above |
| `WELL_DEPTH_UNKNOWN` (warning) | a well has no `depth_ft`; it is shown at the surface only |
| `WELL_ALTITUDE_DISAGREES` (warning) | a well's published altitude is more than 1 m outside the range of the DEM cell it stands in, or is on another vertical datum and so was not compared |
| `DEPTH_REFERENCE_UNSUPPORTED` | a well's depth reference is not `below_land_surface` |

A layer file whose bytes no longer match the manifest is rejected before any
rendering (`SnapshotIntegrityError`).

## Receipt (`schemas/viz_receipt_v1.schema.json`)

Records: input snapshot id/version and manifest hash; every layer's id, kind,
sha256 and source; CRS, vertical datum, units and extent; each drawn feature id with
its evidence class and observation date; processing steps; renderer name, version,
Python version and repo commit; the full validation result; and the output file's
sha256. `render_id` hashes the render *inputs* (snapshot + view + config +
software) and is embedded in the artifact, so there is no circularity with the
output hash. Output is byte-reproducible: SVG and glTF are written by stdlib code
with fixed number formatting and no timestamps, and tests render twice and compare
bytes.

## Adapters (`viz_engine/adapters/`)

An adapter reads a frozen copy of a source read-only, writes a new snapshot directory
and pins it. It never invents data: a record without what the renderer needs is left
out and listed under the layer's `source.skipped`, which the receipt carries.

| Adapter | Source | Result |
|---|---|---|
| `AguaYLuzAquiferAdapter` | AguaYLuz `aquifer_band_registry.jsonl` (+ optional receipt) and either AguaYLuz `data/hydro/claims_usgs_sites.jsonl` (`sites=`) or a caller-supplied `viz_well_locations/v1` file | `wells` layer; latest revision per well; PRDNER/USGS condition bands, tier T2, carried in the properties. The registry has **no coordinates and no hole depth**, so a well is drawn only when one of those files gives it a position, joined on the USGS site number. The site inventory also gives finished depth and land-surface altitude, and its positions are `observed`; evidence from a locations file is whatever that file declares, else `unknown`. With no usable well the adapter raises `AdapterError`. |
| `AguaYLuzHydroAdapter` | An AguaYLuz checkout: `data/geo/streams/*.geojson`, `data/geo/pr_waterbodies.geojson` | `hydro_network` and `waterbody` layers. Segments share a node only when their end coordinates are identical; nothing is snapped. Downstream direction is claimed only where NHD publishes it (`flowdir: with_digitized`). Streams, canals and pipelines are `observed`; connectors, artificial paths and underground conduits are `inferred`. |
| `Dem3depAdapter` | USGS 3DEP 1 arc-second tiles in a local cache, each checked against its recorded sha256 | `raster_dem` layer on PRVD02: the tiles' own values, or the plain mean of N x N cells (`--factor N`). Needs `rasterio` and `numpy`. |
| `IlapClusterAdapter` | The YAML ledger from `scripts/rescore_ilap_clusters.py`, or a JSON list or `{"ilap_clusters": [...]}` shaped like `schemas/ilap_cluster.schema.json` | `areas` layer (Polygon only). A cluster is analytic, so it is always `inferred` whatever its evidence tier, and keeps `CANDIDATE_NOT_IDENTITY`. Rejected clusters, clusters without geometry and non-Polygon geometry are skipped. ILAP corridor candidates are not turned into connections. A geometry is the convex hull of the cluster's Pin positions, not a site outline. Today the registry holds no Pins (`pins: []`), so the real ledger is empty and raises `AdapterError`. |

The AguaYLuz and ILAP adapters write a planimetric snapshot (vertical datum `NOT_APPLICABLE`): the top-down map
works, section and 3D report `NO_RASTER` until a DEM is added. A well without
`depth_ft` is drawn at the surface only (`WELL_DEPTH_UNKNOWN` warning; not drawn in 3D).
When `layers` is not given, the top-down map draws every layer kind present, and the
terrain only if the snapshot has a DEM.

## Real-data snapshots

`python -m viz_engine snapshot` runs the adapters above and joins their layers with
`viz_engine/compose.py`, which copies each layer byte for byte and refuses parts that differ
in CRS, units or vertical datum, or that hold the same kind of layer twice.

- **Nothing is committed.** Tiles stay in `data/viz_dem_3dep/` (git-ignored), with a manifest
  of URL, sha256 and dates.
- **Vertical datum.** The tile metadata says NAVD88, which is not defined for Puerto Rico. The
  only project it names, `PR_PuertoRicoUSVI_D24`, is on PRVD02 (GEOID18). The layer is
  recorded as PRVD02 and carries both statements.
- **Horizontal datum.** NAD83 coordinates are used as EPSG:4326 without a shift, a difference
  of the order of a metre against a 30 m cell.
- **Flow direction** is always judged on the full 1 arc-second terrain, whatever resolution is
  drawn. NHD in Puerto Rico is mapped at 1:20,000, so 10.2 m is used as its accuracy
  (National Map Accuracy Standards, 1/50 inch).
- **Sections.** Every layer in a snapshot is validated, drawn or not. Build a section's
  snapshot with `--include wells`, so that its receipt covers only what it shows.

Pilots run on 2026-12-29, with AguaYLuz at commit `27651298a` (the branch of aguayluz-pr
#554, not merged at that time). Each was rendered twice with identical bytes:

| Pilot | Result |
|---|---|
| North-south section through USGS well 175934066364800 (Constancia 3, Ponce) | `PASS` |
| Ponce coast, map and 3D | `FAIL`: 7 NHD reaches run uphill against the terrain |
| Main island map | `FAIL`: 131 such reaches, and 4 extent sample points without terrain |

The uphill reaches are conflicts between two published sources. They are reported, not
corrected: the renderer does not edit AguaYLuz data, and the tolerance is not raised to make
a map pass.

## Export formats

`python -m viz_engine render ... --format png geotiff` writes these next to the SVG or glTF,
and the receipt lists each file with its sha256 under `outputs`.

| Format | Views | What it is |
|---|---|---|
| `png` | `xy`, `section` | The finished SVG drawn at 2x with matplotlib. An SVG feature it cannot draw is an error, not an omission. |
| `geotiff` | `xy` | The map area of that PNG in EPSG:4326, without title and legend. A picture: its values are colours. |
| `terrain_geotiff` | `xy` | The snapshot's elevations inside the map extent, not resampled, one pixel centred on each node. The vertical datum is in the `VERTICAL_DATUM` tag, not in the CRS. |
| `3dtiles` | `3d` | A zip with a 3D Tiles 1.1 `tileset.json` and the scene's glTF. |

A `FAIL` render gets only the PNG, which shows the watermark; the other formats are not
written, and nothing from it can be exported. The GeoTIFFs need `rasterio` (the `server`
extra); without it the receipt says they were not written.

A file that cannot be made for one picture never blocks the picture. A map that lies between
terrain nodes gets no `terrain_geotiff`, and a scene too wide for one flat tile gets no
`3dtiles`; the receipt's processing steps say why.

**Position of a 3D scene.** `asset.extras.placement` in the glTF holds the matrix that puts
its flat local metres on the globe, touching the ellipsoid at the middle of the terrain.
`flat_plane_error_m` is how far the flat scene is off at its edge (8.25 m for the 14 km Ponce
window); a scene more than 50 m off is refused as 3D Tiles. `geoid_offset` is `not_applied`:
heights above PRVD02 are used as ellipsoidal heights, so the scene is not a survey position.

## HTTP API and Spatial panel

`server/backend/viz_api.py` exposes the engine at `/v1/viz/*`. It is **off by default**:
`server/backend/main.py` mounts it only when `SPIDERWEB_VIZ_ENABLED=1`. Snapshots are
the immediate children of `SPIDERWEB_VIZ_SNAPSHOTS` (default `registry/viz_snapshots/`,
nothing committed there); renders are written under `SPIDERWEB_VIZ_OUTPUTS` (default
`outputs/viz/`).

| Route | Does |
|---|---|
| `GET /v1/viz/snapshots` | Lists the snapshots (id, version, CRS, datum, extent, layer kinds). |
| `POST /v1/viz/render` | Body `{snapshot, view, config, formats}`; `formats` is optional and lists extra formats for that view. Asking again for the same render keeps the formats already made. `config` is checked against `schemas/viz_scene_v1.schema.json`. Returns the receipt and URLs for the artifact, receipt and export. `404` unknown snapshot, `409` a layer no longer matches its pinned hash, `422` bad id, config or exaggeration, or a section without a transect. |
| `GET /v1/viz/renders/{render_id}/artifact`, `/receipt` | The stored files. The artifact is served with `Content-Security-Policy: sandbox` and `nosniff`. `?format=png` picks an extra format; `404` if the receipt does not list it. |
| `GET /v1/viz/renders/{render_id}/export` | The artifact as a download, or `409` unless the receipt is PASS and the files on disk still match it. Also takes `?format=`. |

Clients name a snapshot by id (`^[a-z0-9_-]+$`); no client-supplied path is opened, and every id is also resolved with `realpath` and refused (422) if it leaves its directory, so a symlink inside the snapshots or outputs directory cannot lead elsewhere. A
render is stored under its `render_id`, so the same request always gives the same files.
A failed validation still returns the watermarked image and receipt, but never an export.

`server/frontend/src/spatial/viz/` holds the panel (`VizPanel`, `ReceiptSummary`,
`vizApi`), shown in the Spatial module's Section tool below the control cross-section, in 2D and 3D mode. It hides
itself when the routes are off or no snapshot is registered. Controls: snapshot, view,
layers, measurement date, vertical exaggeration, an extent and a typed two-point
transect. The image is shown as an `<img>`; a 3D scene can be downloaded or shown in the 3D map. Export is disabled
unless the receipt is PASS.

On the 2D map, "Draw transect on map" and "Draw extent on map" take two clicks and fill
those fields; "Use current view" fills the extent. The fields stay editable, and whatever
they hold is outlined on the map. Escape cancels. Drawing and the spatial tools share one
click lock, so starting either switches the other off. A drawn line only says where to
render: it is never stored as a feature or as evidence. `useVizDrawing` holds this logic
and is not available in 3D mode.

"Show in the 3D map" loads the glTF (`vizScene`), refuses it if its `render_id` is not the
receipt's, and shows it in Cesium at its recorded `placement` (`cesiumVizScene`). Nothing
else is drawn with it: Google's mesh, the globe and the site markers are hidden until it is
closed, and a reconstruction takes its place. The light is fixed, so the relief does not
depend on the time of day. The scene's own caption (`VizSceneOverlay`) always shows a failed
validation, the exaggeration, the colour key, and that a drawn line is not evidence.
In 3D, lines cannot be dashed, so colour alone tells the evidence class: streams are blue
when observed, purple when modeled, orange when inferred and grey when unknown.

## Contracts and fixtures

- `schemas/viz_snapshot_v1.schema.json`, `viz_scene_v1.schema.json`,
  `viz_receipt_v1.schema.json`. These are engine-local; they are not release-pipeline
  artifacts and are deliberately not listed in `schemas/schema_index.json`.
- `tests/fixtures/viz/build_pilot_fixture.py` regenerates the synthetic snapshot and
  scene configs.
- `tests/fixtures/viz/adapters/` holds small copies of two AguaYLuz registry rows and
  receipt, a synthetic well-locations file (coordinates are invented, evidence
  `unknown`) and synthetic ILAP clusters.
- Tests: `tests/test_viz_engine.py`, `tests/test_viz_engine_negative.py`,
  `tests/test_viz_engine_adapters.py`, `tests/test_viz_engine_real_data.py`,
  `tests/test_viz_exports.py`, `tests/test_viz_api.py` (`make test-viz`); the panel
  is covered by `viz.test.tsx` and `vizDrawing.test.tsx` in
  `server/frontend/src/spatial/viz/`, and the 3D view by
  `server/frontend/src/spatial/runtime/cesiumVizScene.test.ts` and
  `server/frontend/src/modules/SpatialIntelligence.vizScene.test.tsx` (`npm test`).

## Not built yet

GeoJSON export, temporal wet/dry comparison, hydrostratigraphic
layers and volumes, and real ILAP Pins (the registry holds none). Promoting any of this as a
shared federation contract needs a `federation-spatial-impact/1.0` report and hub
coordination (`thehub-pr` owns correlation authority).
