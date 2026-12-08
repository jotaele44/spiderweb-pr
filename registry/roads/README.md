# Puerto Rico route registry

| File | What it is |
|---|---|
| `pr_routes.json` | One record per route number: its numbering parts, and the municipios it runs through, each with a bounding box. Schema: `schemas/pr_route.schema.json`. |
| `pr_routes_manifest.json` | Provenance: the SHA-256 of each source TIGER file, counts, and `registry_sha256` of `pr_routes.json`. |

The data comes from US Census TIGER/Line 2025 roads, which are public domain. It is built by `spiderweb_pr_road_name_gazetteer_ingest/pipeline/build_route_registry.py`. Do not hand-edit it: rebuild it, and update its pin in every consumer.

**Coverage:** only segments TIGER labels with a route number. A route missing from the registry is unknown, not proof that it does not exist.

The numbering rules, the coverage caveat and how to rebuild are in `spiderweb_pr_road_name_gazetteer_ingest/docs/ROAD_NUMBERING_LOGIC.md`.
