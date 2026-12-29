# Documentation index

A subsystem-grouped map of the ~50 docs in this directory (T12-93). Start with
the [root README](../README.md) and [QUICK_START](QUICK_START.md), then dive into
the relevant subsystem below.

## Getting started
- [QUICK_START.md](QUICK_START.md) — install + first run
- [EXECUTION_GUIDE.md](EXECUTION_GUIDE.md) — running the pipeline end to end
- [ARCHITECTURE.md](ARCHITECTURE.md) — spatial/operational and federation architecture
- [RECONSTRUCTION_MODE.md](RECONSTRUCTION_MODE.md) — the 3D site-history tool and its site-file format
- [MODEL_BUILDER.md](MODEL_BUILDER.md) — how to build a 3D model of any place, from a one-line request
- [FR24_EXECUTABLE_RETIREMENT.md](FR24_EXECUTABLE_RETIREMENT.md) — bounded ownership-closure ledger
- [TESTING.md](TESTING.md) — test tiers and how to run them
- [RELEASE_READINESS.md](RELEASE_READINESS.md) — the release gate

## Roadmap & planning
- [unfinished_implementation_ledger.v1.json](unfinished_implementation_ledger.v1.json) — **status authority**: open work, blocker class and normalized score
- [OPTIMIZATION_STRATEGY_2026-12-28.md](OPTIMIZATION_STRATEGY_2026-12-28.md) — latest audit (desired vs measured) and the ordered optimization strategy
- [ROAD_TO_100.md](ROAD_TO_100.md) — (superseded snapshot) leverage-ordered ledger for the last stretch to 100% (code-closable vs data-blocked)
- [NEXT_100_TASKS_V2.md](NEXT_100_TASKS_V2.md) — the active 100-task roadmap
- [ROI_TASK_LEDGER.md](ROI_TASK_LEDGER.md) — completed-work ledger
- [archive_reuse_triage.md](archive_reuse_triage.md)

## Contracts, schema & validation
- [SCHEMA_AND_EXPORT_CONTRACTS.md](SCHEMA_AND_EXPORT_CONTRACTS.md)
- [ARTIFACT_MANIFEST_STANDARD.md](ARTIFACT_MANIFEST_STANDARD.md)
- [airspace_schema.md](airspace_schema.md)
- [export_contract.md](export_contract.md)
- [validation_gates.md](validation_gates.md)
- [confidence_model.md](confidence_model.md)
- [lineage_model.md](lineage_model.md)
- [contracts/](contracts) — per-artifact contract docs

## Federation
- [federation_readiness.md](federation_readiness.md)
- [CONTRACT_FINANCE_PRODUCTION_FUSION_RECIPE.md](CONTRACT_FINANCE_PRODUCTION_FUSION_RECIPE.md)
- [CONTRACT_FINANCE_REAL_DATA_CALIBRATION.md](CONTRACT_FINANCE_REAL_DATA_CALIBRATION.md)
- [pr_intake_router_execution.md](pr_intake_router_execution.md)
- [pr_intake_router_moneysweep_lane.md](pr_intake_router_moneysweep_lane.md)
- [pr_intake_router_spiderweb_lane.md](pr_intake_router_spiderweb_lane.md)

## RLSM ontology & registry (reference)
> The FR24 / RLSM screenshot-processing pipeline migrated to
> [skywatcher-pr](https://github.com/jotaele44/skywatcher-pr) (the airspace producer).
> These reference docs remain for the operational ontology and registry contract.
- [RLSM_OPERATIONAL_ONTOLOGY_V0_1.md](RLSM_OPERATIONAL_ONTOLOGY_V0_1.md)
- [FAA_REGISTRY_PIPELINE.md](FAA_REGISTRY_PIPELINE.md)

## Spiderweb language & calibration
- [SPIDERWEB_LANGUAGE_BRIDGE.md](SPIDERWEB_LANGUAGE_BRIDGE.md)
- [ACCESS_POINT_TERMINOLOGY_DECISION.md](ACCESS_POINT_TERMINOLOGY_DECISION.md) — why the access-point registries do not use the acronyms ILAP and OSAP
- [SPIDERWEB_OPERATIONAL_CALIBRATION.md](SPIDERWEB_OPERATIONAL_CALIBRATION.md)
- [AIRCRAFT_HOME_BASE_INTELLIGENCE.md](AIRCRAFT_HOME_BASE_INTELLIGENCE.md) — retired historical context

## GIS / DEM / geodata
- [ACCESS_POINT_REGISTRIES.md](ACCESS_POINT_REGISTRIES.md) — Inland and Off-Shore Access Point registries: evidence rules, relationships, API, map workspace
- [ACCESS_POINT_SCIENTIFIC_METHOD.md](ACCESS_POINT_SCIENTIFIC_METHOD.md) — terrain and bathymetry processing, candidate discovery, vertical-datum contract, what is not validated
- [ACCESS_POINT_CAPABILITY_INVENTORY.md](ACCESS_POINT_CAPABILITY_INVENTORY.md) — baseline, capability audit, cross-repository matrix, open defects
- [GIS_EXPORT_GUIDE.md](GIS_EXPORT_GUIDE.md) — GeoJSON/KML/QGIS consumption
- [EXTERNAL_AERODROME_LAYER.md](EXTERNAL_AERODROME_LAYER.md)
- [PR_GEODATA_INTEGRITY_AUDIT.md](PR_GEODATA_INTEGRITY_AUDIT.md)
- [DUCKDB_SPATIAL.md](DUCKDB_SPATIAL.md) — embedded spatial SQL for ad hoc joins/queries over on-disk GeoJSON
- [geo_sar/README.md](geo_sar/README.md) — FED-GEO-SAR-001 preparation: capability reconciliation, contracts, pilot ledger, durable job ledger and its durability receipt
- [GIS_VIEWER_API.md](GIS_VIEWER_API.md) — `/gis/*` catalog, identify, search, AOI query/export, and the map viewer tools
- DEM workflow: [PR_DEM_END_TO_END_PROCESS.md](PR_DEM_END_TO_END_PROCESS.md),
  [PR_DEM_ONE_TILE_PILOT.md](PR_DEM_ONE_TILE_PILOT.md),
  [PR_DEM_REGIONAL_EXPANSION_CONTROLLER.md](PR_DEM_REGIONAL_EXPANSION_CONTROLLER.md),
  [PR_DEM_REVIEW_LOCK_WORKFLOW.md](PR_DEM_REVIEW_LOCK_WORKFLOW.md),
  [PR_DEM_FOLLOW_UP_PACKET_WORKFLOW.md](PR_DEM_FOLLOW_UP_PACKET_WORKFLOW.md),
  [PR_DEM_QGIS_QUEUE_STYLE_GUIDE.md](PR_DEM_QGIS_QUEUE_STYLE_GUIDE.md),
  [PR_DEM_QGIS_REVIEW_GUIDE.md](PR_DEM_QGIS_REVIEW_GUIDE.md)

## Remote-sensing monitoring
- [remote_monitoring/ARCHITECTURE.md](remote_monitoring/ARCHITECTURE.md) — `spiderweb.remote_monitoring` Phase-0 provenance backbone

## Real-time data acquisition
- [REALTIME_DATA_ACQUISITION_AUDIT.md](REALTIME_DATA_ACQUISITION_AUDIT.md) — inventory of every live-source acquisition subsystem, retry/backoff/scheduling gaps, and prioritized optimization recommendations

## Dashboard & UI
- [FRONTEND_AUDIT.md](FRONTEND_AUDIT.md) — state of the `server/frontend` SPA:
  defects, inert controls, intentional stubs, and the product-grade delta

## Policy & structure
- [DATA_POLICY.md](DATA_POLICY.md)
- [MONOREPO_SPLIT_EVALUATION.md](MONOREPO_SPLIT_EVALUATION.md) — split decision (T12-97)
- [API_REFERENCE.md](API_REFERENCE.md) — generating the API reference (T12-99)

## Per-subsystem package READMEs
- [gebco/README.md](../gebco/README.md) — bathymetry / DEM
- [earthgpt/README.md](../earthgpt/README.md) — satellite metrics + selftest
- [llm/README.md](../llm/README.md) — LLM query layer
