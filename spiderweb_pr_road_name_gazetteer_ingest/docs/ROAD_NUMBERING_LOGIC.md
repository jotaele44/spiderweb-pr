# Puerto Rico road-numbering logic

What a Puerto Rico route number tells the gazetteer, and what it does not.
The code that applies these rules is in `pipeline/road_gazetteer_ingest.py`.

## Number bands

| Band (`route_number_band`) | Numbers | Layout |
|---|---|---|
| `primary_band` | 1–99 | Main links between regions. No geographic pattern in the numbers. |
| `secondary_band` | 100–299 | Join municipios to the primary network. Laid out roughly as a grid: PR-100 is in the southwest and numbers rise toward the northeast. |
| `tertiary_band` | 300–9999 | Local and rural network. Published sources disagree on the upper limit (999 or 9999). The ingest uses 9999 because Census TIGER 2025 contains routes up to PR-9991. |
| `unknown` | anything else, or no number | |

The bounds live in `ROUTE_NUMBER_BANDS`. If DTOP/ACT data shows different cut-offs, change them there.

## A band is not a network class

A route keeps its number for its whole length, but its *network* (primary, urban primary, secondary, tertiary) can change depending on the area it passes through. So:

- `route_number_band` comes only from the number. It never overwrites `road_class`, which is whatever the source declares.
- When a DTOP row's declared network differs from its band, the ingest records a `ROUTE_BAND_CLASS_DIVERGENCE` conflict at **LOW** severity. Treat it as a cue to review the row, not as an error. It is checked only for DTOP (T1) rows, because TIGER `RTTYP` and OSM `fclass` don't use DTOP network names. In TIGER 2025 for Puerto Rico, `RTTYP` is only `M`, `O` or blank, so it carries no network information.

## Suffixes and ramales

- A letter after the number is kept in `route_number` (`3R`) and also stored in `route_suffix` (`R`).
- `R` stands for *ramal*: a branch or loop of the base route, often through a town centre. PR-2 has several. `is_ramal` is true for these rows.
- `PR-3` and `PR-3R` are related but separate routes. The suffix stays in `route_number`, so name-variance conflicts never group a ramal with its parent route.
- Ramal rows also get `Ramal <n>` and `PR-<n> Ramal` aliases.

### Names that look like route references but are not parsed

- A bare `Ramal N` name is **not** read as route `NR`. In TIGER 2025 it is ambiguous. Some are route spurs: `Ramal 110` (two municipios), alongside `Pr- 110R`. Others are local streets in a subdivision: `Ramal 3 Amaneceres` and `Ramal 4 Amaneceres` in Carolina. The suffixed forms (`Pr- 110R`, `Pr- 3r`) are parsed.
- `Carr N Int` / `Carr N Interior` names a local *interior* road off route N. It parses as route N because that is the route it is attached to; the name keeps the `Int` qualifier.

## Kilometre markers

Locations along a route are given as a kilometre marker counted from the route's origin, sometimes with hectometres: `Carr. 3 Km 5 Hm 2` = km 5.2. `km_marker_from_text` parses these, and `parse_route_ref` returns them as `km`. The canonical feature table doesn't store them, because they describe a point on a road rather than the road itself. They are there for consumers that resolve free-text locations.

## Recognised spellings

`route_number_from_text` / `ROUTE_PATTERNS` accept `PR-n`, `PR n`, `P.R. n`, `Puerto Rico Highway/Hwy/Route n`, `Carretera [Estatal] n`, `Carr. n`, `Ruta n`, and `n PR`.

## Source precedence

DTOP/ACT route data (T1) > Census TIGER (T2) > OSM (T3). OSM is used only for aliases and context; see `ROAD_GAZETTEER_INGEST_RUNBOOK.md`.

## What TIGER 2025 looks like (all 78 municipio files)

Counts from one full ingest run, kept here so a later run can be compared with them:

| | rows |
|---|---|
| canonical road rows | 178,603 |
| with a route number | 4,909 (`primary_band` 570, `secondary_band` 1,042, `tertiary_band` 3,297) |
| no route number (`unknown`, mostly `Cll …` streets) | 173,694 |
| ramal (`R` suffix) | 64 |

Most common route spellings: `Pr- N` (4,443), `Carr N` (148), `Pr- NR` (58), `Pr N` (44). Besides `R`, a few routes carry the suffixes `P`, `N` or `E`; those are kept in `route_suffix` but not interpreted.

## Route registry

`registry/roads/pr_routes.json` (at the repo root) is the committed, pinnable output of this logic. It has one record per route number:
- the numbering parts (`route_ref`, `base_number`, `suffix`, `is_ramal`, `route_number_band`)
- every municipio the route runs through, each with a bounding box
- a bounding box for the whole route
- up to five TIGER name spellings

Schema: `schemas/pr_route.schema.json`. Provenance is in `registry/roads/pr_routes_manifest.json`, which holds the SHA-256 of each of the 78 TIGER input files and the registry's own `registry_sha256`.

**Coverage.** The registry only covers segments the source labels with a route number. TIGER 2025 gives 1,222 routes. It is not the complete DTOP network, so a route missing from the registry is unknown, not proof that the route does not exist.

**Rebuild.** Run the ingest (above), then:

```bash
python3 pipeline/build_route_registry.py \
  --input data/reference/roads/processed/road_canonical_features.csv \
  --tiger-dir data/reference/roads/raw/tiger2025
```

The build is deterministic, so the same input gives a byte-identical file. Municipio names come from `manifests/census_partnership_pr/municipio_universe.csv`, which lost its accents. The builder restores them against the GNIS municipality names in `registry/natural_features/`.

## Use by other federation repos

skywatcher-pr (OCR label classification) and ovnis-pr (free-text case locations) should use the exported `road_canonical_features.csv` / `road_feature_names.csv` columns, or call `parse_route_ref`, instead of copying these rules. To find where a route runs, pin `registry/roads/pr_routes.json` by its `registry_sha256` from the manifest.

## Sources

- <https://en.wikipedia.org/wiki/List_of_highways_in_Puerto_Rico>
- <https://en.wikipedia.org/wiki/1953_Puerto_Rico_highway_renumbering>
- <https://wiki.aaroads.com/wiki/Roads_in_Puerto_Rico>
