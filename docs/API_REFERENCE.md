# API reference (T12-99)

The public Python modules are PEP 561-typed (each shipped package carries a
`py.typed` marker), so editors and `mypy` resolve their types directly. For a
browsable HTML reference, generate it on demand with [`pdoc`](https://pdoc.dev)
— no committed build artifact, no extra CI job.

## Generate locally

```bash
pip install pdoc
pdoc -o site/api \
  pipeline integration federation readiness provenance_utils run_modes release_check
open site/api/index.html   # macOS; use xdg-open on Linux
```

## HTTP API

The FastAPI backend (`server/backend/main.py`) documents its own routes: run it
and open `/docs` (Swagger UI) or `/openapi.json`. The NOAA aerial imagery routes
are the ones the Spatial map's "Aerial imagery" controls call:

| Route | Returns |
|---|---|
| `GET /imagery/eri/datasets` | The flights registered in `configs/eri_imagery_sources.yaml` (id, label, event, date, extent, zoom range, link to the flight in the NOAA bucket). `503` if the registry is unavailable. |
| `GET /imagery/eri/{dataset_id}/footprints.geojson` | One polygon per source image, decoded from the bucket's key listing, with the image name, size and source URL. Listed once, then cached under the cache root (see below). `502` if the bucket cannot be listed. |
| `GET /imagery/eri/{dataset_id}/tiles/{z}/{x}/{y}.png` | A 256 px Web-Mercator RGBA tile composited from the images under it; transparent where the flight has no coverage. Served from memory or the disk cache when present, otherwise rendered and stored there. `404` outside the flight's zoom range or for an unknown flight, `422` when the tile covers more than 24 source images, `502` if no image under the tile could be read, `503` without `rasterio`. |

The bucket publishes GeoTIFFs in EPSG:4326 and no tile pyramid, which is why the
tiles are rendered here. Only flights in the registry can be requested; no
request parameter names a host or an object key. Rendering needs `rasterio` and
`PyYAML`, both in the `server` extra.

**Tile cache.** Rendering a tile takes seconds the first time, so rendered tiles
are kept on disk under the cache root: `$SPIDERWEB_DATA_HOME/cache/eri_imagery/`
in the desktop app, `cache/eri_imagery/` in a checkout. `ERI_TILE_CACHE_MAX_BYTES`
sets its budget (default 500 MiB; `0` disables the disk cache; `unlimited` never
evicts); past it, the tiles viewed least recently are deleted. Cached tiles are
served without the network. To render an area ahead of time:

```bash
python3 scripts/prewarm_eri_tiles.py --dataset pre_event_2022_cb2201a --bbox=-66.125,18.455,-66.095,18.47 --zooms 14-17 --dry-run
```

Drop `--dry-run` to render. Write the bbox with `=`, since its west longitude
starts with `-`. The whole area has to fit, tiles already cached included: a run
whose area would exceed 90 % of the budget (the level eviction trims to) is
refused unless `--force` is given. A run succeeds only if every tile of the area
is in the cache at the end; a tile that could not be saved, or was evicted,
makes it exit 1.

## Key public entry points

| Module | Purpose |
|---|---|
| `run_all` | Unified pipeline CLI (`spiderweb-run`). |
| `release_check` | Release gate (`spiderweb-release-check`). |
| `integration.ilap_airspace_bridge` / `integration.aasb_airspace_bridge` | Spiderweb GeoJSON/CSV producers. |
| `integration.mbil` | MBIL municipal-proximity scoring. |
| `integration.kml_export` | Native GeoJSON→KML serializer. |
| `federation.envelope` | Cross-repo evidence envelope + `CONTRACT_VERSION`. |
| `federation.hub.query` | Cross-producer correlation query. |
| `pipeline.logging_config` / `pipeline.config_loader` / `pipeline.seeding` / `pipeline.path_safety` | Observability + robustness helpers. |
| `provenance_utils` | Reproducibility metadata + GeoJSON `_meta`. |
| `spiderweb.gis_query` / `spiderweb.gis_catalog` / `server.backend.gis_api` | `/gis/*` viewer API: AOI query, identify, search, export, catalog ([GIS_VIEWER_API.md](GIS_VIEWER_API.md)). |

The curated lint/type allowlist in `.github/workflows/ci.yml` tracks which
modules are fully ruff/black/mypy-clean today; it grows over time.
