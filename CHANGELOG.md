# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project aims to adhere to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Releases are cut by pushing a `v*` tag, which the `release` workflow turns into a
GitHub Release using the matching section below (T6-53).

## [Unreleased]

### Changed
- **One error base for library code (SPW-003).** All 48 error classes in
  `spiderweb/` and `pipeline/` now derive from the new
  `spiderweb.errors.SpiderwebError`, which adds a stable `code` and `to_dict()`.
  Each class keeps its builtin parent (`ValueError`, `RuntimeError`).
- **Narrower exception handlers in library code.** 29 of the 38 blind `except Exception`
  clauses now catch only what they expect (`sqlite3.Error`,
  `(TypeError, ValueError)`, `ImportError`, ...). In
  `pipeline/aircraft_intelligence.py`, three that silently passed now log a
  warning. The nine that remain wrap and re-raise or carry a reason, and ruff
  `BLE001` now gates `spiderweb/` and `pipeline/`. A bug inside one of the
  intelligence modules now raises instead of looking like an empty result.
- **One status authority and wider bug-class gate.**
  `docs/unfinished_implementation_ledger.v1.json` is now the single status
  authority. It has been re-scored (71.8), every open item carries a
  `blocker_class`, and the new audit findings are tracked as SPW-009..017. The
  older audits (`AUDIT.md`, `MATURITY_AUDIT.md`, `ROAD_TO_100.md`,
  `BLOCKERS_AND_UNBLOCK_PLAN_2026-09-28.md`) are marked as superseded snapshots,
  and `docs/OPTIMIZATION_STRATEGY_2026-12-28.md` records the audit and the
  ordered strategy.
- CI gates bug-class ruff rules (`F821,F811,F822,F823,F632,F7,E9`) across every
  Python file, also available as `make lint-bugs`. The coverage floor is raised
  from 62 to 64 to match the README badge. The Makefile `LINT_PATHS` now matches
  CI, and `make validate-schemas` calls `scripts/validate_schemas.py`.
- **The coverage gate now measures the whole `spiderweb` package**, not just
  `spiderweb.subsurface` and `spiderweb.access_points`. Total coverage is 78.69%,
  and the CI floor is raised from 64 to 76.
- **Ruff's long-line check (E501) now fires past 120 characters instead of 88.**
  Black and ruff's import wrapping stay at 88. Safe ruff fixes (import sorting,
  unused imports, f-strings without placeholders, trailing newlines) are applied
  across 252 files. Repo-wide findings drop from 6,716 to 1,200.
- **Repo-wide ruff ratchet.** The new `tools/check_ruff_ratchet.py` runs in the
  CI `lint` job and as `make lint-ratchet`. Every tracked Python file must pass
  `ruff check` unless it is listed in `tools/ruff_denylist.txt` (185 files; 626 of
  811 are clean). It also fails when a listed file is clean, so the list only
  shrinks.

### Fixed
- `pipeline/normalize_locations.py` used `List` without importing it. Redundant
  re-imports are removed from `tests/test_query_llm.py` and
  `tests/test_rag_pipeline.py`.
- **Opening Reconstruction from the 3D view now centres the site.** The camera
  aimed before the panel's size was known, which left part of the site behind it.
- **A reconstruction's aerial photo now stops at the site's boundary.** Its edge
  pixels were stretched over everything beyond it, which could pass for real
  ground. Outside the site there is now only the plain background.
- **Visualization API path handling.** `/v1/viz/*` now resolves snapshot and render ids with
  `realpath` and refuses any that leave their directory (symlinks included), and refuses a
  stored receipt that names a file outside its render. Ids were already restricted to
  `^[a-z0-9_-]+$`; this closes the symlink case and addresses the CodeQL path-expression
  findings. The routes remain off by default.

### Added
- **ILAP cluster geometry.** `scripts/rescore_ilap_clusters.py` now derives each cluster's
  geometry as the convex hull of its Pins' positions, records which Pins were used or left
  out, and gives `null` rather than a buffer when three distinct positions are not
  available. The visualization engine reads the ledger directly. The ledger's `role_mix` is
  now a list of roles, as `schemas/ilap_cluster.schema.json` always required; it was a map of
  counts. Real output stays empty until Pins are entered.
- **Visualization engine scenes in the 3D map.** A rendered 3D scene opens in Cesium at its
  recorded position, alone, with a failed validation, the exaggeration and the evidence
  note on the picture. The glTF now has terrain normals, correct colours, and a separate
  colour for modeled and inferred streams. The Section tool also opens in 3D mode.
- **PNG, GeoTIFF and 3D Tiles from the visualization engine.** `--format` on the command
  line, `formats` in the API and a picker in the panel. The receipt lists every file with
  its hash. A render that fails validation gets only a watermarked PNG and cannot be
  exported in any format.
- **Draw on the map for the visualization panel.** Two clicks on the 2D map fill the
  panel's transect or extent, and "Use current view" fills the extent. The spatial tools
  and drawing switch each other off. The panel still appears only when the
  visualization API is turned on.
- **Real-data snapshots for the visualization engine.** `python -m viz_engine snapshot`
  freezes USGS 3DEP terrain, NHD streams and waterbodies and aquifer-band wells for any
  Puerto Rico window, read-only from an AguaYLuz checkout and a local tile cache. Terrain is
  one embedded image, streams are draped in 3D, and flow direction is judged on
  full-resolution terrain within NHD's mapping accuracy. Layers covering several river
  basins no longer fail for being separate networks. The first real section passes; the
  first real maps fail validation because some NHD reaches run uphill, and are reported as
  such. See `docs/GEOSPATIAL_VISUALIZATION_ENGINE.md`.
- **A 3D model builder.** `python -m model_builder` turns a readable recipe into a
  true-scale `.glb` model: walls with doors, windows and arches, roofs, stairs,
  domes, towers, trusses and cables. It gathers lidar, aerial photos and archive
  drawings for a place, measures them, and reports how far the model is from the
  lidar. Every part says whether it was measured, taken from a source, or guessed.
  See `docs/MODEL_BUILDER.md`.
- **Landforms**: `python -m model_builder land` builds real terrain with the rock below
  it anywhere in Puerto Rico, from USGS elevation and a scanned geologic map, traces
  rivers and measures valleys. The first is the Cañón de San Cristóbal, a new
  Reconstruction site. See `docs/MODEL_BUILDER.md`.
- **Fixed: the ground of the Arecibo Observatory site was out of place**, by up to 56 m
  north-south at its edges and a few metres at the dish. The elevation server had
  widened the area asked for. The ground and rock layers are rebuilt.
- **Detailed 3D models in Reconstruction**, with shadows. Click a part to see how it
  is known, or colour the whole model by it. The Arecibo Telescope is now shown as
  the lidar measured it, and Porta Coeli in San Germán is a new site.
- **Slice the ground in Reconstruction, starting with the Arecibo Observatory
  sinkhole.** A block of real USGS terrain can be cut north-south or east-west to
  show the rock layers below. Mapped boundaries are solid, estimated ones dashed,
  and what is not known is grey. The telescope's dish, towers, platform and cables
  follow its history from before 1960 to the collapse in 2020, with a measuring
  line in metres and feet. `tools/build_reconstruction_land.py` rebuilds the
  terrain and layers from the USGS sources.
- **Reconstruction mode in the 3D view.** A new panel on the Spatial tab plays
  a site's history: dated steps, structures that appear, change and disappear, a
  camera that flies to each step, and a swipe comparison of any two dates. Every
  step shows its date, sources and "geometry approximate"; inferred and planned
  structures look different from documented ones, and a site file with an
  unsourced structure is refused. Ships with a made-up demo site. Google's 3D
  buildings are hidden while the panel is open. Format and limits:
  `docs/RECONSTRUCTION_MODE.md`.
- **Pin information panel on the Spatial map.** Hovering a site marker, or a
  point of a catalog layer that is switched on, opens a preview at once on the
  side of the map with fewer pins, or on the other side where it would cover
  the hovered pin. It lists every pin under the pointer (arrows
  and a picker step between overlapping ones) and scrolls through all of the
  pin's fields with their data types, its sources and its content previews.
  Clicking opens the full panel and still selects the site, so the inspector
  follows as before. 2D map only, and not while a spatial tool holds the map
  (`server/frontend/src/spatial/pins/`; the panel is the federation's shared
  `src/components/pin-info/`, ported to TypeScript).
- **Infrastructure types in the producer federation schemas.** Entity types
  `infrastructure_facility` and `infrastructure_component`, and relationship
  type `located_at`, at aguayluz-pr's request. Additive: nothing emits them
  yet, and the golden package and hub schemas are unchanged. Rules for a future
  lane are in `docs/ARCHITECTURE.md`.
- **Site markers and municipio outlines in the 3D view.** The Cesium regional
  view showed only its base. It now draws the sites the marker toggles allow
  and, while Municipios is on, the municipio outlines
  (`SpatialRuntime.setOverlays`, `src/spatial/runtime/sceneOverlays.ts`). These
  are overlays handed to the scene, not catalog bindings: every binding stays
  `cesium_enabled: false`. No terrain, and no other catalog layers in 3D.
- **Offline base map in the desktop app.** `GET /basemap/{z}/{x}/{y}.png`
  (`server/backend/basemap_tiles.py`) serves base-map tiles from a disk cache
  and fetches each from OpenStreetMap once on a miss; the desktop build points
  the map at it, so areas viewed online are drawn again offline. Budget
  `BASEMAP_TILE_CACHE_MAX_BYTES` (default 300 MiB). Zooms 0-6 worldwide, 7-19
  for the Puerto Rico / USVI region only; no bulk pre-fetch. Dev and server
  builds are unchanged. `DiskTileCache` now also holds a non-ERI namespace.
- **Layer tree driven by the layer catalog.** The Spatial module's layer
  control lists every layer `GET /gis/catalog` serves as GeoJSON, grouped by
  category, instead of five hard-coded ones (`server/frontend/src/spatial/layers/`).
  A layer with no data file on the deployment is marked "no data"; layers
  switched on are the ones Identify and Area query use. With the backend
  unreachable the five original layers remain. No new tile sources.
- **Area query by current view or radius.** The Spatial tools' backend query
  (renamed from "Polygon query" to "Area query") can now take its area from the
  map as framed or from a radius around a clicked point, as well as a drawn
  polygon. It uses the `bbox` and `radius` geometries `POST /gis/query` and
  `/gis/export` already accepted; the backend is unchanged.
- **Back and Forward move between modules.** Switching module now adds a
  browser history entry (`useModuleRoute.ts`); the Spatial map's own URL updates
  still replace the current entry, so panning does not fill the history.
- **Visualization engine HTTP API and Spatial panel (off by default).** `/v1/viz/*`
  (`server/backend/viz_api.py`) renders a registered snapshot and serves the image with
  its receipt; it is mounted only when `SPIDERWEB_VIZ_ENABLED=1`. Snapshots are named by
  id from one allow-listed directory, a failed validation is shown watermarked but never
  exportable, and the artifact is served sandboxed. A panel in the Spatial module's 2D
  mode (`server/frontend/src/spatial/viz/`) drives it and shows the receipt; it hides
  itself when the routes are off. Fixture-only; no snapshot is registered by default. See
  `docs/GEOSPATIAL_VISUALIZATION_ENGINE.md`.
- **Visualization engine adapters (`viz_engine/adapters/`).** Read-only adapters turn a
  frozen copy of AguaYLuz's aquifer-band registry (wells, with caller-supplied
  coordinates) and ILAP cluster records into pinned snapshots. Nothing is invented:
  records without coordinates or geometry are skipped and listed in the receipt, ILAP
  clusters are always `inferred`, and the top-down map gains an `areas` layer. A well
  without a depth is drawn at the surface only. Still fixture-only. See
  `docs/GEOSPATIAL_VISUALIZATION_ENGINE.md`.
- **Links open a module.** The open module is kept in the URL fragment
  (`#mod=spatial`), so a shared link lands on that module instead of Command; a
  Spatial map link (`#map=…&eri=…`) without `mod` also opens the map. Tabs switch
  with `replaceState`, so the back button still does not move between modules.
- **Route registry:** `registry/roads/pr_routes.json` lists 1,222 Puerto Rico route numbers built from
  Census TIGER/Line 2025. Each record gives the route's number band and ramal flag, the municipios it
  runs through with bounding boxes, and its name variants. A manifest holds the source and registry
  SHA-256 for consumers to pin. Schema `schemas/pr_route.schema.json`, builder
  `spiderweb_pr_road_name_gazetteer_ingest/pipeline/build_route_registry.py`.

### Fixed
- **One failed tile no longer drops a reconstruction's whole aerial photo.**
  Failed tiles are retried twice, the rest of the photo stays, and the caption
  says when part of it is missing. When two dates are compared, a photo that
  cannot be loaded no longer takes the other date's photo with it. A flight used
  by two sites is now laid out afresh when the site changes.
- **Pins that share a point now each get their own entry in the pin information panel.** The panel told
  features apart by layer, feature id, coordinates and cluster id, so features without an id
  at the same point merged into one, and the overlapping-pin arrows and picker could not reach
  the rest. Features with neither an id nor a cluster id are now also told apart by their
  properties, keys sorted, so the copies one feature leaves in neighbouring map tiles still
  merge (`server/frontend/src/components/pin-info/mapPinHover.ts`).
- **EarthGPT imagery bridge and priis.db import.** Before this, three things failed.
  The GIBS provider never loaded (wrong class name) and fell back to OSM without a word.
  The importer could not read ranked targets, which carry `centroid_lat`/`centroid_lon`
  rather than `lat`/`lon`: the CLI exited 3 on its default input and the LLM tool wrote
  them at (0, 0). `analyze_location` also reported a provider it never fetched from.
  `earthgpt/tiles_provider.py` now returns the provider that served each tile, and
  `pipeline.analyze_node` takes an optional `fetch=`. `integration/earthgpt_sqlite_import.py`
  is the single import path: it detects tile and corridor rows and skips rows without
  coordinates and failed tiles. Site and anomaly IDs are keyed on coordinates, and every
  site is tagged `earthgpt_predicted`. `llm/earthgpt_tool.py` reuses it. Seam chains carry
  no coordinates and are no longer accepted.
  Anomaly rows follow the PRIIS API contract the frontend validates
  (`server/frontend/src/schemas/priis.ts`): category `imagery` (tiles) or `spatial`
  (corridors), band `lo`/`md`/`hi`, score 0–1, factors as `{tag, note}`, and JSON arrays
  for contracts and events. A location rescored below the anomaly threshold has its earlier
  importer-written anomaly removed rather than left stale.
- **Visualization engine review findings.** Publication export now re-verifies the
  artifact and receipt on disk; a non-metre vertical unit is rejected
  (`UNSUPPORTED_VERTICAL_UNIT`); a 3D run without a DEM reports `NO_RASTER` instead of
  crashing; and the selected measurement date also filters connections in the section and
  3D views. See `docs/GEOSPATIAL_VISUALIZATION_ENGINE.md`.
- **`sample_raster` now interpolates at the point.** The shared sampler in
  `scripts/check_3dep_vertical_realization.py` took the pixel position from
  `DatasetReader.index(op=float)`, which casts it to int (rasterio 1.4.4, 1.5.0, 1.5.2).
  So it returned the mean of the four cells around the containing pixel's top-left
  corner. It now uses the inverse geotransform (`fractional_pixel`).
  - TNM API lookups now reject an answer that has no items (HTTP 200 error objects were
    read as "no tiles"), retry up to six times, and take the union of three answers.
  - Geoid grids shared between threads are read under a lock.
  - Re-run receipts:
    - `3dep_vertical_realization_2026-12-15` replaces `_2026-11-26`;
    - `ngs_benchmarks_2026-12-15` replaces `_2026-12-03`;
    - `lidar_2016_vs_2018_2026-12-15` replaces `_2026-12-03`.

    Each records its sampling and its lookups. The place-pattern receipt's checkpoint
    block was rewritten in place.
  - Validation: every old value equals the defect reproduced at the pixel corner. Every
    new value equals the fixed sampler. The fixed geoid heights equal PROJ `vgridshift`.
  - Results:
    - D24 - checkpoint is now -0.011 m (RMSE 0.044 m; USGS reports 4.50 cm), was -0.006 m.
    - 2018 - checkpoint is +0.022 m, was +0.029 m.
    - At 39 bench marks, D24 reads -0.019 m (was -0.001 m) and 2018 +0.058 m (was
      +0.069 m).
    - The checkpoint-benchmark gap in D24 - 2018 grows from 0.035 to 0.041 m.
    - The NGS geoid check now fits both models: GEOID12B +0.008 m, was +0.122 m.
    - Every 2016 - 2018 figure is unchanged, and so is the place-pattern verdict. See
      "Sampler correction" in `docs/sources/dem_lidar_comparison.md`.
- **The flight-line script's TNM tile lists are paged strictly.**
  `scripts/attribute_lidar_2016_offsets.py` paged the TNM API on its own: an empty page
  ended the listing without an error, and an item the API repeats at a later offset was
  kept.
  - It now uses `tnm_listing` (`scripts/check_3dep_vertical_realization.py`). An error,
    malformed or empty page before the total is asked again, a repeat is dropped, and
    each list is the union of three answers. `fetch` records the answers in its catalogue.
  - New `lists` subcommand: receipt `evidence/dem_sources/lidar_2016_tile_lists_2026-12-22/`.
  - Checked, the lists D used were complete:
    - 293 2018 DEM tiles, equal to the USGS S3 staged listing;
    - 4,453 2016 tiles, equal to the rockyweb index and both S3 folders.
  - The one repeated row is the API's: every answer has total 489 and 488 URLs. It
    could not change a value, and the flight-line receipt stands.
  - NOAA 8630 lacks one full inland 2016 tile, `19QGA58002700`. See "Tile lists of the
    flight-line section" in `docs/sources/dem_lidar_comparison.md`.

### Added
- **Persistent cache for NOAA imagery tiles.** Rendered tiles are now kept on
  disk (the desktop workspace when `SPIDERWEB_DATA_HOME` is set, else
  `cache/eri_imagery/`), so a tile renders from NOAA once and then loads in
  milliseconds, across restarts and offline. Budget `ERI_TILE_CACHE_MAX_BYTES`,
  default 500 MiB, least recently viewed tiles evicted first.
  `scripts/prewarm_eri_tiles.py` renders an area ahead of time. The image
  footprint cache moved to the same workspace directory, so read-only desktop
  installs now keep it too.
- The 2016 Commonwealth lidar (USGS project PR_PuertoRico_2015, NOAA dataset 8630)
  is recorded from its own metadata (`scripts/check_3dep_vertical_realization.py
  --collection 2016`, receipt under
  `evidence/dem_sources/3dep_vertical_realization_2026-11-30/`): PRVD02 through GEOID12B
  in the vendor metadata of the USGS deliverables, where the elevation inventory says
  NAVD88; collected in two campaigns, 2016-01-26 to 2016-05-15 and 2016-12-08 to
  2017-03-16. NOAA's Digital Coast copy is re-referenced to PRVD02 through GEOID18.
  The 2018 project's own comparison with this collection is cited as provider
  documentation of degraded 2018 ground detection under post-Maria regrowth.
- FED-GEO-SAR-001 preparation (`docs/geo_sar/`). A durable job ledger for
  geographic acquisition work (`spiderweb/geo_sar/jobs.py`, worker
  `scripts/geo_sar_worker.py`): SQLite, leases with generation fencing,
  checkpoints, one recorded effect per content hash, append-only history, grants
  that fail closed. The ten mandatory durability tests pass with real worker
  processes and `SIGKILL` (`tests/test_geo_sar_job_durability.py`); retrieval is
  exercised against local files only and unattended-running certification is
  withheld. A bounded, metadata-only discovery for one pilot extent
  (`scripts/geo_sar_pilot_discovery.py`): 29 requests under a 150-request grant,
  every response kept under `evidence/geo_sar/pilot_001/discovery/`, offline
  replay reproduces `registry/geo_sar/pilot_001_asset_ledger.json`. All 28
  files of the 2018 and D24 1 m surveys over the extent now have footprints read
  from the files and are bound to 42 Grid V2 L0 cells; no file was downloaded.
  Candidate registries for comparison methods and gap classes, with schemas.
  Six pilot gaps recorded, among them that zone 20N files are not file-for-file
  alternates of zone 19N files. `tools/source_manifestation_seed.py` gains
  `footprint_from_header`, split out of `read_geotiff_footprint` without changing
  its behaviour.
- Every gridded DEM compared against 3DEP 1 m lidar at eight stratified sites
  (`docs/sources/dem_lidar_comparison.md`, `scripts/run_dem_vs_3dep_lidar.py`, sites
  in `data_sources/elevation/lidar_comparison_tiles.json`, receipt under
  `evidence/dem_sources/lidar_comparison_2026-11-26/`). Lidar is averaged onto each
  DEM's own grid and moved to its datum through its survey's own geoid (GEOID12B for
  2018, GEOID18 for D24), a NAD83(2011) to ITRF2014 Helmert at the survey epoch and
  EGM96 or EGM2008. Median DEM minus lidar: NASADEM +1.86 m, SRTMGL1 +3.61 m, AW3D30
  +4.14 m, COP30 +4.38 m, CUDEM 1/9" -0.02 m; D24 minus 2018 lidar -0.14 m as
  published and -0.15 m on one geoid. The conflict checker gains an `abs_at_most`
  check. The 2018 3DEP product is now `usgs_3dep_1m_pr_prvi_2018` (TNM projects
  PR_PRVI_A_2018 to PR_PRVI_H_2018).
- Each 3DEP survey's geoid realization, from its own project metadata
  (`scripts/check_3dep_vertical_realization.py`, receipt under
  `evidence/dem_sources/3dep_vertical_realization_2026-12-15/`, re-run after the
  `sample_raster` fix under Fixed): 2018 is PRVD02
  through GEOID12B (vendor FGDC metadata of blocks A, D, E, F, H), D24 is PRVD02
  through GEOID18 (LPC reports of all six parts). The catalog now records PRVD02
  with a new optional `geoid_model` for the 2018 and D24 DEMs and the 2018 point
  cloud, keeps the NAVD88 wording as stated, and holds conflict
  `3dep_vertical_datum_label` open. At USGS's 91 D24 checkpoints, D24 is -0.011 m
  (median) and 2018 on a GEOID18 basis +0.022 m (-0.006 and +0.029 m before that fix).
  The merge policy keeps products on
  one datum but different geoids in one group as separate layers
  (`same_group_separate_layers`, with `layer_groups()`), so their difference
  stays measurable.
- Both 3DEP surveys tested against NGS leveled PRVD02 bench marks, heights neither
  survey produced (`scripts/check_3dep_ngs_benchmarks.py`, receipt
  `evidence/dem_sources/ngs_benchmarks_2026-12-15/benchmarks.json`, re-run after the
  `sample_raster` fix). The NGS Data Explorer returns 72 usable adjusted marks at six of
  the eight comparison sites. At the 39 ground-level marks, D24 reads -0.019 m and 2018
  +0.058 m on a GEOID18 basis (medians), against +0.022 m for 2018 at the D24
  checkpoints (-0.001, +0.069 and +0.029 m before the fix). The bench marks are
  added to both DEMs' vertical-datum basis. `docs/sources/dem_lidar_comparison.md`
  gains a section and logs the island-wide 2018 offset as an open lead.
- The 2016 Commonwealth lidar DEM compared with the 2018 lidar on flat ground
  (`scripts/compare_lidar_2016_2018.py`, receipt
  `evidence/dem_sources/lidar_2016_vs_2018_2026-12-15/`, re-run after the
  `sample_raster` fix with the same 2016 - 2018 results). The DEM is registered as a
  31st catalog product, `usgs_3dep_opr_pr_puertorico_2015` (PRVD02 through GEOID12B,
  published only as Original Product Resolution tiles). The tile config records its 72
  tiles over a 3 x 3 km core at each site. The catalog now accounts for 72 elevation
  registrations in 22 files.
  - The comparison masks open flat ground by slope and ESA WorldCover 2021, with tree
    cover and built-up land as contrast. D24 is the control on a GEOID18 basis, and the
    91 D24 checkpoints are sampled as well.
  - 2016 - 2018 is a level difference between the surveys, the same on open,
    tree-covered and built-up ground. It runs from +0.060 m (Cayey) to -0.282 m
    (Guánica) between sites and changes between 1.5 km tiles of one site.
  - D24 - 2018 hardly moves on the same pixels (tile-median standard deviation 0.039 m,
    against 0.108 m for 2016 - 2018), so the variation is 2016's.
  - Only Carolina's flat tree cover shows 2018 ground sitting high after Maria (0.88 m
    above D24).
  - The policy keeps the two DEMs as separate epoch layers.
- The 2016 lidar's offsets set against how it was collected
  (`scripts/attribute_lidar_2016_offsets.py`, receipt
  `evidence/dem_sources/lidar_2016_flight_lines_2026-12-13/`).
  - Method: every tile of NOAA's COPC copy of the 2016 point cloud (Digital Coast 8630,
    4,452 tiles, 93.1 GB of octree levels 0-2) is read by byte range. Points are moved
    from GEOID18 to GEOID12B and compared with the 2018 DEM on flat open and built-up
    ground. Each point's GPS time and flight-line number give its day, lift and
    collection period. `docs/sources/dem_lidar_comparison.md` gains a section.
  - The offset follows place. Two lines over the same 100 m cells agree to 0.005-0.010 m
    (medians over 19,765 pairs), whatever separates them: line, day or period. Place
    takes 95.5% of the variance on the shared cells. The collection periods differ
    overall (+0.097 m) only because each flew different ground: on the same cells they
    differ by 0.002 m.
  - The place pattern grows smoothly with distance, from 0.027 m between neighbouring
    tiles to 0.087 m across the island. It is not a tilt, the geoid change or distance
    from the 2016 GNSS base stations. Line geometry adds about half a centimetre.
  - The point cloud holds lines flown on 2015-09-19, 09-27 and 10-04, before the
    vendor's first campaign, in both the NOAA and USGS copies (320 tiles). Both 2016
    catalog entries now start on 2015-09-19.
  - Checks:
    - The NOAA and USGS copies agree (-0.001 m).
    - The point cloud agrees with the 2016 DEM (+0.001 m).
    - The earlier per-tile medians agree on 29 of 29 tiles, within 0.03 m.
    - NOAA's file-name date is each tile's first point day.
- Whose the 2016 lidar's place pattern is
  (`scripts/trace_lidar_2016_place_pattern.py`, receipt
  `evidence/dem_sources/lidar_2016_place_pattern_2026-12-15/`).
  - Method: D24 is a third survey of the same ground. The 2018 and D24 1 m DEMs are read
    in the same windows over all 3,137 counted 2016 tiles (332 rasters, pixel for pixel,
    on flat open and built-up ground) and set against the 2016 - 2018 tile medians. GNSS
    series of 38 stations (UNR) and the 91 D24 checkpoints are added.
    `docs/sources/dem_lidar_comparison.md` gains a section.
  - Verdict under the rule fixed before the run: mixed. About three quarters of the
    tile-to-tile variance of 2016 - 2018 is 2016's. A little under a quarter is 2018's
    (0.223, 95% CI 0.197 to 0.249, three-cornered hat over 3,083 tiles). At 87
    checkpoints, 2016's own error follows the pattern (Spearman +0.61) and 2018's hardly
    does (+0.12; +0.59 and +0.13 before the `sample_raster` fix under Fixed).
  - Not ground motion: the two differences move together, not apart. At 1,039 tiles
    beside a GNSS station, 99.1% of the stations moved under 1 cm between the surveys.
  - D24 shows structure of its own. It steps 2-3 cm at the seam of its work units 4 and 6
    and reads about 0.11 m per 100 km higher to the north than both older surveys. Ground
    above 300 m reading higher is 2016's.
- What is public about the 2016 lidar's vertical control, tested
  (`scripts/check_lidar_2016_control.py`, receipt
  `evidence/dem_sources/lidar_2016_control_2026-12-15/`).
  - Method:
    - The USGS records read are the checkpoint survey report, the checkpoint, interim
      and ground-control files, and the vendor FGDC metadata.
    - Also read are NGS's CORS coordinates and NGS Data Explorer records of the 13
      monuments.
    - The 2016, 2018 and D24 DEMs are sampled at the 213 checkpoints.
    - `docs/sources/dem_lidar_comparison.md` gains a section.
  - The public data reproduce Dewberry's DEM test exactly: 126 NVA points match Table 14
    to the millimetre.
  - At 2016's own checkpoints, the 2016 - 2018 tile pattern is 2016's error: Spearman
    +0.73 [+0.61, +0.82], against -0.07 for 2018's.
  - The level differs from the pattern. 2016 reads -0.026 m against the checkpoints and
    2018 +0.046 m (medians), which closes the island-wide -0.062 m within 0.01 m.
  - Whether 2016's error comes in blocks or as a smooth field is undetermined. The
    candidate groupings and a smooth surface each take 12-20% of it. Height bands, the
    proxy for the vendor's three height areas, take under 4%.
  - The records that would show the mechanism are not public. They are Appendix B, the
    82 calibration points, the vendor's 837 GPS check points and its adjustment report.
    The open lead now names them, with revised odds.
  - The shared `sample_raster` in `scripts/check_3dep_vertical_realization.py` does not
    interpolate (rasterio's `index()` returns whole pixels). The new script does not use
    it. The bench-mark section's geoid-height comparison rested on it. The repair and
    the re-runs are under Fixed.
- DEM sources broken down by acquisition platform
  (`docs/sources/dem_sources_by_platform.md`). The catalog
  `data_sources/elevation/dem_platform_catalog.yml` holds 30 products in four
  classes (spaceborne, airborne, shipborne, compiled). All 71 elevation
  registrations in 22 files are accounted for as aliases or classified
  non-products, and six conflicts between registries are recorded.
  `source_adapters/dem_platform` adds the merge policy: sources stay in separate
  layers unless they share platform class, surface model and a declared vertical
  datum. Independence is decided on canonical acquisition roots.
- NASA SRTMGL1 v003 adapter (`source_adapters/nasa_srtmgl1`,
  `docs/source_adapters/nasa_srtmgl1.md`) for the six Puerto Rico tiles, fetched
  from LP DAAC with an Earthdata Login bearer token. Measured on 2026-11-23 from
  SRTMGL1N: 99.979% of land samples are SRTM radar measurements, with 1,668 ASTER
  fill samples and one NED fill sample. Receipt under
  `evidence/dem_sources/srtmgl1_pr_2026-11-23/`.
- OpenTopography Global DEM adapter (`source_adapters/opentopography_globaldem`,
  `docs/source_adapters/opentopography_globaldem.md`) for SRTMGL1, NASADEM, COP30
  and AW3D30. The API key is a query parameter, so it is redacted from every
  recorded URL. COP30 was fetched for Puerto Rico on 2026-11-23 (receipt under
  `evidence/dem_sources/cop30_pr_2026-11-23/`): 1 arc-second, EPSG:4326, no
  vertical CRS declared, heights up to 1,328.8 m at the Cerro de Punta summit.
  AW3D30 and NASADEM followed on 2026-11-24, and the four spaceborne DEMs were
  compared over SRTM land samples (`evidence/dem_sources/spaceborne_pr_2026-11-24/`):
  NASADEM differs from SRTMGL1 with a 1.754 m standard deviation, against
  4.854 m for COP30 and 4.602 m for AW3D30, as their shared Shuttle root predicts.
  COP30's vertical datum is now recorded as EGM2008 (ESA Copernicus DEM Product
  Handbook) and AW3D30's as EGM96 (OpenTopography distributor metadata; JAXA's
  document returned HTTP 404). Over Puerto Rico the two geoids differ by -0.95 to
  +1.09 m; receipt `evidence/dem_sources/vertical_datums_2026-11-24/`.

### Changed
- **The Spatial map covers the whole window.** The map backdrop used to start
  below the 18 px classification banner; it now fills the window and the banner
  is overlaid on it like the rest of the chrome. The measured top inset includes
  the banner, so the map's controls, camera framing, rail and inspector stay
  where they were on screen.
- `spiderweb/access_points/products.DownloadSession` takes an opt-in
  `allow_undeclared_length`. Off by default, so a response with no declared
  length is still refused. When on, the body is streamed and aborted, the
  partial file deleted, the moment it passes the remaining ceiling or the
  catalogue's stated size, and the manifest records
  `length_declared_by_server: false`.
- The DEM merge policy also keeps collection epochs apart. Products that otherwise
  merge but whose acquisition windows do not overlap become separate layers of one
  group, as products on different geoids already were. Both cases now return
  `same_group_separate_layers`, which replaces the unreleased
  `same_datum_separate_geoid_layers`, with new `separated_by` and `epochs` fields.
  A new `events` register in `data_sources/elevation/dem_platform_catalog.yml` lets
  the note name disturbances between two windows. Its first entry is Hurricane Maria
  (2017-09-20, NHC Tropical Cyclone Report AL152017, T1), which falls between the
  2016 and 2018 lidar point clouds. Two more fall between the 2018 and D24 surveys:
  the M6.4 southwestern Puerto Rico earthquake (2020-01-07, USGS ComCat
  pr2020007007, T1) and Hurricane Fiona (2022-09-18, NHC report AL072022, T1).
  `layer_groups()` keys layers by geoid and epoch,
  and `cli check` prints them as `{geoid_model, epoch, source_ids}`.
- `tools/pr_dem_one_tile_pilot.py` refuses a tile whose native pixel is coarser
  than `--target-resolution-m`, unless `--allow-coarse-source` is given; the
  manifest records `native_resolution_m` and `coarse_source_override`.
  `tools/pr_dem_batch_runner.py` forwards the flag.

### Notes
- Replication stage 2 (2026-12-28). The reading was committed before any
  download, under the unchanged stage-1 definitions.
  - Five NF2202 EM2040 files were downloaded one at a time, 963,231,174 B in
    total: 0004, 0006, 0009, 0010 and 0001. Every file matched its catalog
    size and is held outside the repository; manifests are committed.
  - After 0001 the stop rule was met, so 0002 and 0025 were not needed.
  - 4.78 m: **REPLICATED** in all six runs. 98% of the footprint is covered;
    the floor of 77.84 m equals W00247's, and the relief is 4.84 m against
    4.89 m. Confidence rises from about 70% to about 95%.
  - 6.50 m: PARTLY COVERED (11%), and out of reach of the remaining files.
    Confidence is unchanged.
  - 2.78 m: NOT DECIDED (position); its NE rim is as deep as its floor.
    Confidence is unchanged.
  - No registry record changed.
- Replication stage 1 (2026-12-21): two raw files downloaded under a reading
  committed beforehand: NF2202 0005 (86,525,737 B) and NF-14-01T 001_0657
  (69,585,066 B). Both match the catalog sizes and are held outside the
  repository; their manifests are committed.
  - 6.50 m: NOT COVERED by NF2202 0005. The NF-14-01T HSX file states no
    projection, so it is NOT DECIDED (decode).
  - 4.78 m: PARTLY COVERED in all six runs. 67% of the footprint is covered;
    the floor of 77.84 m equals W00247's; the N and SW rim sectors are empty.
    The remaining seven NF2202 files (1,267,382,675 B) are named and were not
    downloaded.
  - 2.78 m: NOT DECIDED (position). It is fully covered, but one NE rim cell
    swings the result between replicated and not.
  - Confidence is unchanged for all three, and no registry record changed.
- Replication metadata for NF2202, NF-13-02 and NF-14-01T over the three
  W00247 depressions (2026-12-21, third request). The reading and its one
  amendment were committed before the fetches they govern.
  - There were nine NCEI requests and no data file was downloaded.
  - NF-13-02 is the acquisition W00247 was built from (SAME_ACQUISITION,
    not independent), so it is removed from the replication options.
  - The smallest independent file sets are:
    - 6.50 m: one NF-14-01T SeaBat 7125 file (69.6 MB);
    - 4.78 m: eight NF2202 EM2040 files (1.35 GB);
    - 2.78 m: one NF2202 EM2040 file (86.5 MB).
  - Crossings are box-level only, and the spacing figures are nominal.
  - No registry record changed.
- The 1976 H09595 positions are fixed and the three depressions' closure is
  re-run (2026-12-21, second request). The reading was committed before
  anything was fetched.
  - The H93 header states the digital positions are already on NAD 83
    (originally "Early Puerto Rico Island Datums"), so no conversion applies.
    An unconverted file is ruled out independently: the Puerto Rico grid shift
    of +38 m east, −219 m north would raise the depth mismatch to 9.1 m.
  - The empirical −56 m shift is not a datum effect.
  - The descriptive report gives Hi-Fix range-range and Del Norte positioning,
    with no accuracy figure.
  - Robustness was tested within 32 m. The 6.50 m depression is **closed and
    robust**. The 4.78 m and 2.78 m closures change class within 32 m, so they
    are not decidable from the 1976 soundings.
  - The 69.7 m sounding in the 2.78 m basin fits a rim position a few tens of
    metres south. Without it, nothing about that basin's closure can be
    decided.
  - The catalogs already held name five multibeam cruises whose footprints
    cover the deepest points: NF2202, NF-13-02, NF-14-01T, EX1502L3 and
    RB0604. None states a resolution, and none was fetched.

  Evidence is in
  `evidence/access_points/real_survey/2026-12-21-positions-and-replication/`.
- The two items left open by the sounding-density check are closed
  (2026-12-21). The reading was committed before anything was computed or
  fetched. In H09595's 1976 soundings:
  - the 2.78 m depression is sampled (4 soundings in its box) and agrees with
    W00247 on 3 soundings;
  - the 6.50 m depression is **closed**: all eight sectors of its rim are
    2.9 m or more shallower than its floor;
  - the 4.78 m depression's closure depends on H09595's position within the
    registration error, so it is not decidable;
  - the 2.78 m depression's closure cannot be decided at 126 m spacing.

  The USGS source layer (`ofr2013-1125_PRBathSource.zip`, from the
  `downloads/` listing) has no source polygon at any of the three points. The
  nearest is RB0604's interpolated 150 m surface, 294 to 1,561 m away. No
  registry record changed. Evidence is in
  `evidence/access_points/real_survey/2026-12-21-closure-and-source/`.
- The 2026-12-09 GMRT result is now withdrawn as evidence against all three
  W00247 depressions (2026-12-20). The only earlier NOS survey under them,
  H09595 (1976, 1:100,000), has 70 and 64 soundings, about 126 m apart, in the
  6.50 m and 4.78 m basins' boxes. Its depths there match W00247 to a median of
  −0.01 and −0.15 m. GMRT credits no swath cruise anywhere in either box, so
  its miss comes from gridding or mixing sources, not from missing soundings.
  H3 (different survey or epoch) is not supported for those two basins.
  H09595's stated datum is Puerto Rico Datum and no transformation was
  applied. Registering it against W00247 places it within about 100 m, and
  the result is the same at zero shift and at the best fit. The USGS
  source-polygon zip was not fetched: its landing page does not name it. The
  reading was committed before the fetches. No registry record changed.
  Evidence is in
  `evidence/access_points/real_survey/2026-12-20-sounding-density/`.
- H1 of the GMRT-offset check is settled as SUPPORTED under its rule
  (2026-12-16). The 2026-12-09 GMRT result is withdrawn as evidence against
  the 2.78 m depression and stays suspended for the 6.50 m and 4.78 m ones,
  which a 122 to 150 m grid could resolve (corrected after review). Per-point grid attribution shows GMRT's values at the 6.50 m
  point come only from NOAA Coastal Relief (122.30 m), and at the other two
  from that grid and the USGS Puerto Rico grid, which USGS OFR 2013-1125
  describes as multibeam published at 150 m. Every source at the points is
  122 m or coarser; that explains the 2.78 m basin, but not by itself the
  two larger ones, whose floors stay 3.5 m deeper even when W00247 is
  averaged to 256 m. How the answers would be read was committed before the
  fetches; the rule's thresholds did not change. GMRT uses no EX1502L3 data
  in the 2.78 m basin or the centres of the other two; their outer parts are
  not checked. Evidence is in
  `evidence/access_points/real_survey/2026-12-16-h1-provenance/`.
- GMRT's 5 m shallower reading at the W00247 depression floors is probably a
  coarse source, not yet proven, and the 2026-12-09 GMRT result is suspended
  provisionally as evidence against the depressions. GMRT credits no cruise
  around the three deepest points; for the wider box it credits two
  contributed grids (NOAA Coastal Relief at up to 122 m, and a USGS Puerto
  Rico grid with no stated resolution). Which grid applies at each point is
  not known, so resolution and source is UNDECIDED under the rule (first
  written up as SUPPORTED; corrected after review). There is no shelf-wide offset
  (median −0.96 m), and the difference sits inside the basins (1.8–3.3 m
  against −0.8 to +1.1 m around them). The rule was committed before
  computing, and the grid re-fetch matched the earlier file byte for byte.
  Replication stays BLOCKED: the independent cruises are held only as raw
  pings. Evidence is in
  `evidence/access_points/real_survey/2026-12-15-gmrt-offset/`.
- The W00247 flat-floor check (2026-12-15), run on the committed 8 m subsets
  with its rule declared first, finds no sign of a gridding artefact. At 8 m
  the floors are not flat, there is no spike or connected plane at the shared
  depth, and the floors are sounded as densely as their surroundings. The
  declared verdict is UNDECIDED (one clause of one test fired), so the reading
  of 2026-12-09 that the identical floors fit an artefact is withdrawn. The
  conflict with GMRT stays unexplained. Evidence is in
  `evidence/access_points/real_survey/2026-12-15-flat-floor-check/`.
- The W00247 seabed depressions are not replicated by an independent source.
  GMRT 4.5.1 credits two processed cruises over them (RB0604, 2006; EX1502L3,
  2015). Its grid, fetched under the owner's grant of 2026-12-09 (66,174 bytes),
  shows none of the three within 64 m. Its seabed at their deepest points is
  about 5 m shallower than W00247's floors, while the rims roughly agree. The
  NCCOS inquiry was sent from the owner's mailbox the same day. Evidence is in
  `evidence/access_points/real_survey/2026-12-09-gmrt/`; no registry record
  changed.
- Open leads for an independent second survey of the W00247 depressions,
  2026-12-06:
  - the NCCOS inquiry now sits unsent in the owner's mailbox;
  - bathymetric LiDAR is ruled out by depth (floors at 72 to 101 m);
  - GMRT is a new open lead. Two metadata requests to www.gmrt.org were made;
    one response was kept (61.15 m per node, no contributing cruises named), so
    no grid was downloaded.

  Recorded in `docs/ACCESS_POINT_REGISTRIES.md`. No code or registry record
  changed.
- The NCCOS lead is closed. On 2026-11-23, under a grant of four metadata
  requests, NCEI's geoportal service returned the ISO records for accessions
  0131855 and 0128255; the landing-page route still returned HTTP 503. Neither
  stated bounding box contains the W00247 depressions or the 15 m object, so
  no grid was downloaded. 0131855's abstract names W00247, but its box lies
  north-east of Puerto Rico: a contradiction in the record, noted in
  `docs/ACCESS_POINT_REGISTRIES.md`. The two records are frozen under
  `evidence/access_points/real_survey/2026-11-23-nccos-metadata/`. No code or
  registry record changed.
- The NCCOS lead (NCEI accessions 0131855 and 0128255) was retried on
  2026-11-22 under a new grant of two metadata requests. Both failed with HTTP
  503, making seven failed requests in all. Nothing was frozen; the lead stays
  paused (`docs/ACCESS_POINT_REGISTRIES.md`). No code or data changed.
- The search for an independent second seabed survey has one lead left: NCCOS
  processed grids at NCEI (accessions 0131855 and 0128255). Five metadata
  requests on 2026-11-20 all failed (HTTP 503, 502, timeout), so nothing was
  learned or frozen; the lead is paused and recorded in
  `docs/ACCESS_POINT_REGISTRIES.md`. No code or data changed.

### Fixed
- The DEM vs 3DEP lidar comparison moved the 2018 lidar off PRVD02 with GEOID18
  (EPSG:9230), the geoid the D24 survey used, instead of the survey's own GEOID12B
  (EPSG:7646, which pyproj leaves out as superseded). It now picks each survey's
  operation from `stated_geoid`, and the comparison was re-run; the 2018 offsets
  changed by GEOID12B - GEOID18 (-0.08 to +0.13 m at the D24 checkpoints).
- Rerunning the SRTMGL1 or OpenTopography `fetch` no longer drops earlier records
  from the cache's `provenance.json`: cache hits keep their download time and host
  while the sha256 is unchanged, and records outside a narrower selection are kept
  (`source_adapters/cache_provenance.py`).
- **The hub's federation ingest could not run this repository's export.** Since
  the access-point lane was added to `export_canonical`, every thehub-pr ingest
  failed at "Fetch producers and run their exports" with `No module named
  'numpy'`. The hub runs the export with only its own packages, and the lane
  reached numpy and scipy through `gebco/__init__.py` and shapely through
  `spiderweb/subsurface/__init__.py`. Both packages now load those modules on
  first use, and `spiderweb/subsurface/evidence.py` imports shapely only for type
  checking. The exported records are unchanged. `tests/test_federation_export_hub_env.py`
  runs the `export_canonical` command with every base dependency the hub does not
  install blocked.
- The elevation-inventory adapter stored the inventory's HTML "link" fragments
  and prose as if they were addresses. It now cites only a real address and
  keeps the published field verbatim (`spiderweb/access_points/acquisition.py`).

### Changed
- **Nested basins are now the access-point detectors' default**, by the
  repository owner's decision after the comparison with the USGS karst map.
  The low-level delineation still nests only when asked; a declared survey run
  must now state `parameters.nested`; the run of 2026-11-17 is pinned to outer
  basins only and still reproduces. Nested basins now use the same depth floor
  as outer ones, so numerical residue on a rim is not counted as water.

### Added
- **Geospatial Visualization Engine (`viz_engine/`, fixture-only).** Renders a top-down
  map, a vertical cross-section and a bounded glTF 3D scene from frozen, sha256-pinned
  snapshots, with a machine-readable receipt per artifact and byte-reproducible
  output. Connections are drawn only according to their evidence class; validation
  gates (CRS/datum/unit mismatch, reversed flow, disconnected segments, missing raster
  coverage, unsupported connections, duplicate or merged IDs) mark a run `FAIL` and
  block publication export. Certified against a synthetic snapshot only; no real-data
  adapter and no production wiring. See `docs/GEOSPATIAL_VISUALIZATION_ENGINE.md`.
- **Access-point records exported to the federation hub**, by the repository
  owner's decision of 2026-11-20. `scripts/federation_export.py` gains an opt-in
  `--access-point-registries` lane (`spiderweb/access_points/hub_export.py`), and
  the `export_canonical` command in `federation.json` passes it. Records that are
  candidates or better (today 4 inland, 1 off-shore) become entities with a
  CANDIDATE, producer-local identity, an INTERPRETIVE class and, where their own
  observation states one, a representative point marked as having an assumed
  coordinate system; provisional seeds, detections and relationships are not
  exported. The producer entity schema gains three entity types and an optional
  `attributes` object. The hub's `validate-package` returns VALID for the
  production package; nothing reaches the hub until this is merged.
- **A search for an independent second seabed survey**
  (`spiderweb/access_points/replication.py`,
  `scripts/search_access_point_replication.py`). Two metadata requests and one
  37.8 MB download under the owner's grant. The one gridded survey whose
  catalogue box overlapped the depressions (NOS H12935, 2016) has no soundings
  within 11 km of them; the independent cruises whose footprints cross them hold
  raw pings only; the one processed grid nearby reaches nothing shallower than
  448 m. Outcome BLOCKED, recorded in a sealed report. A horizontal coordinate
  system with no EPSG code is now matched by its parameters, and the basis is
  recorded.
- **A seam test for depressions read from finer grids** (`survey.seam_test`),
  written before it was applied: narrow and grid-aligned, a level step across
  the axis along most of the length, and the step continuing past both ends.
  It finds a planted seam. Applied to both 8 m runs, it calls every outer
  depression NOT_SEAM_LIKE, including the 15 m object, whose earlier reading as
  a seam (from one profile) is withdrawn. Informational; no tier changes.
- **The seabed survey file read again from its finer grids.** A run may now
  state `resolution_m`; a variable-resolution survey file is then read from its
  finer grids resampled to that cell size (mean elevation and largest
  uncertainty of the nodes in each cell; empty where none; nothing
  interpolated). Every cell is recomputed from the nodes at extract time, and
  extract stops on any disagreement. Two runs at 8 m read the file already held
  (no download): all three base-grid depressions persist by a rule fixed in
  advance; 8 and 10 depressions are reported at the two declared area floors;
  one small steep object is flagged as a possible artefact. Runs can reuse another run's
  evidence and subset, and are compared with an earlier run; only
  `--set-current` moves the seabed pointer. No registry change.
- **First seabed survey through the access-point pipeline.** One gridded
  multibeam survey file (NOS W00247, file 3 of 4; 6.9 MB, fetched under an
  explicit grant of one file and held outside the repository) is read, bound to
  the tidal datum it states and searched for closed depressions
  (`spiderweb/access_points/bathymetry_run.py`,
  `scripts/process_access_point_seabed.py`, `seabed_runs` in
  `configs/access_point_survey_runs.yaml`). Its hash and statistics equal the
  August 2026 receipt for the same file. The run names no target record and
  states no position. It uses the product's own uncertainty for every cell and
  reports what that hides: over 56% of the covered cells a 2 m depression could
  not be reported. Three shallow, flat-floored depressions (2.8 to 6.5 m) were
  found in the 64 m base grid; they are shapes, classed EXPLORATORY, and none
  is attached to a record. Only the base grid is read; the file's finer grids
  are not. The file is registered in the Off-Shore registry as a held, hashed
  grid. No feature, observation or status changed and no seed gained a
  coordinate.
- **A second, optional rule for a single pit under a broad bowl**
  (`pit_area_jump`). It was measured on the same tile against the nested
  detector and did not help: 80 more objects, none of the three remaining
  mapped sinkholes recovered. It is off by default.
- **Nested basins in the access-point detector (opt-in).** A compound
  depression — several hollows sharing one rim — was reported as one basin. With
  `nested=True` the shared delineation (`spiderweb/access_points/raster.py`) also
  reports the basins inside it, each with its level, its parent and a depth that
  is a lower bound good to one step. Off by default: outer basins, identifiers
  and every committed report are unchanged. Compared against the USGS karst map
  on the same tile, with the reading rule fixed in advance, the share of mapped
  sinkholes reported as objects at 30 m rises from 32% to 61% while the
  displaced control rises from 16% to 28%; 70 of the 73 sinkholes that lay
  inside a larger basin are now reported. The object count triples. See
  sections 3 and 6 of `docs/ACCESS_POINT_SCIENTIFIC_METHOD.md`.
- **Comparison of the access-point detector with a published sinkhole map.**
  Reference maps are now held by the hash of their exact bytes and read only
  with a coordinate reference system bound to them
  (`spiderweb/access_points/reference.py`,
  `configs/access_point_reference_sets.yaml`); three were supplied by the
  repository owner and are committed. `validation.py` and
  `scripts/validate_access_point_detector.py` compare the closed-basin detector
  with 139 sinkholes the USGS Karst Map of Puerto Rico places inside the held
  elevation tile, at several depths and against a displaced control. The result
  is labelled REFERENCE_COMPARED, a new evaluation state that is never field
  accuracy: within the map's stated 100 m tolerance, 88% of mapped sinkholes
  are closed depressions at least 30 m deep (51% by chance), and the detector
  reports 32% of them as separate objects because it does not resolve basins
  nested inside a larger one. No threshold and no registry record changed. See
  section 6 of `docs/ACCESS_POINT_SCIENTIFIC_METHOD.md`.
- **Real-survey processing for the access-point registries.** A named survey
  product can now be fetched under its own grant that bounds files and bytes
  (`spiderweb/access_points/products.py`), read, bound to the vertical datum it
  states, and searched for closed basins (`survey.py`, `survey_run.py`,
  `scripts/process_access_point_survey.py`). One run is committed: two
  independent 1 m LiDAR elevation tiles over the registered point of
  `INAP-PR-000003`, fetched under an explicit owner grant (716 MB of an 800 MB
  ceiling; the tiles stay outside the repository, their hashes and a 1 km window
  are committed). 13 of 17 closed basins are seen by both surveys. A stated
  vertical datum is now checked for regional plausibility: both tiles say
  NAVD88, which is not realised in Puerto Rico. No registry record changed. See
  "Real-survey processing" in `docs/ACCESS_POINT_REGISTRIES.md`.
- **Planned source-discovery runs for the access-point registries.**
  `scripts/discover_access_point_sources.py` plans (offline), runs (only under
  an explicit grant) and re-checks (offline) a metadata-only query of the public
  survey catalogues over declared search boxes. Search boxes for the five
  off-shore seeds live in `configs/access_point_discovery_corridors.yaml`; a box
  says where to look and can never give a seed a position. A run keeps the exact
  response bytes and writes a sealed source catalogue, which
  `scripts/build_access_point_registries.py` now reads to register the listed
  surveys as references. One run was executed on 2026-11-16 under an explicit
  owner grant (48 requests, 180 surveys listed, exact responses kept); the
  registries now hold those surveys as citations. No survey product was
  downloaded and no feature, status or coordinate changed. See "Source
  discovery runs" in `docs/ACCESS_POINT_REGISTRIES.md`.
- **Inland and Off-Shore Access Point registries.** A new package,
  `spiderweb/access_points/`, holds two independent registries of candidate
  geographic features on one shared evidence foundation. Each record states,
  separately for existence, morphology, origin, physical opening,
  accessibility, function, connectivity and temporal validity, how well the
  claim is supported; the code keeps "anomaly", "feature", "opening", "passage"
  and "connection" apart and has no automatic promotion. Includes a
  vertical-datum contract, shared terrain and bathymetry processing with
  closed-basin delineation, typed relationships with path verification,
  cross-coastal transects, default-deny metadata discovery, and a read-only
  reader for other producers' exported packages. Read-only API under
  `GET /v1/access-points/*` (`server/backend/access_points_api.py`) and an
  Access points group on the Spatial map. The registries hold 5 candidate
  records crosswalked from the legacy node registry and 5 provisional
  off-shore records that carry no coordinates. Nothing is exported to the hub.
  The acronyms ILAP and OSAP already mean other things here and are not used
  as identifiers; see `docs/ACCESS_POINT_TERMINOLOGY_DECISION.md`. Start at
  `docs/ACCESS_POINT_REGISTRIES.md`.
- **Federation `source_monitors` stream (thehub-pr ADR 0013).**
  `scripts/federation_export.py` now writes `source_monitors.jsonl`. It has one row per
  source in `manifests/pr_hydrography/source_registry.csv` and
  `configs/missing_persons_sources.yaml`, and never one marked
  `federation_eligible: false`. Each row carries the declared status and cadence the Hub
  already showed, plus when the source last succeeded. That time is read only from run
  receipts in `data/source_run_state.json`. None exist yet, so every source is
  `NOT_RECORDED`. `prii-export-utils` is pinned to thehub-pr `0f62e4b` (0.2.0).
- **NOAA aerial imagery on the Spatial map.** The backend renders map tiles and
  image footprints from NOAA's public Emergency Response Imagery bucket
  (`noaa-eri-pds`) for 15 Puerto Rico / USVI flights — 2022 and 2024 pre-event
  baselines, Hurricane Maria and Hurricane Irma 2017 — registered in
  `configs/eri_imagery_sources.yaml` (`GET /imagery/eri/*`,
  `server/backend/eri_imagery.py`). The map gains a flight picker, opacity,
  image footprints with click-to-identify, swipe comparison between two flights,
  a base-map toggle, a scale bar, a cursor coordinate readout, and a URL
  fragment that restores the view. `VITE_TILE_URL`, previously defined but
  unused, now sets the base-map tiles. The `server` extra gains `rasterio` and
  `PyYAML`.
- **Road gazetteer: Puerto Rico route-numbering logic.** Canonical road rows now
  carry `route_number_band` (1–99 / 100–299 / 300–9999), `route_suffix` and
  `is_ramal`. Ramal aliases are generated, and DTOP rows whose declared network
  differs from the number band are flagged as LOW-severity
  `ROUTE_BAND_CLASS_DIVERGENCE` conflicts. New helpers `parse_route_ref` and
  `km_marker_from_text` are available to federation consumers. See
  `spiderweb_pr_road_name_gazetteer_ingest/docs/ROAD_NUMBERING_LOGIC.md`.
- **Cross-source missing-persons linkage (annotate-only):**
  `consolidate_missing_persons.py` now flags likely cross-source duplicates —
  rows sharing a deterministic blocking key (`sex|age_band|last_seen_municipio|
  last_seen_date`) across ≥2 sources get a stable `linkage_group_id` plus
  `linkage_keys_json` and a haversine `coord_disagreement_km`. Annotates rather
  than collapses (no fuzzy name matching; names are dropped at harvest), so the
  municipio aggregate's counts are unchanged and a distinct-people count can be
  layered on later. `linkage_group_id` is a consolidation-only output column
  (`CONSOLIDATED_COLUMNS`); the per-source harvester `CANONICAL_COLUMNS` contract
  is untouched.

### Fixed
- **Vertical-datum and evidence gates no longer accept placeholders.** In
  `gebco/marine_evidence.py`, a datum field holding "Not Provided", "User
  Specified" or similar no longer counts as a stated vertical reference, so
  two surveys that share only such a label can no longer be compared as if on
  one datum; and a direct observation with no acquisition root no longer ranks
  above one whose root is known. In
  `source_adapters/ncei_coastal_dem/datum_policy.py`, a selection whose datum
  is `source_dependent` now requires review instead of passing as "same datum".

### Changed
- **NWI wetlands layer made servable:** `ingest_reference_geo.py` now, by default,
  drops the huge offshore *Estuarine and Marine Deepwater* polygons and
  topologically simplifies (`shapely`, ~0.0001°) each kept NWI polygon — ~89% size
  reduction on coastal samples, bringing `wetlands_nwi_prvi` well under ~20 MB.
  New `--nwi-include-deepwater` / `--nwi-simplify-tol` flags; the manifest records
  `dropped_deepwater` / `simplify_tol` / `include_deepwater`.

### Added
- **Missing-persons layers wired + multi-source consolidation:** promoted
  `missing_persons_cases` + `missing_persons_by_municipio` to `WIRED` (the
  NamUs producer/emitter and its 15-test contract already existed), and added
  `scripts/consolidate_missing_persons.py` to merge the landed per-source
  redacted canonicals (NamUs + PRPB Amber/Rosa/Silver/Ashanti + Desaparecidos —
  all sharing `_harvest_base.CANONICAL_COLUMNS`) into a combined
  `data/sources/_consolidated/<date>/missing_persons_pr_canonical.csv`.
  `populate_dataset_layers.main()` now prefers the consolidated canonical over
  NamUs-only. Concat + within-source dedup by `case_id_hash`; cross-source
  identity linkage left for a later pass; raw PII stays git-ignored and only the
  municipio aggregate is federation-safe (`docs/DATA_POLICY.md`).
- **Reproducible live-source adapters for reference geographies:** added
  `server/ingestion/ingest_reference_geo.py`, fetching `nid_dams` (USACE National
  Inventory of Dams API), `gazetteer_pr_domestic_names` (USGS GNIS Domestic Names
  on the National Map S3 bucket), and `wetlands_nwi_prvi` (USFWS NWI ArcGIS
  service, tiled + paginated) directly from authoritative federal endpoints into
  servable `data/<layer>.geojson` + provenance manifests. Replaces reliance on
  undated operator-local GPKG snapshots and makes `wetlands_nwi_prvi` an
  actually-served layer (previously `reference_only`); registered in the `/geo`
  allowlist with `pipeline_wired: true`.
- **NOAA/NCEI coastal-DEM gaps closed:** resolved all six pending Puerto Rico
  1/3 arc-second MHW DEMs (Arecibo/Fajardo/Guayama/Mayagüez 2006+2007/Ponce) to
  live NGDC THREDDS OPeNDAP endpoints in `data_sources/noaa/ncei_coastal_dems.yml`
  (with `grid_shape` + `elevation_var`), generalized
  `scripts/acquire/noaa_ncei_opendap.py` to handle the `Band1`-vs-`z` elevation
  variable, and validated San Juan 2015 via a live raster sample (min -903.33 /
  max 120.99) — closing GAP_002 and GAP_003 and advancing San Juan to
  `source_raster_validated`. GAP_001 (PR-wide 2017 DEM) confirmed still
  unpublished in the live catalog.
- **Admin geographies promoted to WIRED:** the five TIGER/Line administrative
  layers (`municipios`, `tracts`, `places`, `barrios`, `puma`) now carry
  `pipeline_wired: true` in `configs/layer_catalog.yaml` and are flagged `WIRED`
  in the pin registry + taxonomy (they have a real producer, `ingest_tiger_pr.py`),
  moving the registry to WIRED 55 / GHOST 24 / PLANNED 2.
- **Census geo sources wired into the vector pipeline:** implemented the
  contract-tested TIGER/Line ingestor `server/ingestion/ingest_tiger_pr.py`,
  producing PR administrative-geography GeoJSON (`municipios` 78, `tracts`,
  `places`, `barrios`, and a new `puma` layer) from the
  `www2.census.gov/geo/tiger/TIGER2025/` directory, with a dual-provenance
  `data/tiger/2025/manifest.json` and a site→municipio/tract GEOID join. Added a
  `geo` install extra (geopandas/pyogrio/requests), registered `puma` in the
  layer catalog and `/geo/{layer}.geojson` allowlist, and bumped the Census
  Partnership shapefile adapter default to the `partnership25v2` vintage.
- **Post-V2 sweep (civic-data & hardening):** dataset layers / POI groups / ILAP
  types (#120); missing-persons + geodata source ingestion — harvesters, PR
  geocoder, layers (#123); FR24 ground-truth track harvest removed (migrated to
  skywatcher-pr) (#124); Head Start civic-layer schema contract (#125); batched
  flight track-point inserts + watchlist-scan index (#127); canonical-export
  contract golden test (#128); parallel unlabeled-RLSM runner + `run_all
  --rlsm-status` (#129); `federation/namespace.py` added to the lint/type
  allowlist (#130). Roadmap, ledger, and changelog reconciled against `main`
  (Theme 12 #100).
- **Theme 12 — Docs & structure:** subsystem-grouped `docs/README.md` index
  (#93); ARCHITECTURE status refresh for federation + RLSM-canonical (#94);
  per-subsystem `gebco`/`earthgpt`/`llm` READMEs (#96); monorepo-split decision
  doc (#97); consolidated `docs/FR24_GUIDE.md` TOC (#98); `docs/API_REFERENCE.md`
  (pdoc) (#99); roadmap Themes 2–12 migrated into `ROI_TASK_LEDGER.md` with the
  roadmap/ledger/changelog linked from the README (#100).
- **Theme 11 — Security & data policy:** advisory `pip-audit` CI job (#87);
  `.env.example` + a committed-secrets scan test (#88); `pipeline/path_safety.py`
  (`safe_join`/`is_within` path-traversal guards) (#90); an SQL-parameterization
  audit test asserting no `%`/`.format()`-built SQL (#91). (#92 license selection
  deferred — an owner decision; #89 data-policy lint deferred.)
- **Theme 10 — Observability & robustness:** central structured logging
  (`pipeline/logging_config.py`, JSON formatter) wired into `run_all.py` with
  `--verbose`/`--quiet`/`--log-json` (`pipeline/verbosity.py`) (#80, #82);
  schema-light central YAML config loader (`pipeline/config_loader.py`) (#85);
  deterministic global seeding (`pipeline/seeding.py`) + autouse test seed
  fixture (#86); `/health` endpoint now runs a SQLite integrity check and
  reports table count (#83). New modules added to the CI lint/type allowlist.
- **Theme 9 — Federation hardening:** committed golden envelope fixture
  (`tests/fixtures/envelope_v1_0.golden.json`) + a contract-version pin test
  (#74); `federation/readiness.py` encoding the live-execution gate criteria
  with tests (#75); cross-producer external-id (UEI) correlation fixtures and
  tests exercising `correlate_by_external_id` (#78); `--dry-run` and
  `--diff-from` modes for `scripts/federation_export.py` (#79).
- **Theme 8 — RLSM pipeline upgrades:** `ocr_failures.jsonl` operator export
  (flat JSONL of every `ocr_status='failed'` screenshot); per-zone and
  per-engine OCR coverage/drift sections in `rlsm_coverage_report.md`.
  (#66 recover-tails `processing_runs` emission and #67 `ix_air_dedup`
  unique index were already in place — verified, no change.)
- **Theme 7 — GIS / export upgrades:** per-feature `_meta` block on every ILAP
  GeoJSON feature; explicit `epsg: 4326` on FeatureCollections and CRS/EPSG
  stamps on the AASB manifest; operator-facing `corridor_label` on corridors;
  operator-supplied centroid CSV hook (`SPIDERWEB_CENTROID_CSV` +
  `set_municipal_centroids`); dependency-free native KML export (`.kml` sibling
  per GeoJSON, replacing the ogr2ogr workaround); QGIS `.qml` style pack under
  `styles/`.
- **Theme 6 — CI/CD & developer experience:** `lint` CI job (ruff + black + mypy)
  on a curated, gradually-growing allowlist; `concurrency` cancellation and
  docs-only `paths-ignore` on CI; Dependabot (pip + github-actions); tag-driven
  release workflow + this changelog; README status badges; pre-commit
  file-hygiene hooks; `make bootstrap`/`format`/`mypy`/`check`/`help` targets.
- **Theme 5 — Testing & coverage:** `pytest-cov` coverage ratchet
  (`--cov-fail-under=55`) on the core packages; two-fresh-export reproducibility
  tests for the ILAP/AASB exporters; populated-DB coverage of the release gate.
- **Theme 4 — Performance & scale:** `pipeline/db_utils.configure_connection()`
  (WAL + tuned PRAGMAs); covering indexes on the flight DB; `executemany`
  batch inserts in the RLSM extractors; `lru_cache` on `mbil_class()`;
  per-stage `elapsed_sec` in `release_report.json`; parallel-workers default
  for `rlsm_unlabeled`.
- **Theme 3 — Spiderweb language:** shared `integration/mbil.py`; `mbil_class`
  on POI/corridor candidates; `aasb_mbil_corridor_flag` edge column; terrain
  hook (`pipeline/terrain_hook.py`).
- **Theme 2 — Schema & validation contracts:** `federation_manifest` JSON
  Schema; `CONTRACT_VERSION` constant; example-artifact schema CI gate.

### Changed
- Coverage ratchet floor raised **55 → 64** (`--cov-fail-under` in CI); the core
  suite measures 66.13% TOTAL, leaving ~2pp headroom.
- **`poi` → `pin` migration (stage 3b):** the spiderweb candidate export artifacts
  were renamed `airspace_poi_candidates.geojson` → `airspace_pin_candidates.geojson`
  (+ its `.kml` sibling and `styles/*.qml`) and `poi_candidates.geojson` →
  `pin_candidates.geojson`, across producers, consumers, `schemas/schema_index.json`,
  and the export-contract docs. Feature properties (`poi_a`/`poi_b`,
  `candidate_type: "poi"`) and the deferred RLSM `*_pois` schema family are
  unchanged.
- **`poi` → `pin` migration (stage 2 — RLSM schema family):** `labeled_pois` →
  `labeled_pins`, `unlabeled_poi_candidates` → `unlabeled_pin_candidates` (schema
  `$id`, filename, `schema_name` in `schema_index.json`, artifact paths); column names
  `poi_id` → `pin_id`, `poi_type_guess` → `pin_type_guess` across `labeled_pins`,
  `unlabeled_pin_candidates`, and `ocr_normalized_labels` schemas;
  `labeled_poi_low_conf` → `labeled_pin_low_conf` in `manual_review.schema.json`
  enum. skywatcher-pr updated in parallel to emit the renamed output files and columns
  (internal skywatcher SQL table/column names are a separate deferred migration).

[Unreleased]: https://github.com/jotaele44/spiderweb-pr/commits/main
