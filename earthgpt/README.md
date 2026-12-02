# earthgpt

Satellite-imagery context + metrics layer, with a self-test gate wired into the
release pipeline.

## What's here
- `metrics.py` — per-image metrics (`compute_single_metrics`).
- `selftest.py` — the 7-gate self-test (`run_selftest`) the release gate and CI
  run as a non-gating WARNING-on-failure check.
- `context*.py`, `corridor_graph.py`, `features_lite.py` — context normalization,
  corridor graphing, lightweight feature extraction.
- `async_fetch.py`, `cache_index.py`, `io_utils.py`, `ios_profile.py` — fetch,
  caching, and IO helpers.
- `tiles_provider.py` — imagery provider bridge. Routes tile fetches through
  OSM (`tiles.py`, the default), NASA GIBS or Sentinel Hub
  (`imagery/providers/`), falling back to OSM when a provider fails.
  `fetch_tile_xy_with_provenance()` returns the provider that actually served
  the tile. Pass it to `pipeline.analyze_node(..., fetch=...)` to score
  provider imagery.

## Configuration
- `EARTHGPT_TILE_PROVIDER` — `osm` (default), `gibs` or `sentinelhub`.
- `EARTHGPT_DATE_RANGE` — `YYYY-MM-DD/YYYY-MM-DD` for GIBS / Sentinel Hub
  (default `2024-01-01/2024-03-31`).
- The GIBS layer is the imagery package's `IMAGERY_GIBS_LAYER`; Sentinel Hub
  needs `SENTINELHUB_CLIENT_ID` / `SENTINELHUB_CLIENT_SECRET`.

To load EarthGPT output into `priis.db`, see
`integration/earthgpt_sqlite_import.py` (CLI) and `llm/earthgpt_tool.py`.

## Install
```bash
pip install -e ".[earthgpt]"
```

## Self-test
```bash
python -c "from earthgpt.selftest import run_selftest; print(run_selftest())"
```

CI runs this in the `test` job and the release gate runs it as
`earthgpt_selftest` (degrades to WARNING, never FAIL — see `release_check.py`).
