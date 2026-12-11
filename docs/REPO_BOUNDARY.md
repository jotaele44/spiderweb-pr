# Repo Boundary — spiderweb-pr

spiderweb-pr is the **spatial / operational PRODUCER** node of the PRII federation. This
document fixes what the repo owns and what it deliberately does not, so the boundary
doesn't drift back into split authority with the hub.

## This repo owns
- The spatial/operational **analysis pipeline** (`pipeline/`), GIS correlation,
  mission inference, anomaly detection, and the integration/export surfaces
  (`integration/`, `schemas/`). This includes spiderweb's **own** ILAP/AASB airspace
  bridges (`integration/{ilap,aasb}_airspace_bridge.py`), which are the producer flavor
  driving phase-2 / `release_check` export. They are a per-repo adaptation that shares an
  ancestor with — but is **not** interchangeable with — skywatcher-pr's airspace copies;
  the ownership split is recorded in `docs/DUPLICATION_REGISTER.md`.
- The **federation producer**: `federation/export_writer.py` + `federation/envelope.py`
  emit a validated evidence envelope; `scripts/federation_export.py` projects it to the
  Hub's canonical `{entities, sources, relationships}` (geometry carried on entities).
  Validated by `scripts/validate_export.py`; declared in `federation.json`. The same
  package carries `source_monitors` (thehub-pr ADR 0013): one row per source in
  `manifests/pr_hydrography/source_registry.csv` and
  `configs/missing_persons_sources.yaml`, never one marked `federation_eligible: false`.
  With `--access-point-registries registry/access_points` (passed by the
  `export_canonical` command in `federation.json`) it also carries the inland and
  off-shore access-point records that are candidates or better, each with a
  candidate, producer-local identity (`spiderweb/access_points/hub_export.py`;
  `docs/ACCESS_POINT_REGISTRIES.md`, "Export to the federation hub").
- **Site imagery observations** (implemented offline; live pixel acquisition is a
  fail-closed stub): provisional dated-scene timelines for sites that another producer
  registers, built by `spiderweb/site_timeline/` and exported as hub `observations` rows
  only when `scripts/federation_export.py --site-imagery-timeline` is given. Tests and the
  `scripts/build_site_imagery_timeline.py` command run on synthetic fixtures; live
  Sentinel-2 acquisition needs credentials supplied through environment variables and is
  not wired. A separate, metadata-only scene inventory
  (`scripts/build_scene_inventory.py`, `spiderweb/site_timeline/catalog_stac.py`) can list
  the dated scenes the Planetary Computer STAC catalog holds for a site, anonymously and
  only when `--live` is named; it fetches no pixel, signs no asset, exports no hub row and
  is not evidence of what a site was used for. Contract:
  `docs/contracts/SITE_IMAGERY_TIMELINE.md`. This is an interim path: hub ADR 0006 (Accepted, 2026-07-29) moves satellite-provider acquisition,
  credentials and caching into `thehub-pr`, and it names `thehub-pr` and `skywatcher-pr`,
  not this repo. `spiderweb/site_timeline/adapters.py` is the single seam to replace
  when the hub acquisition runtime ships, and `catalog_stac.py` is the reader to move or
  retire with it.
- **NOAA aerial imagery display** (diagnostic app only): `server/backend/eri_imagery.py`
  renders map tiles and image footprints from the public, credential-free NOAA
  Emergency Response Imagery bucket for the flights registered in
  `configs/eri_imagery_sources.yaml`, and the Spatial map shows them. It is a viewing
  aid: nothing is acquired into the repository, cached beyond a key listing, or exported
  to the hub. It sits in the same tension as the item above — ADR 0001 makes this app
  diagnostic and hub ADR 0006 places imagery-provider access in `thehub-pr` — and is the
  second seam to move if the hub's viewer takes over imagery display.

## Retired airspace surface (2026-07-29)
The FR24/RLSM **ingestion** subsystem migrated to skywatcher-pr in 2026-06, but
remnants stayed behind and kept this repo looking like an airspace product. They
are now retired to `docs/legacy/`:

| Retired | Was |
|---|---|
| `server_ingestion/{registration_alerts,reconcile_registrations}.py` | aircraft registration watchlist + FR24 CSV reconcile |
| `scripts/parse_adsb_archive.py` | ADS-B archive → `events` + `track_points` |
| `ingest_data.ingest_fr24_csv` / `ingest_track_points` | read `outputs/fr24_selected_export.csv`, a file **no code here produced** |
| `migrations.ensure_{events_aircraft_columns,alerts_registration_column,track_points_table}` | aircraft-detail columns, ADS-B track table |
| `GET /events/{flight_id}/track` + `/events` aircraft columns | per-point flight track playback |
| `pipeline/rlsm_ontology_gate.py`, `scripts/rlsm_unlabeled.py`, `configs/rlsm_operational_ontology.yaml`, `schemas/rlsm_*.json` | RLSM route-line-segment mining (skywatcher owns RLSM) |
| `dashboard/` (whole viewer) + `scripts/{export_static_dashboard,gen_snapshot}.py` | Aircraft Catalog / Flight Log / **FR24 Review Queue** tabs |
| `pipeline/{flight_analyzer,hardened_pipeline}.py`, `scripts/ocr_{checkpoint,full,parallel}.py` | Residual executable screenshot OCR and database builders missed by the first migration audit |
| `run_all.py` phases 0-1, screenshot/home-base/RLSM flags, legacy dashboard JSON export | CLI entry points into removed or already-absent modules |

`/events` survives as a **generic** spatial/operational event stream (contract,
imagery, report, outage, permit, field, filing, sighting, other). It no longer
carries aircraft fields or a `flight` event kind.

**The old FR24 handoff was broken on both ends** and is not being rebuilt here:
skywatcher's documented adapter (`fr24/spiderweb_adapter.py` →
`fr24_spiderweb_intake_candidates.jsonl`) had no consumer in this repo, while the
live path read a CSV nothing here produced — a bespoke connector of exactly the
kind `docs/ADR_SKYWATCHER_SPIDERWEB_INTEGRATION.md` rejects. Any future intake
must follow that ADR's canonical-package route, after its four preconditions.

`maintenance/adapters/local.py::check_migration_remnants` now covers the
dashboard, `server/ingestion/`, `scripts/*adsb*` and the RLSM schemas/configs, so
this drift fails a maintenance audit instead of accumulating silently.

## This repo does NOT own
- **Federation orchestration** (producer discovery, conformance validation, cross-domain
  aggregation) — that is the parent hub, [`thehub-pr`](https://github.com/jotaele44/thehub-pr).
- **Cross-producer correlation** — owned by `thehub-pr` (aggregate graph) and the
  downstream **PRIIS** consumer (lead scoring). spiderweb emits its package and stops there.
- **A solid-waste (vertedero/landfill) site registry** — proposed for `aguayluz-pr`
  (its ADR-0004, status Proposed). The landfill-named pins in `configs/pin_registry.yaml`
  are discovery seeds only, at 2-3 decimal coordinates; they are not a registry and are
  never treated as identity.

Any future federation/consumer code added here must be a thin client of the canonical
control plane, not a second copy of it.

As of 2026-08-26, the direct consumer remains blocked. Skywatcher has not yet
emitted a live non-synthetic canonical package for TheHub to validate and
aggregate. Its producer-specific `bridge_records.jsonl` package is not an
admitted Hub stream and cannot be used as a substitute.

## Retired in-repo query-hub (2026-06-10)
spiderweb previously ran a local query-hub that ingested other producers' packages and
correlated them itself — a duplication of `thehub-pr` + PRIIS. It is **retired to
`docs/legacy/`** (non-executable design history), making this repo producer-only.

The four retired correlation strategies (now owned upstream): **temporal**,
**normalized-entity**, **spatial-haversine**, **external-id**.

Moved under `docs/legacy/`:
- `docs/legacy/federation/hub/**` (query, index, package_loader, normalize, layer_registry, adapters/moneysweep)
- `docs/legacy/readiness/{spiderweb_spatial_lane,moneysweep_package_gate}.py`
- `docs/legacy/scripts/{build_spiderweb_spatial_lane,ingest_moneysweep_package,federation_conformance_check,assess_moneysweep_package}.py`
- `docs/legacy/tests/**` (7 consumer tests + `test_federation_hardening_hub_xid.py`)

The `.github/workflows/intake-normalize.yml` workflow was deleted. **Cross-repo
consequence:** that workflow fired when moneysweep-pr's `intake-delivery` workflow
pushed `data/intake/pr_intake/spiderweb_pr_derivatives.csv`, normalizing it via the
spatial-lane builder. With it gone, delivered derivatives are **no longer auto-normalized
here, with no signal back to the sender.** This is a deliberate behavioral change of the
producer-only pivot, but it touches a sibling repo — see the precondition reminder.

### Retired consumer-flow docs/schema (resolved)
The docs/schema that described the retired consumer flow were relocated or annotated:
- `docs/legacy/contracts/PR_INTAKE_DERIVATIVE_HANDOFF.md` (relocated)
- `docs/legacy/contracts/CONTRACT_FINANCE_CONNECTIVITY_HEALTH.md` (relocated)
- `docs/legacy/schemas/spiderweb_spatial_lane_record.schema.json` (relocated; schema count 41, still ≥11)
- `docs/CONTRACT_FINANCE_PRODUCTION_FUSION_RECIPE.md` (deprecation banner + legacy paths)
- `data/intake/pr_intake/README.md` (deprecation banner)

## Co-resident standalone subsystems (kept by decision)
`earthgpt/` (satellite anomaly), `gebco/` (bathymetry), and `llm/` (UAP RAG) are
independent projects co-resident in this repo. They are **not** part of the federation
producer path (zero federation imports) but are retained here by decision (they are wired
into CI: `earthgpt` selftest gate, dedicated `test-gebco` job, `llm` subprocess from the
FastAPI server). Relocating them is a separate, out-of-scope effort.

## Cross-repo resolutions
1. **Resolved** — the four cross-producer correlation strategies (temporal /
   normalized-entity / spatial-haversine / external-id) were **re-homed into thehub-pr**
   (`src/hub/correlate.py` + the `hub correlate` step; merged thehub-pr #10). The central
   aggregator now owns cross-producer correlation, where it sees all producers; PRIIS's
   record↔infrastructure linking is unchanged. An earlier read confirmed neither the hub
   nor PRIIS covered these before, so this closed a real gap rather than a duplication.
2. **Resolved** — the moneysweep-pr → spiderweb delivery sender was retired
   (moneysweep-pr #250: removed the cross-repo delivery step + `deliver_derivatives.py`).
   The normalizer itself is preserved at `docs/legacy/scripts/build_spiderweb_spatial_lane.py`
   should the spatial lane ever be re-homed.
