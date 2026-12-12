# Visualization snapshots

Default location the visualization engine API (`server/backend/viz_api.py`) reads
snapshots from. Each immediate child directory is one snapshot (`snapshot.json` plus
`layers/*.json`), named with lowercase letters, digits, `_` or `-`. Nothing is committed
here: a snapshot is built by an adapter (`viz_engine/adapters/`) or by
`viz_engine.snapshot.freeze_snapshot`, then copied in by an operator.

The API is off unless `SPIDERWEB_VIZ_ENABLED=1`; point it elsewhere with
`SPIDERWEB_VIZ_SNAPSHOTS`. See `docs/GEOSPATIAL_VISUALIZATION_ENGINE.md`.
