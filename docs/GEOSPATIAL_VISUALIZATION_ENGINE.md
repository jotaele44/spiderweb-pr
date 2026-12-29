# Geospatial Visualization Engine

`viz_engine/` renders reproducible, source-bound views of already-wired geospatial
data: a top-down map, a vertical cross-section along a transect, and a bounded 3D
scene. Every output ships with a machine-readable receipt. **A rendered picture is
never evidence of a connection.**

## Status

`DESIGN-IMPLEMENTED / FIXTURE-CERTIFIED / NOT ACTIVATED`. The engine is exercised
only against the synthetic snapshot in `tests/fixtures/viz/pilot_snapshot/`
(invented data; it says nothing about real Puerto Rico hydrology) and against tiny
fixture copies of the AguaYLuz and ILAP sources. Two adapters exist (below) but they
are read-only helpers that nothing calls in production. An HTTP API and a Spatial-map
panel exist (below) but are off by default and have no snapshot to show until an
operator points them at one. Real-data wiring (NHD flowlines, 3DEP/GEBCO DEM, real well
coordinates and ILAP cluster geometry) is a later change; the NHD/NID acquisition gates in
`docs/PR_HYDROGRAPHY_MAX_VECTOR_STATUS_v0_1.md` are still open.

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
python -m viz_engine render --view xy|section|3d --snapshot DIR --config scene.json --out OUT
python -m viz_engine verify --artifact OUT/x.svg --receipt OUT/x.svg.receipt.json
```

`render` exits 0 on `PASS` and 3 on `FAIL` (the artifact is still written, but
watermarked `VALIDATION FAILED - NOT FOR PUBLICATION`).

## Views

| View | Output | Controls (`schemas/viz_scene_v1.schema.json`) |
|---|---|---|
| `xy` | SVG: Horn hillshade, waterbody, flow network, wells, connections | `extent`, `layers`, `date`, `width` |
| `section` | SVG: DEM profile along a transect, wells to depth, water level, connections | `transect`, `vertical_exaggeration`, `buffer_m`, `samples`, `date` |
| `3d` | glTF 2.0 (self-contained): terrain mesh, well lines, connections | `vertical_exaggeration`, `date`; capped at 250,000 DEM cells |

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
| `REVERSED_FLOW` | a segment digitised downstream rises more than 1 m against the DEM |
| `DISCONNECTED_SEGMENT` | a segment is not in the main network and is not `network_role: isolated_declared` |
| `MISSING_RASTER_COVERAGE` / `NO_RASTER` | the map extent, transect or a well falls outside the DEM or on nodata, or there is no DEM (a 3D run without a DEM still writes an empty glTF scene and a `FAIL` receipt) |
| `UNSUPPORTED_CONNECTION` / `CONNECTION_ENDPOINT_MISSING` | see above |
| `WELL_DEPTH_UNKNOWN` (warning) | a well has no `depth_ft`; it is shown at the surface only |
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
| `AguaYLuzAquiferAdapter` | AguaYLuz `aquifer_band_registry.jsonl` (+ optional receipt) and a caller-supplied `viz_well_locations/v1` file | `wells` layer; latest revision per well; PRDNER/USGS condition bands, tier T2, carried in the properties. The registry has **no coordinates and no hole depth**, so a well is drawn only when the locations file gives it a position; evidence for that position is whatever the locations file declares, else `unknown`. With no usable well the adapter raises `AdapterError`. |
| `IlapClusterAdapter` | JSON list or `{"ilap_clusters": [...]}` shaped like `schemas/ilap_cluster.schema.json` | `areas` layer (Polygon only). A cluster is analytic, so it is always `inferred` whatever its evidence tier, and keeps `CANDIDATE_NOT_IDENTITY`. Rejected clusters, clusters without geometry and non-Polygon geometry are skipped. ILAP corridor candidates are not turned into connections. Today the repo holds no cluster geometry (`ilap_clusters: []`), so real input raises `AdapterError`. |

Both write a planimetric snapshot (vertical datum `NOT_APPLICABLE`): the top-down map
works, section and 3D report `NO_RASTER` until a DEM is added. A well without
`depth_ft` is drawn at the surface only (`WELL_DEPTH_UNKNOWN` warning; not drawn in 3D).
When `layers` is not given, the top-down map draws every layer kind present, and the
terrain only if the snapshot has a DEM.

## HTTP API and Spatial panel

`server/backend/viz_api.py` exposes the engine at `/v1/viz/*`. It is **off by default**:
`server/backend/main.py` mounts it only when `SPIDERWEB_VIZ_ENABLED=1`. Snapshots are
the immediate children of `SPIDERWEB_VIZ_SNAPSHOTS` (default `registry/viz_snapshots/`,
nothing committed there); renders are written under `SPIDERWEB_VIZ_OUTPUTS` (default
`outputs/viz/`).

| Route | Does |
|---|---|
| `GET /v1/viz/snapshots` | Lists the snapshots (id, version, CRS, datum, extent, layer kinds). |
| `POST /v1/viz/render` | Body `{snapshot, view, config}`; `config` is checked against `schemas/viz_scene_v1.schema.json`. Returns the receipt and URLs for the artifact, receipt and export. `404` unknown snapshot, `409` a layer no longer matches its pinned hash, `422` bad id, config or exaggeration, or a section without a transect. |
| `GET /v1/viz/renders/{render_id}/artifact`, `/receipt` | The stored files. The artifact is served with `Content-Security-Policy: sandbox` and `nosniff`. |
| `GET /v1/viz/renders/{render_id}/export` | The artifact as a download, or `409` unless the receipt is PASS and the files on disk still match it. |

Clients name a snapshot by id (`^[a-z0-9_-]+$`); no client-supplied path is opened, and every id is also resolved with `realpath` and refused (422) if it leaves its directory, so a symlink inside the snapshots or outputs directory cannot lead elsewhere. A
render is stored under its `render_id`, so the same request always gives the same files.
A failed validation still returns the watermarked image and receipt, but never an export.

`server/frontend/src/spatial/viz/` holds the panel (`VizPanel`, `ReceiptSummary`,
`vizApi`), shown in the Spatial module's 2D mode below the control cross-section. It hides
itself when the routes are off or no snapshot is registered. Controls: snapshot, view,
layers, measurement date, vertical exaggeration, an extent and a typed two-point
transect. The image is shown as an `<img>`; 3D is a download link. Export is disabled
unless the receipt is PASS. An in-browser 3D view is not built yet.

On the 2D map, "Draw transect on map" and "Draw extent on map" take two clicks and fill
those fields; "Use current view" fills the extent. The fields stay editable, and whatever
they hold is outlined on the map. Escape cancels. Drawing and the spatial tools share one
click lock, so starting either switches the other off. A drawn line only says where to
render: it is never stored as a feature or as evidence. `useVizDrawing` holds this logic
and is not available in 3D mode.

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
  `tests/test_viz_engine_adapters.py`, `tests/test_viz_api.py` (`make test-viz`); the panel
  is covered by `viz.test.tsx` and `vizDrawing.test.tsx` in
  `server/frontend/src/spatial/viz/` (`npm test`).

## Not built yet

PNG/GeoTIFF/GeoJSON/3D Tiles export, temporal wet/dry comparison, hydrostratigraphic
layers and volumes, real well coordinates and ILAP cluster geometry for the adapters, composing an adapter snapshot with a DEM, and the map-based
controls (an in-browser Cesium 3D view;
the existing `server/frontend/src/spatial/runtime/` runtimes are the intended consumers
of the same scene and receipt JSON). Promoting any of this as a
shared federation contract needs a `federation-spatial-impact/1.0` report and hub
coordination (`thehub-pr` owns correlation authority).
