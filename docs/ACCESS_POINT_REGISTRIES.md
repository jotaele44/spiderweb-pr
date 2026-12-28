# Access-point registries: architecture and contracts

This document describes the two access-point registries, the evidence rules
they enforce, how records relate to one another, the read-only API and the
map workspace. For the names used, see
[`ACCESS_POINT_TERMINOLOGY_DECISION.md`](ACCESS_POINT_TERMINOLOGY_DECISION.md).
For processing methods and the vertical-datum rules, see
[`ACCESS_POINT_SCIENTIFIC_METHOD.md`](ACCESS_POINT_SCIENTIFIC_METHOD.md).

## What this is, in one paragraph

Inland Access Points and Off-Shore Access Points are two independent registries
of candidate geographic features, built on one shared foundation
(`spiderweb/access_points/`). Each record states what is known about a place
and, separately for each kind of claim, how well it is supported. The code
enforces four distinctions that the rest of this document expands on: a mapped
anomaly is not a feature; a feature is not an access point; an access point is
not a passage; and a passage is not connected to anything. Being near something
is a reason to look, never evidence of identity or connection.

## Current contents

Built from committed inputs by `scripts/build_access_point_registries.py`:

| Registry | Records | Status | Where they came from | Class |
|---|---|---|---|---|
| Inland | 4 | CANDIDATE | Crosswalked from `configs/ilap_registry.yaml` (a quarry, a hydro tunnel, a sinkhole, a spring) | COMPUTED |
| Off-Shore | 5 | PROVISIONAL_DISCOVERY | Operator labels `OSAP-SEED-001` to `-005`; **no coordinates, depths or openings recorded** | FACT |
| Off-Shore | 1 | CANDIDATE | Crosswalked from the same legacy file (a coastal discharge node) | COMPUTED |
| Relationships | 0 | — | No inland and off-shore record lie within 2 km of each other | COMPUTED |

No record is VERIFIED. No record's evidence reaches beyond the lowest rung of
the ladder described below.

The registries also hold reference sources listed by the metadata-discovery run
of 2026-11-16 (see "Source discovery runs"): 177 in the Off-Shore registry (40
multibeam surveys, 105 sounding surveys, 25 gridded surveys, 6 topobathymetric
and 1 bathymetric LiDAR project) and 3 terrestrial LiDAR projects in the Inland
registry. All 47 surveys named by the earlier Guayama–Punta Tuna receipt were
listed again and are held once. They are citations, not measurements: no survey
product is held for them, and no record cites one.

The Inland registry also holds the first two sources whose exact bytes were
held: two 1 m LiDAR elevation tiles, each registered with the SHA-256 of the
full file (see "Real-survey processing"). They are grids, so they are
registered but are not direct measurements, and no record cites them either.

The Off-Shore registry holds its first survey product whose exact bytes were
held: one gridded multibeam survey file, `W00247_MB_VR_MLLW_3of4.bag`,
registered with the SHA-256 of the full file under the lineage of the survey
it belongs to (see "The off-shore run of 2026-11-18"). It is a grid, so it is
registered but is not a direct measurement, and no record cites it.

The Inland registry also holds three published reference maps supplied by the repository owner,
each by the hash of its exact bytes: the USGS outlines of sinkholes deeper than
30 m, the USGS areas of sinkholes 5 to 30 m deep, and the Planning Board's
northern karst limit (see "Reference maps and the comparison with them"). They
are published interpretations, not measurements, and no record cites them.

The five provisional records cannot advance until the screenshots they came
from are registered with their exact bytes and hash.

## Six identities, kept apart

| Identity | What it is | Identifier |
|---|---|---|
| Source manifestation | One exact published thing: a file, a service response | `APSRC-…`, from provider, native id, address and content hash |
| Original observation | One record inside one source, kept as the source stated it | `INAP-OBS-…` / `OFAP-OBS-…` |
| Physical feature | The registry's statement that something exists | `INAP-PR-…` / `OFAP-PR-…` |
| Derived geometry | A shape computed from observations by a named method | `APGEO-…` |
| Relationship | A typed, evidenced link between two records | `APREL-…` |
| Historical continuity | Which feature record replaces which | `supersedes` on a feature |

A revised file under the same name is a new source manifestation. Raw source
labels and attributes are stored verbatim on the observation; normalised values
are added beside them, never in place of them.

## Eight evidence dimensions

Each assertion about a feature addresses exactly one question. None answers
another.

`EXISTENCE` · `MORPHOLOGY` · `NATURAL_OR_ARTIFICIAL_ORIGIN` ·
`PHYSICAL_OPENING` · `ACCESSIBILITY` · `FUNCTION` · `CONNECTIVITY` ·
`TEMPORAL_VALIDITY`

Each carries a tier — `UNRESOLVED`, `CANDIDATE`, `SUPPORTING`, `DIRECT` or
`CONTRADICTED` — and a claim class: `FACT`, `COMPUTED`, `BINDING`,
`INFERENCE`, `ASSUMPTION`, `HYPOTHESIS` or `UNKNOWN`.

## How a tier is lowered

Whatever tier an assertion claims, the rules in
`spiderweb/access_points/rules.py` only ever lower it:

| Condition | Ceiling |
|---|---|
| Basis is discovery-only (proximity, name, same category, equal counts, a contract or funding record, a screenshot annotation, …) | CANDIDATE |
| Basis describes shape only, and the dimension is not existence or morphology | CANDIDATE |
| Claim is a hypothesis, an assumption or unknown | CANDIDATE |
| Claim is an inference | SUPPORTING |
| No cited source is at least referenced by a stable identifier | CANDIDATE |
| No cited source is a held, hashed, rooted sensor observation | SUPPORTING |
| A cited source is not in the registry | CANDIDATE |

Worked example. A multibeam survey, held and hashed, shows a steep round basin
25 m deep. An assertion that a feature **exists** there, on that basis, is
worth DIRECT. An assertion that the basin is a **physical opening**, on the
same basis, is worth CANDIDATE: depth and shape describe a basin, and say
nothing about whether it opens into anything.

A contradiction is preserved. If one assertion says a dimension is DIRECT and
another says it is CONTRADICTED, the dimension is CONTRADICTED until someone
adjudicates.

## The ladder

The strongest statement the evidence supports is computed, never stored:

| Rung | Requires |
|---|---|
| ANOMALY | Nothing. Something was noticed. |
| FEATURE | Existence at SUPPORTING or DIRECT |
| OPENING | FEATURE, and a physical opening at DIRECT |
| PASSAGE | OPENING, and accessibility at DIRECT |
| CONNECTION | PASSAGE, and connectivity at DIRECT |

Rungs cannot be skipped: direct evidence of accessibility without a directly
observed opening leaves a record at FEATURE.

## Status and promotion

`PROVISIONAL_DISCOVERY` → `CANDIDATE` → `UNDER_REVIEW` → `VERIFIED`, with
`REJECTED` and `SUPERSEDED` as terminal states.

- A record is PROVISIONAL_DISCOVERY while no source behind it is at least
  referenced by a stable identifier.
- A record becomes VERIFIED only through `AccessPointRegistry.promote`, which
  refuses unless: the evidence reaches OPENING; no dimension is contradicted;
  an observation carries source-backed coordinates; the existence and opening
  assertions were accepted by a named reviewer; and every source they cite is
  registered with its exact bytes.
- **The producer cannot verify its own evidence.** A reviewer whose identity
  equals the registry's producer is refused, and acceptance recorded by the
  producer does not count.
- There is no automatic or bulk promotion anywhere in the package, and no
  write endpoint in the API.

## Registry documents

Each registry is one JSON document under `registry/access_points/`,
conforming to `schemas/access_point_registry.schema.json`. A document carries
the SHA-256 of its own content and closing record counts. Loading re-checks
every rule above, so a document that was edited by hand, truncated, or that
claims a status its evidence does not support does not load. Ingestion is
idempotent: adding an identical record again changes nothing; adding different
content under an existing identifier is refused.

Rebuild with `python scripts/build_access_point_registries.py`; check that the
committed files are current with `--check`. The build is deterministic.

## Relationships between records

Relationships live in a separate ledger
(`registry/access_points/relationships.json`,
`schemas/access_point_relationship_ledger.schema.json`) because they may cross
the two registries.

| Relationship type | What it establishes | Can be verified |
|---|---|---|
| SAME_VERIFIED_PHYSICAL_FEATURE | The two records are one feature | Yes |
| DOCUMENTED_ENGINEERED_CONNECTION | Engineered connectivity only | Yes |
| MEASURED_HYDRAULIC_CONNECTION | Hydraulic connection only | Yes |
| VERIFIED_GEOLOGICAL_CONTINUITY | Geological continuity only | Yes |
| SHARED_GEOLOGICAL_UNIT | Context: same mapped unit | No |
| SPATIAL_ADJACENCY | Context: near each other | No |
| HYPOTHESIZED_CONNECTION | A proposal, of a stated kind | No |
| CONTRADICTORY_RELATIONSHIP | Evidence against a named relationship | No |
| UNRESOLVED_RELATIONSHIP | Not adjudicated | No |

**Four things are loosely called a connection** — geological continuity,
hydraulic connection, engineered connectivity and human accessibility. A
relationship establishes at most one of them. Water reaching a place says
nothing about whether a person can; a shared rock unit says nothing about
whether water flows.

A relationship is verified only if it is of a verifiable type, its evidence is
worth DIRECT, it cites a registered source, it was accepted by a reviewer other
than the producer, and no contradiction is recorded against it.

**Paths.** A path between two records is verified only if every link in it is
verified *and* every link establishes the same kind of connection.

| Path state | Meaning |
|---|---|
| VERIFIED | Every link verified, one kind of connection |
| MIXED_KINDS | Every link verified, but for different kinds — not one connection |
| HYPOTHETICAL | At least one link is not verified |
| UNRESOLVED | At least one link is unadjudicated |
| CONTRADICTED | At least one link has evidence against it |
| NO_PATH | No recorded path |

Records from the older naming schemes (flight tracks, investigation clusters
and so on) may appear in a relationship only as context or conjecture. They can
never be declared the same feature as an access-point record, or verifiably
connected to one.

**Identity.** Whether two records are the same thing is settled by an
authoritative basis accepted by an independent reviewer — never by a name, a
distance, a category or a count. Correspondences keep their cardinality
exactly: one-to-one, one-to-many, many-to-one, many-to-many, unmatched, or
unresolved. A join never copies a record.

## Read-only API

`server/backend/access_points_api.py`, mounted in `server/backend/main.py`.
All routes are `GET`; any other method answers 405.

| Route | Returns |
|---|---|
| `/v1/access-points` | Both registries with file hash and counts |
| `/v1/access-points/vocabulary` | Controlled vocabularies, read from the code |
| `/v1/access-points/{registry}/features` | A page of records as GeoJSON; `bbox`, `status`, `feature_class`, `limit` (1–500), `cursor` |
| `/v1/access-points/{registry}/features/{feature_id}` | One record |
| `/v1/access-points/{registry}/features/{feature_id}/evidence` | Assertions with asserted and effective tiers, sources, and what blocks verification |
| `/v1/access-points/{registry}/sources` | Sources held, by provider and provenance state |
| `/v1/access-points/relationships` | Relationships with the class each may be drawn as |
| `/v1/access-points/paths` | Paths between two records, each with its state |
| `/v1/access-points/controls/cross-section` | A synthetic control section, labelled as such |

`{registry}` is `inland` or `offshore`.

- **Compatibility.** These are the first versioned routes in the backend. No
  existing route, response or parameter changed. [FACT: route inventory test]
- **Errors.** 404 for an unknown registry or record, and for an identifier
  that belongs to the other registry or to an older naming scheme (no data
  crosses that line); 400 for a malformed query or an ambiguous identifier; 422
  for an out-of-range parameter; 503 when a registry document is missing or
  fails verification — for that registry only.
- **Every response** carries a `provenance` block (file path, SHA-256, counts)
  and a `scope` block stating that the result has no identity effect.
- **Records without coordinates** are returned with `geometry: null` and
  counted in `unlocated_count`. Nothing gives them a position.
- **No write, review or promotion endpoint exists.** The backend has no
  authentication of any kind, so a write route would be unguarded. Promotion
  is a library call made by a named reviewer.

## Map workspace

The Spatial module gains an **Access points** group
(`server/frontend/src/spatial/accessPoints/`):

- Separate toggles for the two registries. Each loads, draws and fails on its
  own; one being unavailable never hides the other.
- Status is shown by shape as well as colour: a filled disc for verified, an
  open ring for candidate, a small faint ring for provisional. A halo appears
  only where a horizontal uncertainty is stated; no halo means unknown.
- Records without registered coordinates are listed, not drawn.
- Selecting a record shows the ladder with the reached rung, the eight
  dimensions, each assertion with its asserted and effective tier, what blocks
  verification, and each source with surveyed, published and retrieved dates
  shown separately.
- The Graph module gains a relationship explorer in which every class has its
  own line pattern and text label, so an unverified link cannot be mistaken
  for a verified one.
- A cross-section view draws each surface on its own vertical reference unless
  a datum join is allowed, and leaves unsurveyed stretches blank.

**3D.** The workbench does instantiate Cesium when the 2D/3D control is used,
but that runtime is a bare scene: it has no terrain, no data layers and no
tests, and the shared runtime interface has no way to add a layer. Access-point
layers are therefore 2D only, and the panel says so in 3D mode. [FACT]

**Coverage limit.** The map camera is clamped to a Puerto Rico envelope. A
record far off shore could not be brought into view; none exists yet. [FACT]

## Source discovery runs

A discovery run asks public catalogues which surveys they list for a set of
search boxes, keeps the exact answers, and writes one sealed catalogue of what
it saw. It is planned, bounded and off unless explicitly granted.

**Search areas are not positions.** A run has two kinds of target:

| Target | Where the box comes from | Class |
|---|---|---|
| Analyst corridor | Drawn from a locality name in `configs/access_point_discovery_corridors.yaml`, one per off-shore seed | ASSUMPTION |
| Point box | Computed around a point a registry already holds, with the half-width stated in the same file | COMPUTED |

A corridor says where to look. It never gives a seed a coordinate, a depth or
an extent: the corridor file is refused if an entry states a position, a depth
or a feature, the registry builder does not read it, and no corridor can be
certified. The Guayama corridor is the existing one, unchanged, so a run can be
compared with the August source-denominator receipt.

**Three commands**, all in `scripts/discover_access_point_sources.py`:

| Command | Network | Effect |
|---|---|---|
| no option | None | Prints the plan: every target and the first request each provider would make |
| `--execute --run-id <date>` | Metadata requests only | Writes the run under `evidence/access_points/source_discovery/<date>/` |
| `--verify <date>` | None | Replays the kept bytes and fails if they no longer reproduce the receipts |

A live run needs
`SPIDERWEB_ACCESS_POINT_ACQUISITION=metadata:<requests per target>:<who granted it>`.
That number bounds one target; `--max-total-requests` bounds the run. A provider
stopped by either ceiling is reported NOT_AUTHORIZED, never empty. Requests go
out with a generic user agent, only an allow-list of response headers is kept,
and a redirect is refused.

**What a run writes.** One receipt per target, the exact response bytes, and
`source_catalogue.json`: every source once, the targets and registries that
listed it, the datum string the inventory published (placeholders counted, not
accepted), and review flags for registered points that fall inside a listed
footprint envelope. `CURRENT.json` names the catalogue the registry builder
reads, with its hash. A run directory is never overwritten.

**What a run establishes.** That a catalogue listed a survey for a box on a
date. [FACT] It does not establish that the survey covers a particular place in
the box, what it measured there, or anything about a feature. Sources it adds to
a registry are REFERENCED_ONLY with unknown coverage; registering them changes
no feature, observation, geometry or status (tested). A survey the Guayama
receipt already names is not registered a second time.

**Rebuilding a catalogue.** The receipts and the kept bytes are the record and
are never edited. The catalogue is derived from them, so
`--recatalogue <date>` may rebuild it offline — and refuses if the kept bytes no
longer reproduce every receipt.

### The run of 2026-11-16

Executed under an explicit grant from the repository owner: at most 15 requests
per search box and 150 in total. It used 48. Every one of the 48 provider
queries answered cleanly; 29 returned rows and 19 returned none. 3.15 MB of
responses are kept under
`evidence/access_points/source_discovery/2026-11-16/raw/`, and replaying them
offline reproduces every receipt and the catalogue. [FACT]

| Search box | Basis | Topobathy LiDAR | Bathy LiDAR | Multibeam | Sounding | Gridded (BAG) | Terrestrial LiDAR |
|---|---|---|---|---|---|---|---|
| North-west of Aguadilla (`OSAP-SEED-001`) | Analyst corridor | 4 | 0 | 21 | 9 | 2 | — |
| Desecheo (`OSAP-SEED-002`) | Analyst corridor | 1 | 0 | 17 | 5 | 1 | — |
| South-western shelf (`OSAP-SEED-003`) | Analyst corridor | 4 | 1 | 14 | 38 | 13 | — |
| Guayama–Punta Tuna (`OSAP-SEED-004`) | Analyst corridor | 4 | 0 | 14 | 29 | 4 | — |
| South of Vieques (`OSAP-SEED-005`) | Analyst corridor | 2 | 0 | 13 | 36 | 7 | — |
| Around `OFAP-PR-000006` | Point box | 5 | 0 | 4 | 7 | 1 | — |
| Around `INAP-PR-000001` | Point box | 0 | — | — | — | — | 2 |
| Around `INAP-PR-000002`, `-000003`, `-000004` | Point boxes | 0 | — | — | — | — | 3 each |

The counts are what each catalogue listed for the box [FACT]; 180 distinct
sources once repeats across boxes are removed [COMPUTED]. The "other
bathymetric survey" layer listed nothing in any off-shore box and the IfSAR
layer nothing in any inland box; because those queries ran cleanly, "none
listed" may be said for those layers and those boxes, and for nothing wider.

What the run found beyond the counts:

| Finding | Class |
|---|---|
| The Guayama box lists everything the August receipt named (47 of 47) plus one more multibeam survey (`NF-13-02`) and three more gridded surveys (`F00729`, `H12935`, `H13147`); nothing was withdrawn | COMPUTED |
| Those three gridded surveys were already in the August sounding list, so they read as newly published grids of known surveys, not new surveys | INFERENCE |
| Of the 10 LiDAR projects that carry a vertical-datum field, 8 hold a placeholder ("User Specified" ×6, "Not Provided" ×2). They are counted and not accepted as a datum | FACT |
| The other 2, both terrestrial, say NAVD88. An inventory datum string describes a project; it binds no product. It must be checked against each product's own metadata before any vertical join, the more so because Puerto Rico's own vertical datum is PRVD02 | FACT, with an open check |
| The multibeam catalogue reports file counts and sizes **for the box asked about**, not for the survey. Those values are kept per box (`query_scoped_attributes`) and are not treated as a conflict. Per box they sum to between 5 GB and 64 GB of raw multibeam files | FACT |
| The elevation inventory publishes its metadata and data-access "links" as HTML fragments or as prose ("Will be available from …"). The adapter now keeps the field verbatim and cites only a real address; two projects therefore have no address yet | FACT (defect found by the run, fixed) |
| 18 review flags: registered points that fall inside a listed footprint envelope. Every envelope is project-wide, so a flag says "look here", not "this place was surveyed". No status changed | COMPUTED |

What the run does not show: that any listed survey covers the place a seed
refers to (the seeds have no position); what any survey measured anywhere; or
anything about an opening, a passage or a connection. No data product was
downloaded.

## Real-survey processing

One real survey product has been taken through the whole path: fetched under an
explicit grant, hashed, bound to the vertical reference it states, cut to a
window, searched for closed basins, and compared with a second, independent
survey of the same ground.

**Fetching a product** is separate from discovery and narrower
(`spiderweb/access_points/products.py`). A product is fetched only by its exact
address, under its own grant
(`SPIDERWEB_ACCESS_POINT_ACQUISITION=product:<files>:<bytes>:<who granted it>`)
that bounds both the number of files and the total bytes. The size is checked
before any byte is read: a response with no declared length, a length over the
remaining ceiling, or a length that disagrees with the catalogue is refused. One
exception is opt-in, for servers that generate a file on request and declare no
length: a session made with `allow_undeclared_length=True` streams the body and
aborts, deleting the partial file, the moment it passes the remaining ceiling or
the catalogue's stated size, and its manifest records
`length_declared_by_server: false`. The
file is hashed as it is written. A metadata grant cannot be spent on a product,
nor a product grant on a catalogue query. There is no bulk path.

**A run is declared** in `configs/access_point_survey_runs.yaml` and has two
halves. `--extract` needs the held products and writes the small pieces that are
committed: lossless window subsets, the download manifests, and a summary of a
wider window. The default and `--check` of
`scripts/process_access_point_survey.py` use only what is committed and must
reproduce the sealed report exactly. The window centre is the point the registry
already holds for the target record; a run that states a position is refused.

### The run of 2026-11-17

Two tiles of the USGS 1 m elevation model that cover the registered point of
`INAP-PR-000003`, fetched under an explicit owner grant of two named files and
800 MB (716 MB used). They are not in the repository; their hashes are.

| | 2018 survey | 2024 survey | Class |
|---|---|---|---|
| Product | `USGS_1m_x72y204_PR_PRVI_F_2018.tif`, 332,533,267 bytes | `USGS_1M_19_x72y204_PR_PuertoRicoUSVI_D24.tif`, 383,650,591 bytes | FACT |
| Surveyed | 2018-04-17 to 2019-04-19 | 2023-12-27 to 2025-03-20 | FACT |
| Vertical datum as stated | NAVD88, in one programme-wide sentence of the abstract | the same sentence | FACT |
| Can that datum be true there? | No: NAVD88 is not realised in Puerto Rico | No | COMPUTED |
| Published vertical uncertainty | 7.2 cm RMSE (project figure, from the elevation inventory) | none published | FACT |
| Closed basins ≥ 1 m deep and ≥ 100 m² in the 1 km window | 17, deepest 3.0 m | 19, deepest 3.1 m | COMPUTED |
| Strongest tier the shape evidence reaches | SUPPORTING | CANDIDATE (uncertainty unknown) | COMPUTED |
| Rung a scratch registry would give them | FEATURE | ANOMALY | COMPUTED |

What the two surveys say together [COMPUTED]:

- 13 of the 17 basins in the 2018 survey are also in the 2024 survey (bounding
  boxes overlapping by at least half); their deepest points lie a median 2.2 m
  apart. Four appear only in 2018 and six only in 2024, all near the 1 m depth
  threshold.
- Over the million cells of the window the two surfaces differ by a median of
  1 cm (median absolute difference 7.7 cm; 89% of cells within 0.3 m). So the
  two products share a vertical reference in practice, whatever it is called.
- The registered point of `INAP-PR-000003` falls inside the bounding box of a
  shallow basin in both surveys (1.1 m and 1.3 m deep, about 4,200 m²), 44 to
  75 m from its deepest point.
- In a wider 3 km window, read from the held tiles, the nearest basin deeper
  than 10 m is about 1.3 km from the point, and the deepest closed basin is
  12 m (2018, which covers 77% of that window) or 16.5 m (2024).

What this does and does not show:

| Statement | Class |
|---|---|
| There is a shallow closed depression at the registered point, seen by two independent surveys | COMPUTED |
| No closed basin deeper than about 3 m lies within 500 m of the registered point | COMPUTED |
| The legacy record calls this place a sinkhole of a cave system. Nothing in either surface shows an opening, a shaft or a cave; a 1 m elevation grid cannot | FACT about the method |
| Whether the legacy coordinate is where the record's author meant is not established; its accuracy was never stated | UNKNOWN |
| Thresholds (1 m, 100 m², half-overlap) are working values, not calibrated | FACT |

No feature, observation or status changed. A detection is a shape. It was not
attached to the record: distance is discovery, not identity.

### The off-shore run of 2026-11-18

The first seabed survey taken through the same path
(`spiderweb/access_points/bathymetry_run.py`,
`scripts/process_access_point_seabed.py`; declared under `seabed_runs` in
`configs/access_point_survey_runs.yaml`). It has the same two halves as an
inland run, and differs in two ways, both on purpose:

- **It names no target record and states no position.** No off-shore record
  holds one. The only place it names is a declared search area, and a run that
  states a position, a box or a target record is refused.
- **The vertical uncertainty is the product's own, cell by cell**, not one
  figure for a whole project.

The product is file 3 of 4 of NOS hydrographic survey W00247, the one grid of
that survey which the August 2026 receipt
(`evidence/marine/w00247_bag_v0_1/w00247_bag_receipt.json`) found inside the
Guayama–Punta Tuna search area. One metadata request froze the survey's landing
page; one file was fetched under an explicit grant of one file and 8 MB
(6.9 MB used). The file is not in the repository; its hash, its download
manifest and a 58 KB lossless copy of its base grid are.

| | W00247, file 3 of 4 | Class |
|---|---|---|
| Product | `W00247_MB_VR_MLLW_3of4.bag`, 6,935,533 bytes, SHA-256 `b0daca03…65e8` | FACT |
| Same bytes as the August receipt | Yes: hash, size, covered cells, elevation range and uncertainty range all agree | COMPUTED |
| Surveyed | 2013 (survey inventory); the grid file is dated 2021-12-07 | FACT |
| Grid read | Base grid only: 256 × 256 cells of 64 m, 7,910 with data (12%) | FACT |
| Not read | The file's finer refinement grids (2.4 to 32 m) | FACT |
| Seabed elevation | −1,026.3 to −58.8 m, median −217.2 m | COMPUTED |
| Vertical datum as stated | MLLW, in a structured metadata element and in the coordinate system's name | FACT |
| Can that datum be checked for the region? | Not assessed: a tidal datum has no regional extent to test against. It is never called plausible, so the surface is not joinable to a land surface | COMPUTED |
| Sign | The coordinate system is named as a depth; the stored values are elevations (all negative). Used as stored, not re-signed | FACT |
| Published uncertainty, per cell | 0.18 to 17.6 m, median 2.0 m, 90th percentile 5.6 m | FACT |
| Covered extent against the search area | Fully within. The search area is an analyst's box, not a position | COMPUTED |
| Closed depressions ≥ 2 m deep and ≥ 4 cells | 3; none nested | COMPUTED |

The three depressions [COMPUTED]:

| Depth | Area (lower bound) | Depth uncertainty | Depth ÷ uncertainty | Tier reached | Floor |
|---|---|---|---|---|---|
| 6.5 m | 0.66 km² | 2.6 m | 2.5 | CANDIDATE (below the significance floor of 3) | −78.3 m |
| 4.8 m | 0.67 km² | 1.1 m | 4.5 | SUPPORTING | −78.5 m |
| 2.8 m | 0.05 km² | 0.7 m | 4.1 | SUPPORTING | −78.4 m |

All three are broad and nearly flat: depth is about one hundredth of their
width or less, mean wall slopes are 1 to 1.6 degrees, and 75 to 93% of each is
flat floor. They lie within about 1.5 km of one another on the shallow edge of
the survey, with floors at the same level to within 0.2 m and spill levels 2 m
apart. None meets the rule for a steep-walled pit. Each was classed as a
seafloor depression, which is a shape.

**What the survey cannot show** [COMPUTED]. A cell counts as part of a
depression only where the water above it is deeper than the uncertainty of a
difference of two of its heights. Over 4,426 of the 7,910 covered cells (56%)
that floor is above the 2 m minimum depth, so a 2 m depression there could not
be reported; the median floor is 2.8 m and the highest 24.8 m. **Over more than
half of this survey, no detection is not no depression.** The report carries
its own check: with the uncertainty ignored the surface shows four closed lows,
the three reported and one more (2.1 m deep, four cells) that the rule
withheld. So the three are not an effect of the rule.

| Statement | Class |
|---|---|
| Three closed seabed depressions 2.8 to 6.5 m deep exist in the 64 m base grid of this survey | COMPUTED |
| Two of them exceed their own uncertainty by a factor of four; one does not reach three | COMPUTED |
| A scratch registry would file all three as CANDIDATE: one at the ANOMALY rung, two at FEATURE | COMPUTED |
| Whether they are landforms, sediment lows or gridding artefacts is not established: one survey, one epoch, base grid only | UNKNOWN |
| Nothing in a 64 m grid can show an opening, a shaft or a cave | FACT about the method |
| The survey lying inside the search area places no seed. No off-shore seed gained a coordinate | FACT |
| Thresholds (2 m, four cells) are working values, not calibrated | FACT |

No feature, observation or status changed. The off-shore run has its own
pointer (`CURRENT_SEABED.json`), so the inland pointer and report are
byte-identical to before.

### The same file read from its finer grids (2026-11-19)

The survey file carries, under each of its 7,910 covered base cells, one finer
grid with its own node spacing: 2.4 to 32 m, median 8.7 m. Two further runs read
those grids from the file already held — **no download, no network request** —
resampled to 8 m cells (`resolution_m: 8`):

- `2026-11-19-offshore-8m` keeps the base-grid run's thresholds (2 m, 16,384 m²),
  so only the resolution changes.
- `2026-11-19-offshore-8m-small` lowers the area floor to 1,024 m² (16 cells of
  8 m). The floor was declared before the run and not tuned afterwards.

Both runs share one committed 8 m subset (2.4 MB) and a 10 KB grid of the
finer-grid node spacing. They reuse the base-grid run's frozen landing page and
download manifest. The seabed pointer still names the base-grid run, and the
registry is unchanged.

**How a cell is filled** [FACT, checked]. GDAL's resampled mode puts in each
8 m cell the **mean elevation** of the finer-grid nodes inside it and the
**largest** of their uncertainties. A cell with no node stays empty. Nothing is
interpolated. The plan expected the mean for both bands; the check below showed
otherwise, and the largest is the cautious choice. At extract time, every cell
was recomputed from all 809,925 nodes: all 319,157 cells agree to 1 mm, and
cells with no node are empty in both.

| | Base grid (V9) | Finer grids at 8 m | Class |
|---|---|---|---|
| Covered cells | 7,910 of 64 m | 319,157 of 8 m | COMPUTED |
| Cells with no node, inside covered base cells | — | 187,087 of 506,240 (37%) | COMPUTED |
| Median cell uncertainty | 2.0 m | 0.48 m | COMPUTED |
| Covered cells where a 2 m depression cannot be reported | 56% | 32% | COMPUTED |
| Closed depressions at the V9 thresholds | 3 | 8 (2 nested) | COMPUTED |
| Of these SUPPORTING | 2 | 2 | COMPUTED |

An empty cell is an outlet, so empty ground can lose depressions but never gain
one. Where a finer grid's nodes are further apart than 8 m, some cells receive
no node.

**Do the V9 depressions persist?** The rule was fixed before the runs: SPLIT if
two or more finer outer depressions have their deepest point inside the earlier
outline's box; otherwise PERSISTED if a finer deepest point lies within one base
cell (64 m) and the depths agree within the combined uncertainty. **All three
persisted** [COMPUTED]:

| V9 (64 m) | At 8 m | Distance between deepest points | Tier at 8 m |
|---|---|---|---|
| 6.5 m, CANDIDATE | 7.1 m | 6 m | CANDIDATE |
| 4.8 m, SUPPORTING | 5.3 m, with a 3.3 m basin nested inside | 17 m | CANDIDATE |
| 2.8 m, SUPPORTING | 4.0 m | 13 m | SUPPORTING |

The 4.8 m depression falls to CANDIDATE at 8 m: its depth uncertainty is now
the largest node uncertainty over many more cells, so it no longer clears three
times its uncertainty. Beside the 2.8 m one, 200 m east and outside its V9
outline, a second depression 4.6 m deep appears (SUPPORTING). Both readings
come from the same soundings, so persistence is a consistency check, not
replication.

**The small-area run** finds two depressions more. One is 3.7 m deep and
14,600 m² (SUPPORTING). The other is about 15 m deep, about 2,900 m² and has
13° walls, at the shelf edge (floor −101.5 m). It is smaller than one base cell
and so carries the possible-artefact flag; under the stated rule every
depression smaller than one base cell does. In the finer-grid nodes it is a
narrow west–east line about 160 m long, and only 13 nodes lie more than 10 m
below its rim [COMPUTED from the held file]. With the uncertainty ignored, the
small-area run sees two further closed lows, 8.9 and 6.4 m deep, that the
uncertainty rule withheld.

**Is it a seam between finer grids? The declared test says no.** One
south-to-north profile through its deepest point showed the north side about
8 m lower than the south side would continue, and it was first read as a seam.
A seam test was then written and fixed before it was applied to any detection
(`survey.seam_test`; the rule is in `docs/ACCESS_POINT_SCIENTIFIC_METHOD.md`,
section 3). It calls a depression SEAM_LIKELY only if it is narrow and
grid-aligned, shows a level step across its axis along most of its length, and
that step continues past both ends. Applied to every outer depression in both
8 m runs [COMPUTED]:

| Depression | Width (cells) | Angle from grid axis | Step significant along its length | Step continuing past its ends | Classification |
|---|---|---|---|---|---|
| 15.1 m, 2,944 m² | 2.5 (limit 2) | 5.3° (limit 5°) | 40% (needs 80%) | 10% (needs 50%) | NOT_SEAM_LIKE |
| The other seven outer depressions | 9 to 51 | 1.6° to 26° | 26% to 67% | 0% to 7% | NOT_SEAM_LIKE |

The 8 m step is real at the deepest column but is not consistent along the
object, so the seam reading over-generalised from one profile and is
withdrawn. The test itself does find a planted seam (tested on synthetic
surfaces), so its answer here is not a blind spot of the test. The object
stays a flagged, unexplained small depression: neither a seam nor a pit is
established. The shape of the rule was suggested by that one profile, which is
stated in the report.

| Statement | Class |
|---|---|
| The finer grids were read exactly as the file holds them (every cell recomputed from the nodes) | COMPUTED |
| The three base-grid depressions are present in the finer grids, in the same places | COMPUTED |
| Finer reading of the same soundings is not a second survey | FACT about the method |
| The 15 m linear object is a seam between finer grids | Not supported: the declared seam test says NOT_SEAM_LIKE |
| What the 15 m linear object is | UNKNOWN |
| Whether any of the depressions is a landform rather than a sediment low or a gridding effect | UNKNOWN |

No feature, observation or status changed, and nothing was registered.

### A search for an independent second survey (2026-11-20)

The depressions above come from one survey. A finer reading of the same file is
not replication; another cruise, another year and other soundings would be. A
declared search (`spiderweb/access_points/replication.py`,
`scripts/search_access_point_replication.py`; `replication_searches` in
`configs/access_point_survey_runs.yaml`) recorded what is available. It made
**two metadata requests and one download**, each under a grant from the
repository owner's in-session decision of 2026-11-20. Its sealed report is
rebuilt from committed evidence.

| Step | Result | Class |
|---|---|---|
| NOS survey H12935 (NOAA Ship Nancy Foster, 7–18 April 2016): the only gridded survey whose catalogue box overlapped the depressions | Fetched under a grant of one file and 40 MB: 37,801,093 bytes, SHA-256 `58ba678b…1df41`, held outside the repository. **Its own grid has no soundings within 11 to 17 km of any depression**; the survey's bounding box is not its coverage | FACT |
| Its coordinate system | The file gives no EPSG code for the horizontal part; matched by its parameters to EPSG:26920 and recorded as matched, not stated | COMPUTED |
| One query of the NCEI multibeam footprint service around the depressions' deepest points | Six cruises; the footprint polygons of RB0604 (2006), NF-14-01T (2014) and NF2202 (2022) contain five to eight of the eight outer depressions | COMPUTED |
| Is a cruise the same acquisition as W00247? | NF-13-02 has the same ship, year and an instrument model in common with W00247, so it is probably the same soundings; the others are independent. Settled from metadata on 2026-12-21: W00247's own page links NF-13-02 as its source cruise, so the two are the same acquisition (see "Replication metadata" below) | INFERENCE; COMPUTED 2026-12-21 |
| What NCEI holds for each independent cruise that crosses the depressions | Raw pings only | FACT (discovery catalogue of 2026-11-16) |
| The one processed grid crossing W00247 (EX1502L3, 50 m) | Its receipt of August 2026 shows nothing shallower than 448 m over W00247's covered cells; the depressions' floors are at 72 to 101 m | FACT |

**Outcome: BLOCKED.** Every independent cruise that crosses the depressions is
held only as raw multibeam pings. A grid made from raw pings needs the cruise's
own sound-speed, tide and attitude corrections. A grid improvised here would not
be evidence, so none was made, and the depressions stay unreplicated. Footprint
polygons are where a cruise ran its sonar, generalised; they are not coverage
of any one point.

**The NCCOS lead is closed: neither accession covers the depressions.** A web
search had found two NCEI accessions holding processed grids from NOAA's NCCOS
programme that might bear on them:

- **0131855**: NCCOS's own processing of the 2013 Nancy Foster survey,
  project M-I907-NF-13, the project W00247's processing report also names. It
  includes an 8 m grid. These are probably the same soundings gridded
  separately, so it could not replicate the depressions. If it covers them, it
  could still show whether the unexplained 15 m object is an artefact of one
  gridding.
- **0128255**: the 2014 Nancy Foster survey around St. Croix, which probably
  lies off the Puerto Rico shelf.

Seven metadata requests to their NCEI landing pages have all failed:

- five on 2026-11-20, in two attempts about an hour apart (HTTP 503, 502 or a
  timeout);
- two on 2026-11-22, one per page, both HTTP 503.

Each was made under a grant from the repository owner. No other host was used.

On 2026-11-23, under the owner's grant of four metadata requests, the same
records were read through NCEI's ISO metadata service instead. The landing-page
route (`/access/metadata/landing-page/bin/iso`) returned HTTP 503 for both. The
geoportal route (`/metadata/geoportal/rest/metadata/item/…/xml`) returned both
records, which are frozen with their manifests in
`evidence/access_points/real_survey/2026-11-23-nccos-metadata/`. What they state:

| Accession | Stated period | Stated bounding box (W, E, S, N) | Depressions | 15 m object |
| --- | --- | --- | --- | --- |
| 0131855 | 2013-03-05 to 2013-03-29 | −65.806, −65.460, 18.364, 18.582 | DOES_NOT_COVER | DOES_NOT_COVER |
| 0128255 | 2014-03-12 to 2014-05-02 | −64.930, −64.424, 17.632, 17.838 | DOES_NOT_COVER | DOES_NOT_COVER |

0128255 is the St. Croix survey (project M1907-NF-14), as expected. 0131855 is
titled for the "Northeast Grand Reserve", and its box lies north-east of Puerto
Rico, about 60 km north of the depressions. **Its record contradicts itself:**

- its abstract says it "applies to surveys W00246 and W00247";
- it places them "near the west coast" of Puerto Rico;
- yet its box contains neither W00247's seabed south of Vieques nor any west
  coast.

The classification follows the stated box only; the contradiction is recorded,
not resolved. Under the owner's grant a grid would have been downloaded only if
a stated box contained the depressions, so nothing was downloaded.

The lead is closed on the stated metadata. Two questions only NCCOS can answer
stay open:

- whether 0131855 holds a W00247 grid outside its stated box;
- whether any NCCOS processed bathymetry from another cruise covers the shelf
  south of Vieques.

On 2026-12-06 the inquiry was placed, unsent, as a draft in the owner's mailbox,
addressed to NCEI user services. On 2026-12-09, at the owner's instruction, it was
sent from the owner's mailbox under the owner's name. No answer is recorded yet.

**Bathymetric LiDAR is ruled out.** The depressions' floors are at 72 to 101 m,
beyond what airborne bathymetric LiDAR reaches.

**GMRT is a new lead, open.** The Global Multi-Resolution Topography synthesis
(Lamont-Doherty) publishes its own processed grids built from many cruises'
multibeam. Under the owner's grant of 2026-12-06, two metadata requests were made
to www.gmrt.org for the box −65.95 to −65.86 E, 17.78 to 17.83 N, which holds the
depressions and the 15 m object:

| Request | Result | Class |
|---|---|---|
| `GridServer/sizeinfo` | No response was kept; the error text was lost to an output filter, so why it failed is not known | FACT |
| `GridServer/metadata` | HTTP 200, 770 bytes, frozen with its manifest in `evidence/access_points/real_survey/2026-12-06-gmrt/`. It gives grid size, not the cruises behind it: GMRT 4.5.1 (December 2026), 61.15 m per node, 165 × 97 nodes | FACT |
| GMRT's node spacing here against W00247's 64 m base grid | About the same | COMPUTED |

The response names no contributing cruise, so on 2026-12-06 whether GMRT's cells
here came from an independent cruise could not be said, and nothing was
downloaded.

**GMRT, 2026-12-09: an independent synthesis does not show the depressions.**
Under the owner's grants of 2026-12-09 (three metadata requests, then one grid of
at most 5 MB), everything is frozen in
`evidence/access_points/real_survey/2026-12-09-gmrt/`:

| Step | Result | Class |
|---|---|---|
| GMRT's service documentation, then the GridServer WADL | They name `GridServer/attribution/cruises`, the service that lists the data behind a box | FACT |
| `attribution/cruises` for the same box | Two data sets: **RB0604** (R/V Ronald H. Brown, May 2006) and **EX1502L3** (Okeanos Explorer, 2015), both processed (`is_raw=false`). W00247 and NF-13-02 are not credited | FACT |
| Are they independent of W00247? | Yes: other ships, other years | INFERENCE (the independence rule) |
| The grid (`layer=topo-mask`, maximum resolution) | GMRT declares no length, so `DownloadSession` refused the first try before reading the body; with the opt-in above, one GeoTIFF of 66,174 bytes, SHA-256 `5bcf210d…f683ad9aa`, held outside the repository with its manifest | FACT |
| GMRT coverage inside the three W00247 basins' bounding boxes | Every cell valid | COMPUTED |
| The existing detection, W00247's parameters (2 m, 16,384 m², nested), after nearest-neighbour reprojection to EPSG:26920 at 61.15 m | Four closed depressions, all on the slope at 717 to 1,166 m; **none of W00247's three is found** within 64 m (NOT_FOUND ×3) | COMPUTED |
| GMRT's seabed at W00247's deepest points | −73.1 to −73.3 m, against W00247's floors of −78.3 to −78.5 m: about 5 m shallower. The rims roughly agree (within 0.3 to 2.4 m), and GMRT's relief in the 6.5 m basin's box is about 2 m | COMPUTED |
| W00247's three floors | Within 0.22 m of one another and 75 to 93 percent flat | COMPUTED |

What this does and does not settle:

- **The depressions are not replicated.** An independent processed synthesis
  covers them and shows none. [SUPPORTING] *Corrected on 2026-12-15, below: at
  the depressions themselves GMRT credits no cruise; its values there come from
  coarse contributed compilations, so this absence is weak evidence.*
- GMRT is gridded at about 61 m, states no per-cell uncertainty, does not say
  which cells are soundings and which are interpolation, and states no vertical
  datum. A constant datum offset cannot make or remove a closed basin, nor
  explain a 5 m difference confined to the floors while the rims agree. Absence
  in GMRT is therefore evidence against the depressions, not proof of absence.
- The identical, flat floors of three separate W00247 basins were read on
  2026-12-09 as fitting a gridding artefact at least as well as three real
  basins. The check below does not support that reading.
- The method script is kept beside the evidence as
  `gmrt_analysis.py.txt`; its result is `gmrt_comparison.json`.

No registry record, status or detection changed. Replication is no longer merely
BLOCKED: the one independent processed source found does not show the
depressions. *(Superseded on 2026-12-15: see the GMRT offset check below.)*

**The flat-floor check (2026-12-15): no sign of a gridding artefact.** At the
owner's request, the reading above was tested on W00247's own data. The BAG is
no longer held in this environment, so the test used the subsets committed from
it: the 8 m elevation and uncertainty grid, and the spacing of the BAG's finer
grids. The rule and its thresholds were written down before any number was
computed (`evidence/access_points/real_survey/2026-12-15-flat-floor-check/`):

| Test | Result | Flag |
|---|---|---|
| T1: are the floors flat at 8 m? | No. Only 0.6 to 6 percent of each basin's cells below its spill lie within 0.25 m of the 64 m floor; the 8 m minima are −78.76 and −79.69 m in the two shelf basins. The flat floors seen at 64 m are a property of that resampling, not of the soundings | reported |
| T2: is there a spike at the common floor level? | No. The 0.1 m bin at −78.25 m holds 190 cells against a neighbour median of 225.5 (ratio 0.84; the rule needed 3) | not flagged |
| T3: is the common level one connected flat surface? | No component links two basins, but 72.5 percent of the cells within 0.25 m of −78.44 m lie outside the basins: that depth is simply common across the shelf, which the rule did not anticipate | flagged by the outside-fraction clause |
| T4: are the floors sounded more sparsely than their surroundings? | No. Median finer-grid spacing 4.2, 5.2 and 5.5 m on the floors against 4.0, 5.5 and 5.6 m around them | not flagged |
| T5: is uncertainty higher on the floors? | Not in the two shelf basins (0.31 against 0.34 m; 0.41 against 0.41 m). The 4.8 m basin's box reaches the shelf edge, so its floor statistic includes slope cells and is not meaningful | not flagged (1 of 3) |

**Verdict under the declared rule: UNDECIDED**, because T3 fired on its
outside-fraction clause while T2 did not. In substance, nothing points to an
artefact: the floors are as densely sounded and as certain as their
surroundings, no flat plane at the shared depth links them, and at 8 m they are
not flat. The shared floor depth is best read as the shelf's common depth.
[INFERENCE] The conflict with GMRT, which is about 5 m shallower at the floors,
is explained below. No registry record, status or detection changed.

**Why GMRT reads about 5 m shallower at the floors: its sources there are 122
to 150 m grids that do not carry the floor depths, although a 1976 survey
sounded the two larger basins densely and recorded them (2026-12-15, settled
under the rule 2026-12-16, sounding density checked 2026-12-20, positions fixed
2026-12-21).** The test rule was committed
(`1946b67`) before anything was computed. Phase A used held data only; phase B
ran under the owner's grant of 2026-12-15, for host www.gmrt.org only:
- a re-fetch of the identical grid, byte-for-byte the same as on 2026-12-09
  (SHA-256 `5bcf210d…f683ad9aa`);
- four attribution requests.

Clause (c) of H1 was settled on 2026-12-16 under the owner's second grant:
three per-point grid-attribution requests to www.gmrt.org and one file from
pubs.usgs.gov (USGS Open-File Report 2013-1125, 1,589,490 bytes, SHA-256
`3e304f3d…6d317e`; held outside the repository, manifest committed). How the
answers would be read was committed first (`d34430d`), without changing the
rule's thresholds.

The sounding density behind GMRT's grids was checked on 2026-12-20 under the
owner's third grant: four metadata requests (the H09595 and OFR 2013-1125
landing pages, and GMRT cruise attribution over the 6.50 m and 4.78 m basins'
bounding boxes) and one file from data.ngdc.noaa.gov (H09595 point soundings,
46,596 bytes, SHA-256 `8739295c…a60dcfc`; held outside the repository, manifest
committed). The reading was committed first (`d09e4fb0`).

The two items left open were closed on 2026-12-21, at the owner's request
relayed through the session handoff queue:
- the 2.78 m depression and the closure of all three depressions, tested from
  the H09595 file already held, with no new fetch;
- the USGS source layer: one request for the OFR `downloads/` listing, then the
  file it names, `ofr2013-1125_PRBathSource.zip` (1,151,624 bytes, SHA-256
  `de0520fa…bac6f40`; held outside the repository, manifest committed).

That reading was also committed first (`02b354e2`).

A second request the same day opened a new vector: the closure and replication
of the three depressions. The reading was committed first (`50ebed1e`). The
fetches were the URLs named on the H09595 landing page, plus one datum grid:
- the H93 survey header, `H09595_h93.htm` (14,270 bytes, committed);
- the ISO XML record. The server redirected it to another host, so the item
  stopped as declared;
- the descriptive report, `H09595.pdf` (1,687,503 bytes, SHA-256
  `c4f89bf0…a5e732ef7ef3`; held outside the repository, manifest committed).
  It was fetched because the H93 header leaves the positioning method blank;
- `us_noaa_prvi.tif` from cdn.proj.org (14,254 bytes, SHA-256
  `b2d96872…bb0857a657e2`; held outside, manifest committed).

Nothing else was fetched.

Evidence is in `evidence/access_points/real_survey/2026-12-15-gmrt-offset/`,
`evidence/access_points/real_survey/2026-12-16-h1-provenance/`,
`evidence/access_points/real_survey/2026-12-20-sounding-density/`,
`evidence/access_points/real_survey/2026-12-21-closure-and-source/` and
`evidence/access_points/real_survey/2026-12-21-positions-and-replication/`.

| Hypothesis | Evidence | Status |
|---|---|---|
| H1 Resolution and source | GMRT credits **no cruise** in a ±0.003° box around any of the three deepest points. At the 6.50 m point it credits only "Puerto Rico Coastal Relief (NOAA)", maximum resolution 122.30 m. At the 4.78 m and 2.78 m points it credits that grid and "Puerto Rico (USGS)". The USGS report describes that grid as multibeam from eight surveys (2002 to 2013, gaps interpolated) published as **150 m** gridded bathymetry. Every grid GMRT uses at the points is therefore 122 m or coarser, so clause (c) is met. Averaging W00247 over blocks of up to 256 m still leaves it 2.9 to 3.6 m deeper than GMRT, so clause (b) fails and clause (c) decides (`h1_settle_result.json`). At 122 to 150 m the 2.78 m basin spans 2 to 3 cells and cannot be resolved; the 6.50 m and 4.78 m basins span 30 to 45 cells, 6 to 7.5 across, and could be (`h1_review_qualification.json`). The only earlier NOS survey under the points, H09595 (1976, 1:100,000), has 70 and 64 soundings in those two basins' boxes, about 126 m apart, the nearest 87 and 97 m from the deepest points, and its depths there match W00247 (median difference −0.01 and −0.15 m below the spill level). GMRT credits no swath cruise anywhere in either box. GMRT's grids therefore had soundings able to see the two larger basins and do not carry them: the gap is in the gridding or the mixing of sources, not in the soundings (`sounding_density_result.json`). The USGS grid's own source layer has no source polygon at any of the three points. The nearest is the interpolated 150 m surface from RB0604 (2006-008-FA), 1,561, 717 and 294 m away; only the 2.78 m point's ±0.003° attribution box reaches into it. So the USGS grid has no survey of its own at the points (`closure_and_source_result.json`) | SUPPORTED under the rule; for the two larger basins the cause is gridding or source mixing, not missing soundings |
| H2 Uniform offset | GMRT minus W00247 over 2,347 shelf cells away from the basins: median −0.96 m, interquartile range 13.8 m. There is no shelf-wide offset of about 5 m | NOT SUPPORTED |
| H3 Different survey or epoch | GMRT is 1.8, 3.2 and 3.3 m shallower than W00247 inside the three basin outlines, against −0.8, 0.0 and +1.1 m in a 200 m ring around each. The difference sits on the basins, as a coarse source that never resolved them would produce. A third survey, H09595 of 1976, agrees with W00247 (2013) inside the two larger basins to within 0.2 m, so the seabed there did not change between the two surveys. In the 2.78 m basin it also agrees, but on only three soundings (median +0.62 m as given, −0.54 m at the best registration). One of the three, 69.7 m, sits on the basin's steep southern edge. Without it the other two read 0.6 and 1.6 m *deeper* than W00247, which is UNCLEAR under the rule but not shallower (`positions_and_replication_result.json`) | NOT SUPPORTED; for the 2.78 m basin on a small sample |

What this changes:
- **The GMRT comparison of 2026-12-09 is withdrawn for all three basins.** For
  the 2.78 m basin (2026-12-16): a 122 to 150 m grid cannot resolve it. For the
  6.50 m and 4.78 m basins (2026-12-20): the reading committed before the
  fetches maps "H09595 sampled the basin and agrees with W00247" to withdrawn,
  and both basins fall there. GMRT not showing them is therefore not evidence
  against them. On 2026-12-16 the two larger basins had been left suspended,
  departing from that day's reading, because grid spacing alone could not
  explain the miss; the sounding check closes that question.
- **H09595's positions (fixed 2026-12-21).** The digital positions are
  already on NAD 83, so no conversion applies.
  - [FACT] The H93 header says: "Horizontal Datum of Records: North American
    Datum 1983; Original Horizontal Datum: Early Puerto Rico Island Datums".
    The Puerto Rico Datum on the landing page is therefore the field datum,
    not the datum of the file.
  - [COMPUTED] The positions as used since 2026-12-20 are identical to the NAD 83
    positions (displacement 0.0 m).
  - [COMPUTED] Had the file been left on Puerto Rico Datum, the
    `us_noaa_prvi.tif` grid would move it +38 m east and −219 m north. The
    grid-free 3-parameter conversion agrees to 3.4 m. The median depth mismatch
    against W00247 at that shift is 9.1 m, against 1.96 m with no shift, so an
    unconverted file is ruled out independently.
  - [COMPUTED] The empirical best shift (−56 m east, +8 m north) differs from
    the real conversion (none) by 56.6 m. That is INDETERMINATE under the
    reading: more than half a 64 m cell, less than one. It improves the
    mismatch by only 0.14 m, so it is not a datum effect.
  - [FACT] Positioning was Hi-Fix in range-range mode with Del Norte,
    calibrated by three-point sextant fixes (descriptive report, sections F
    and G; Verifier's Report).
  - [FACT] The descriptive report gives no figure for horizontal accuracy.
    Verification checked 86 of 913 positions and revised 12. The robustness
    test below therefore uses the declared default of 32 m.

  The 2026-12-20 handling, kept for the record: the landing page was read as
  giving the datum of the file. PROJ's transformation needed a grid outside
  that grant, so none was applied. Instead:
  - [COMPUTED] Registering H09595 against W00247 away from the basins puts its
    positions within about 100 m of W00247's frame (best shift −56 m east, +8 m
    north). The median depth mismatch rises from 1.8 m at under 100 m of shift
    to 3.9 m at 200 m and 5.6 m at 300 m.
  - [COMPUTED] Both tests give the same classes with the positions as given and
    at that best shift.
  - The reading covered a missing datum, not a stated one that cannot be
    transformed here, so this handling is recorded as a departure in
    `sounding_density_result.json`.
- [INFERENCE] **What the 1976 agreement says about the basins.** An independent
  survey made 37 years before W00247 (echo sounder; Hi-Fix and Del Norte
  positioning) records
  the same floor depths (about 77 m, against W00247's 78.3 and 78.5 m and
  GMRT's 73.1 to 73.3 m) inside the 6.50 m and 4.78 m basins. That supports
  their floors being real seabed rather than a W00247 artefact.
  No registry record, status or detection changed.
  Replication stays BLOCKED for the original reason: the independent swath
  cruises that cross the depressions are held only as raw pings.
- **The 2.78 m depression and closure in the 1976 soundings (2026-12-21).**
  Rim soundings are those on W00247's rim, within 192 m of the footprint. The
  test asks whether they are shallower than the floor in all eight 45° sectors.
  Every verdict holds with the positions as given and at the best
  registration (`closure_and_source_result.json`):

  | Depression | H09595 sampling and agreement | Closed in the 1976 soundings? |
  |---|---|---|
  | 6.50 m | sampled; agrees (2026-12-20) | **CLOSED**: 46 floor soundings, floor 77.0 m. All eight sectors have rim soundings 2.9 m or more shallower than the floor, at both positions [COMPUTED] |
  | 4.78 m | sampled; agrees (2026-12-20) | **NOT DECIDABLE (position)**: closed in all eight sectors as given. At the best registration one NE rim sounding reads 77.5 m against a 77.7 m floor, which the reading counts as open [COMPUTED] |
  | 2.78 m | **sampled** (4 soundings in the box, nearest 48 m, or 25 m at the best registration); **agrees** on 3 soundings below the spill | **NOT DECIDABLE AT 126 m SPACING**: two sectors have no rim sounding, and one is unclear [COMPUTED] |

  [INFERENCE] The 6.50 m depression is now independently shown as a closed
  basin, by a survey 37 years older than W00247. The 4.78 m and 2.78 m
  depressions have independently confirmed floor depths but unconfirmed
  closure.
- **Closure re-run on NAD 83 positions (2026-12-21, second request).** The
  rule is unchanged, and the NAD 83 positions are the frame. Robustness repeats
  the test at every 16 m shift within 32 m, 13 positions in all
  (`positions_and_replication_result.json`):

  | Depression | At the NAD 83 positions | Within 32 m | Verdict |
  |---|---|---|---|
  | 6.50 m | CLOSED (floor 77.0 m) | CLOSED at 13 of 13 | **CLOSED, robust** [COMPUTED] |
  | 4.78 m | CLOSED (floor 77.7 m) | CLOSED 8, OPEN 2, UNCLEAR 3 | **NOT DECIDABLE (position)** [COMPUTED] |
  | 2.78 m | NOT DECIDABLE AT SPACING (3 floor soundings, two sectors empty) | not decidable 9, OPEN 4 | **NOT DECIDABLE (position)** [COMPUTED] |

  - [COMPUTED] The 4.78 m flips come from single H09595 rim soundings of 77.0
    to 77.7 m. Moved 16 to 32 m southward, or 32 m east, they land on W00247
    rim cells that read 69.9 to 73.5 m.
  - [COMPUTED] The 2.78 m flips come from one 80.8 m sounding east of the basin.
    Moved 16 to 32 m north, it lands on a rim cell that reads 75.0 m.
  - [INFERENCE] On this steep ground a few tens of metres of position error
    decide the 4.78 m and 2.78 m closures. Fixing the datum did not settle
    them.
- **The 69.7 m sounding in the 2.78 m basin.**
  - [COMPUTED] It sits 162 m from the deepest point, in a footprint cell on the
    southern edge. W00247 reads 76.8 m there; its cells within 64 m range
    from 69.3 to 77.7 m and rise steeply to the south. So 69.7 m fits a
    sounding that belongs a few tens of metres south, on the rim
    (POSITION_CONSISTENT under the reading). The nearest other H09595
    sounding, 65 m away, reads 67.1 m.
  - [COMPUTED] Without it, two floor soundings remain. The closure is then NOT
    DECIDABLE AT SPACING at every one of the 13 positions, and the agreement
    test becomes UNCLEAR (+1.11 m).
  - With it, no position gives CLOSED. The reading's "cannot decide at all"
    condition is not met only because of the four OPEN positions above, all
    caused by the one 80.8 m slope sounding.
  - Plainly: the 1976 soundings cannot confirm the 2.78 m depression, and
    nothing they show against it survives a 32 m position change.
- **Replication options in the catalogs already held (no fetch).** Besides
  W00247 and H09595:
  - **No coverage.** No NOS sounding survey, BAG, USGS source polygon, lidar
    project or NCCOS record reaches any depression's box. H01514 (named in the
    reading) and H01532 are excluded as geometry artefacts; H01532 would not
    have reached the boxes anyway.
  - **Not usable.** The two GMRT grids are compilations of other sources.
  - **Possible.** Every other entry is POSSIBLE: no held catalog states a
    resolution for any survey, so none qualifies as CAN_TEST. The 14
    multibeam cruises in the NCEI catalog's bounding boxes are possible on
    their bounding boxes alone.
  - **The real options** are the cruises whose NCEI footprint polygons cover
    the deepest points:

  | Cruise | Year | Sonar | Covers the deepest point of | Could confirm or refute |
  |---|---|---|---|---|
  | NF2202 (Nancy Foster) | 2022 | EM710 / EM2040 | all three | POSSIBLE: resolution not stated in the catalog |
  | NF-13-02 (Nancy Foster) | 2013 | EM1002 / SeaBat 7125 | all three | POSSIBLE |
  | NF-14-01T (Nancy Foster) | 2014 | EM1002 / SeaBat 7125 | 6.50 m, 4.78 m (footprint reaches the 2.78 m box but not its point) | POSSIBLE |
  | EX1502L3 (Okeanos Explorer) | 2015 | EM302 | 4.78 m, 2.78 m | POSSIBLE |
  | RB0604 (Ronald H. Brown) | 2006 | SeaBeam 2112 | all three | POSSIBLE |

  [INFERENCE] Footprint polygons are generalised. GMRT credits none of these
  cruises inside the basin or point boxes. Any of them would turn CAN_TEST
  only if its gridded data at about 77 m is 230 m or finer (62.5 m for the
  2.78 m basin) and the swath truly crossed the basin. Shallow-water sonars
  like the EM710, EM2040 and SeaBat 7125 normally grid at a few metres at
  that depth. That is general knowledge, not something the catalogs state.
- **Replication metadata for NF2202, NF-13-02 and NF-14-01T (2026-12-21).**
  The reading (`declared_reading.json`, commit `6d777b0a`) was pushed before
  any fetch. NCEI's file query ignored the survey name, so the reading was
  amended before the per-depression queries (`declared_reading_amendment.json`,
  `f4913c71`). There were nine requests to www.ngdc.noaa.gov, three per cruise:
  each cruise's multibeam page, one file query over all three depressions, and
  one file query per depression box. No sounding or grid file was downloaded.
  The evidence is in `evidence/access_points/real_survey/2026-12-21-replication-metadata/`
  (`replication_metadata_result.json`).

  | Cruise | Dates | Sonar (NCEI page) | Raw files returned for the 6.50 / 4.78 / 2.78 m box | Independent of W00247 |
  |---|---|---|---|---|
  | NF2202 | 2022-04-06 to 04-19 | Kongsberg EM710; EM2040 | 17 / 17 / 2 | yes |
  | NF-13-02 | 2013-03-05 to 04-05 | Kongsberg EM1002 and Reson SeaBat 7125 | 11 / 9 / 1 (all EM1002) | **no: the same acquisition** |
  | NF-14-01T | 2014-03-04 to 03-10 | Kongsberg EM1002 and Reson SeaBat 7125 | 1 / 0 / 0 (SeaBat 7125) | yes |

  - **Line crossings are box-level only.** NCEI returns file names, sizes and
    times but no file geometry. A file returned for a box may pass the
    depression without crossing its deepest point, so every crossing is
    POSSIBLE, not confirmed. NF-14-01T's file query returns nothing for the
    4.78 m box, although its cruise footprint polygon contains that point.
    The footprint is generalised; the file query is the narrower test.
  - **Expected spacing at 75 m** uses nominal manufacturer beam counts and
    swath angles. The NCEI pages state neither per sonar, so the values are
    labelled NOMINAL. Across-track: EM710 and EM2040 about 1.0 m, EM1002 about
    5.0 m, SeaBat 7125 about 0.6 m. Along-track at each cruise's stated
    average speed: 0.9 to 1.4 m. Every figure is far finer than the 62.5 m
    and 230 m thresholds. NF2202's page gives exactly 400 beams per record,
    consistent with the nominal count.
  - **NF-13-02 is the acquisition W00247 was built from: SAME_ACQUISITION, not
    independent.** W00247's own NCEI page says its data were collected by
    NOAA Ship Nancy Foster. It runs 2013-03-05 to 03-14, inside NF-13-02's
    dates. Its backscatter mosaics are named R352 (Nancy Foster's hull code)
    at 400 kHz and 95 kHz, the frequencies of the SeaBat 7125 and the EM1002.
    The page also links NF-13-02's multibeam page.
    - One detail does not change the verdict. NCEI files every NF-13-02 EM1002
      file, including the ones over the depressions (13–14 March 2013), under
      the subfolder W00246. Only 74 SeaBat 7125 files sit under W00247. The
      95 kHz mosaic shows W00247 nonetheless used EM1002 data.
    - NF-13-02 is removed from the replication options.
  - **The smallest file sets** come from independent cruises only and were not
    downloaded. Each URL is linked from the cruise's own NCEI page.

  | Depression | Smallest set | Size |
  |---|---|---|
  | 6.50 m | NF-14-01T `MB/7125/001_0657.HSX.mb201.gz` (1 file) | 69,585,066 B |
  | 4.78 m | NF2202 EM2040, 8 files `0001`, `0002`, `0004`, `0005`, `0006`, `0009`, `0010`, `0025` (`…_NancyFoster.all.mb58.gz`) | 1,353,908,412 B |
  | 2.78 m | NF2202 EM2040 `0005_20220416_070038_NancyFoster.all.mb58.gz` (1 file, also in the 4.78 m set) | 86,525,737 B |

  - The three sets together are nine files and 1,423,493,478 bytes.
  - For the 6.50 m depression, NF2202 alone would need 8 EM710 files
    (1,498,689,162 B) or 9 EM2040 files (1,366,029,811 B).
  - Because crossings are box-level, a set can still miss a deepest point. The
    test is then not decided, not failed.
- **Replication stage 1 (2026-12-21): two raw files.**
  - **Reading and downloads.** The reading (`856e9ed7`) set the verdict rules
    before anything was downloaded. Two files were downloaded, each in its own
    session with the catalog size as the byte ceiling:
    - NF2202 `0005_20220416_070038_NancyFoster.all.mb58.gz`, 86,525,737 B,
      SHA-256 `4ae3e767…e450a`;
    - NF-14-01T `001_0657.HSX.mb201.gz`, 69,585,066 B, SHA-256
      `4e20186c…a3ca5f`.

    Both sizes equal the catalog sizes. The files are held outside the
    repository; their manifests are committed. The evidence is in
    `evidence/access_points/real_survey/2026-12-21-replication-stage1/`
    (`replication_stage1_result.json`).
  - **NF2202 0005: decoded.** It is an EM2040 file: 4,761 pings on 16 April
    2022, 07:00–07:14 UTC, giving 1,856,289 valid soundings and no unreadable
    bytes. Soundings were binned into W00247's 64 m cells; a cell counts when
    it holds 3 or more soundings, at their median depth. The same closure rule
    was then applied in six runs: given positions, four shifts of 16 m, and a
    narrower beam limit (|across-track| ≤ 1 × depth).
  - **NF-14-01T 001_0657: not decoded.** The HSX header names no projection,
    zone or datum for its position records. The multibeam records carry two
    all-zero arrays under flags `5b01`, and the file does not say which array
    holds the beam angles. Under the reading this is NOT DECIDED (decode); no
    format detail was guessed. [INFERENCE] If the positions are UTM zone 19N
    (an assumption, not stated in the file), the line's nadir passes 298 m
    from the 6.50 m deepest point. That is wider than the about 145 m half
    swath at about 70 m depth, so this file probably misses that point anyway.

  | Depression | Coverage of the footprint (given positions) | Floor: NF2202 / W00247, same cells | Rim | Verdict | Confidence |
  |---|---|---|---|---|---|
  | 6.50 m | 0 of 208 cells (NF2202 0005); NF-14-01T not decoded | — | — | NOT COVERED (NF2202); NOT DECIDED (decode) (NF-14-01T) | about 88%, unchanged |
  | 4.78 m | 125 of 186 cells (67%), deepest point covered; N and SW rim sectors empty in every run | 77.84 / 77.84 m | six covered sectors, all CLOSED in every run; sector medians 68.6–74.5 m | **PARTLY COVERED** (all six runs) | about 70%, unchanged |
  | 2.78 m | 16 of 16 cells (100%) | 78.28 / 78.19 m | eight sectors CLOSED at given positions; relief 1.24 m against W00247's 2.53 m on the same cells | **NOT DECIDED (position)** | about 60%, unchanged |

  - **2.78 m, runs.** The verdict differs across the six runs:
    - REPLICATED at the E, W and N shifts;
    - NOT REPLICATED (depth) at the given positions, because the relief is not
      comparable;
    - NOT REPLICATED at the S shift, where the single NE rim cell reads
      77.49 m, deeper than the floor less 0.5 m;
    - PARTLY COVERED under the narrower beam limit.

    One NE rim cell decides the outcome: 77.0–77.5 m in the 2022 data, against
    75.57 m in W00247.
  - **Observation, not a verdict.** Inside both covered footprints the 2022
    soundings agree with W00247 (2013) to a median of +0.09 m (4.78 m) and
    +0.11 m (2.78 m), with no tide applied. Every covered rim sector of the
    4.78 m depression is closed. The reading leaves confidence unchanged for
    PARTLY COVERED and NOT DECIDED, so no figure moves.
  - **4.78 m follow-on.** It is partly covered, so the remaining seven NF2202
    EM2040 files of the 2026-12-21 set would be needed. They total
    1,267,382,675 B and were **not downloaded**. The file query is box-level,
    so it is not known which of them reach the empty N and SW sectors.

  | File | Size |
  |---|---|
  | `0001_20220416_045210_NancyFoster.all.mb58.gz` | 115,847,619 B |
  | `0002_20220416_052700_NancyFoster.all.mb58.gz` | 208,481,030 B |
  | `0004_20220416_063118_NancyFoster.all.mb58.gz` | 199,669,222 B |
  | `0006_20220416_072244_NancyFoster.all.mb58.gz` | 219,512,220 B |
  | `0009_20220416_083918_NancyFoster.all.mb58.gz` | 206,487,159 B |
  | `0010_20220416_092143_NancyFoster.all.mb58.gz` | 221,714,954 B |
  | `0025_20220417_073252_NancyFoster.all.mb58.gz` | 95,670,471 B |
- **Replication stage 2 (2026-12-28): the remaining NF2202 files.**
  - **Reading.** The reading (`3b499d39`) was committed and pushed before any
    download. It fixed:
    - the download order;
    - the 1,267,382,675 B cap;
    - the stop rule;
    - how "out of reach" is decided for the 6.50 m depression. Only the two of
      the seven files that NCEI's geometry query returned for its box (0009,
      0010) can reach it; once both are tested and it is still not covered, it
      is out of reach.

    The stage-1 definitions were unchanged. The script reproduces stage 1
    exactly on 0005 alone.
  - **Downloads.** Files were downloaded one at a time, each with its catalog
    size as the byte ceiling, and every size matched:

    | Order | File | Size |
    |---|---|---|
    | 1 | 0004 | 199,669,222 B |
    | 2 | 0006 | 219,512,220 B |
    | 3 | 0009 | 206,487,159 B |
    | 4 | 0010 | 221,714,954 B |
    | 5 | 0001 | 115,847,619 B |

    That is 963,231,174 B in all. Stage-1 file 0005 was still held and matched
    its stage-1 manifest, so it was not fetched again. The files are held
    outside the repository; their manifests are committed in
    `evidence/access_points/real_survey/2026-12-28-replication-stage2/`
    (`replication_stage2_result.json`, `step_log.json`).
  - **How the stop rule was met.** After each file, the six runs were repeated
    on the pooled soundings: 23,253,342 valid soundings from six files by the
    end.
    - 0004 changed nothing.
    - 0006 filled the 4.78 m SW sector.
    - 0009 reached none of the 6.50 m footprint.
    - 0010 reached 23 of its cells, which made the 6.50 m depression out of
      reach.
    - 0001 filled the 4.78 m N sector.

    The stop rule was then met, and 0002 (208,481,030 B) and 0025
    (95,670,471 B) were not needed.

  | Depression | Coverage (given positions) | Floor: NF2202 / W00247, same cells | Rim (sector medians) | Verdict | Confidence |
  |---|---|---|---|---|---|
  | 6.50 m | 23 of 208 cells (11%), deepest point not covered; SE, S, SW and W empty | 74.52 / 75.15 m (edge cells only) | N, NE, E and NW all CLOSED, 70.5–70.8 m | **PARTLY COVERED** (all six runs); out of reach of the remaining files | about 88%, unchanged |
  | 4.78 m | 182 of 186 cells (98%), deepest point covered, no empty sector | 77.84 / 77.84 m | all eight CLOSED, 68.6–73.0 m; relief 4.84 m against W00247's 4.89 m | **REPLICATED** (all six runs) | **about 95%**, from about 70% |
  | 2.78 m | 16 of 16 cells (100%) | 78.28 / 78.19 m | NE OPEN (78.0–79.0 m), E UNCLEAR, six CLOSED; relief 0.25 m against 2.69 m | **NOT DECIDED (position)** | about 60%, unchanged |

  - **4.78 m.** An independent survey (NF2202, 2022) shows the same closed
    depression as W00247 (2013): the same floor, relief within 0.05 m, and a
    median difference of +0.06 m inside the footprint with no tide applied.
    This holds under every 16 m shift and under the narrower beam limit. Under
    the reading, confidence that it is a real closed basin rises to at least
    95%.
  - **2.78 m.** With the extra files, the NE rim reads 78.0–79.0 m, as deep as
    the floor, where W00247 reads 75.5 m. The verdict varies across the runs:
    - REPLICATED at the E and N shifts;
    - NOT REPLICATED at the given positions and at the W and S shifts;
    - PARTLY COVERED under the narrow beam limit.

    [INFERENCE] The 2022 data may show an outlet to the NE that W00247's 64 m
    cells do not resolve. That is not a verdict; confidence stays where the
    reading puts it.
  - **6.50 m, files not downloaded.** NCEI's query also returns seven NF2202
    EM2040 files for the 6.50 m box that are outside the seven named for
    stage 2. They total 937,827,698 B and were not downloaded:

    | File | Size |
    |---|---|
    | 0012 | 186,876,594 B |
    | 0014 | 140,887,801 B |
    | 0016 | 172,355,970 B |
    | 0017 | 126,197,988 B |
    | 0018 | 126,025,658 B |
    | 0019 | 95,610,270 B |
    | 0028 | 89,873,417 B |

    NF-14-01T 001_0657 stays NOT DECIDED (decode).
- The USGS grid includes RB0604 (2006-008-FA) among its eight surveys. Its
  source-polygon layer, now fetched, shows no source at the three points: the
  nearest is RB0604's interpolated 150 m surface, 294 to 1,561 m away. So the
  rule's NOT SUPPORTED clause does not apply. Even if it did, GMRT would see
  that survey only at 150 m. [INFERENCE] This suggests RB0604's swath, as USGS
  gridded it, did not reach the deepest points; only its raw swath can settle
  that.
- GMRT credits the USGS grid at the 4.78 m point even though its ±0.003° box
  does not reach any USGS source polygon. GMRT may carry the USGS grid's
  interpolated area beyond those polygons; this is not checked.
- History: the first write-up (`21068f2`) called H1 SUPPORTED by reading the
  absence of a credited cruise as the absence of high-resolution data. An
  automated review pointed this out, and the verdict was UNDECIDED until the
  sources were identified. The 2026-12-15 text said a USGS grid of
  "multibeam data" would reinstate the comparison; the reading committed
  before the 2026-12-16 fetches made that precise as multibeam at 64 m or
  finer, matching the rule's resolution test.
- EX1502L3 (2015), RB0604 (2006) and the basins: GMRT credits no swath cruise
  anywhere in any of the three basins' bounding boxes (the 2.78 m basin from
  the 2026-12-16 point box, the two larger ones from the 2026-12-20 basin
  boxes). Attribution lists only the cruises GMRT uses, not every track that
  passed (`ex1502l3_check.json`, `sounding_density_result.json`).
- The NCEI sounding catalog also lists H01514 as covering the points, but its
  polygon reaches the Gulf of Mexico (about −89°); that is a geometry artefact
  and H01514 was not used.
- Not checked:
  - which of the two grids GMRT uses at the 4.78 m and 2.78 m points, and
    whether GMRT ingested the USGS grid finer than its published 150 m;
  - H09595's horizontal accuracy. The documents give no figure, so the 32 m
    robustness radius is a default. A larger true error would only widen the
    position sensitivity of the 4.78 m and 2.78 m closures;
  - the H09595 ISO XML record (redirected to another host, not followed);
  - the closure of the 2.78 m depression, which neither the 1976 soundings
    nor the 2022 NF2202 files settle (the 4.78 m closure is replicated by
    NF2202 in stage 2);
  - whether the 6.50 m depression's deepest point is crossed by any
    independent swath. Six NF2202 files cover 11% of its footprint. The seven
    other NF2202 files in its box, NF-14-01T (not decodable without a stated
    projection), EX1502L3 and RB0604 were not fetched;
  - lever arms and tide in the NF2202 soundings. Neither was applied; the 16 m
    shifts bound the first.

No registry record, status or detection changed.

## Reference maps and the comparison with them

A reference set is somebody else's map. It is declared in
`configs/access_point_reference_sets.yaml` with the hash of its exact bytes, the
coordinate reference system **bound** to it and where that binding was read, and
the publisher's own statement of positional accuracy
(`spiderweb/access_points/reference.py`). The loader refuses a file whose bytes
differ from the declaration, refuses coordinates that cannot belong to the bound
system, and refuses a shapefile whose projection file names a different one. A
set that is not held is recorded by hash for lineage and never parsed.

| Set | Held | Role | Note |
|---|---|---|---|
| USGS Karst Map: sinkholes deeper than 30 m (1,173 outlines) | Yes, 1.0 MB | Labels | The export declares no coordinate system; bound to EPSG:32161 from the parent database, confirmed by 1,171 of 1,173 outlines falling inside the karst limit |
| USGS Karst Map: areas of sinkholes 5–30 m deep (31 polygons) | Yes, 0.2 MB | Context | Areas, not individual sinkholes |
| PR Planning Board northern karst limit (1 polygon) | Yes, 43 KB | Karst limit | EPSG:6566, from the archive's own projection file. Kept in the repository by the owner's decision of 2026-11-20; no separate licence text came with the layer |
| USGS Karst Map: rock units (805 polygons) | Hash only | Lithology | Used once, from the owner's upload |
| The parent geodatabase; a network link to the government map server | Hash only | Lineage | Not parsed; the link is never fetched |

`scripts/validate_access_point_detector.py` compares the closed-basin detector
with the label set on the held elevation tiles. The result is
**REFERENCE_COMPARED**, never MEASURED: within the map's stated 100 m tolerance,
88% of mapped sinkholes are closed depressions at least 30 m deep in the 2024
survey, against 51% for a displaced control; the detector reports only 32% of
them as separate objects, because it reports the outermost basin of a compound
depression. With the opt-in nested-basin mode that rises to 61% (control 28%),
and 70 of the 73 sinkholes that lay inside a larger basin are reported as their
own object. Nested basins are the detectors' default since 2026-11-18; a second
rule for a single pit under a bowl was measured, did not help, and is off. The figures, their limits and what they do not show are in
`docs/ACCESS_POINT_SCIENTIFIC_METHOD.md`, section 6.

What the maps say about `INAP-PR-000003` [COMPUTED]: its registered point is
inside the karst limit, on ground mapped 90% as chalk and marl; it is not in an
area of sinkholes 5–30 m deep; no mapped sinkhole deeper than 30 m lies in the
surveyed window, and the nearest is 2.6 km away. That agrees with the two
surveys, which found only shallow basins there. Nothing was attached to the
record.

## Export to the federation hub

Authorised by the repository owner on 2026-11-20. The hub (thehub-pr) runs this
repository's `export_canonical` command from `federation.json`, which now passes
`--access-point-registries registry/access_points` to
`scripts/federation_export.py`. The lane
(`spiderweb/access_points/hub_export.py`) reads the two committed registry
documents, refusing one that does not match its content hash, and adds rows to
the existing `sources`, `entities` and `relationships` streams. No stream and
no hub schema or hub code changes. This repository's own producer schema
(`schemas/federation_entity.schema.json`) gains the three new entity types and an
optional `attributes` object; the hub's schemas already accept both.

The hub runs that command with only its own packages installed: the hub and
`prii-export-utils`, not numpy, scipy, shapely or xarray. The lane must import
without them. `gebco` and `spiderweb.subsurface` therefore load their raster and
geometry modules on first use, and `tests/test_federation_export_hub_env.py` runs
the `export_canonical` command with every base dependency the hub does not install
blocked.

| What | How it is exported |
|---|---|
| Records with status CANDIDATE, UNDER_REVIEW or VERIFIED | One entity each: `inland_access_point` or `offshore_access_point`, with the feature id, class, status, tier per evidence dimension, ladder rung and the registry document's content hash as attributes. Today: 4 inland and 1 off-shore, all CANDIDATE |
| Identity | `identity_state CANDIDATE`, `identity_scope PRODUCER_LOCAL` on every record: the hub's correlation can never read a record as the same thing as another producer's |
| Class | `epistemic_class INTERPRETIVE`: a record is the registry's interpretation of its sources |
| Position | A `location` only where the record's own observation states a point, as a `REPRESENTATIVE_POINT`. Where the source never declared its coordinate system the method says `LEGACY_REGISTRY_POINT_CRS_ASSUMED` (all five today) |
| Confidence | Required by the hub's schema: 0.3 for CANDIDATE, 0.5 UNDER_REVIEW, 0.9 VERIFIED. An ordering by status, not a probability |
| The registries themselves | One `sources` row and one `access_point_registry` entity per registry; each record links to it with `reported_by` |
| Not exported | PROVISIONAL_DISCOVERY seeds (5 today: no evidence, no coordinates), REJECTED and SUPERSEDED records, survey detections, relationships between records |

The package built with the lane from `exports/real` in production mode passed
the hub's own `validate-package` (hub `origin/main` at 95c6c99) as VALID, with
0 synthetic rows, and the extended command passes the hub's command allow-list.
Nothing reaches the hub until this branch is merged and the hub next runs the
command.

## What this change deliberately does not do

| Not done | Why |
|---|---|
| Register a vector-tile source | The tile publication contract pins the source set; records are served as GeoJSON |
| Add a write or review API | The backend has no authentication |
| Download survey products in bulk | A product is fetched only by its exact address, under a separate grant with a byte ceiling; two elevation tiles and two seabed survey files have been fetched that way |
| Export detections, provisional seeds or relationships to the hub | Only registry records that are candidates or better are exported, each as a candidate identity (see "Export to the federation hub") |
| Correlate records across producers | That is the hub's role; other producers' records are read as context only |
| Change production | Nothing was deployed and no data store was written |

## Impact on consumers

| Consumer | Impact | Reason |
|---|---|---|
| Frontend client | Additive | New panel; existing calls unchanged |
| Desktop launcher | Additive | New routes resolve ahead of the page catch-all (tested) |
| Production app | Additive | Same application object; no new dependency |
| Federation hub | Additive | Candidate access-point records arrive as new entity types in the existing canonical streams once the export command carries the lane; no schema or ingest change (see "Export to the federation hub") |
| Sibling producers | None | No shared contract, schema or identifier rule changed |
| Code using the marine evidence gates | Stricter | A placeholder datum no longer counts as a stated datum; see the scientific method document |

## Security and rollback

The API is read-only, bounds every parameter, never builds a file path from
input, and verifies a registry document before answering from it. Metadata
discovery is denied by default and bounded when granted, per target and per
run; it sends a generic user agent and records no cookie or server header.
Fetching a product needs a separate grant that bounds files and bytes, checks
the size before reading, follows no redirect and accepts only listed hosts.

The change is additive. To roll back, revert the branch commits. No database,
external service or sibling repository was modified.

## Module map

| Module | Purpose |
|---|---|
| `namespaces.py` | Names, identifiers, collision rules |
| `vocabulary.py` | Controlled vocabularies (existing ones imported, not copied) |
| `models.py` | Record types and their validation |
| `rules.py` | Tier lowering, the ladder, promotion blockers |
| `registry.py` | The two registries and their documents |
| `identity.py`, `relationships.py` | Correspondence, typed links, paths |
| `vertical.py`, `raster.py`, `detection.py`, `controls.py` | Datum contract, shared surface processing, candidate discovery, synthetic controls |
| `transects.py`, `coastal.py` | Cross-sections; coastline versions |
| `acquisition.py`, `monitoring.py` | Metadata discovery; source change detection |
| `discovery.py` | Planned, bounded discovery runs over declared search areas; the sealed source catalogue; offline replay |
| `products.py` | Fetching a named product inside a byte ceiling; the elevation product catalogue |
| `survey.py`, `survey_run.py` | Reading a real gridded product, binding its stated datum, detection, two-survey replication; the declared, reproducible run |
| `replication.py` | A declared search for an independent second survey: footprints, independence of cruises, what NCEI holds, a candidate product's actual coverage |
| `bathymetry_run.py` | The declared, reproducible run over one gridded seabed survey: no target record, the product's own per-cell uncertainty, and what the survey cannot show; a run may read the file's finer grids at a stated resolution and is compared with an earlier run |
| `reference.py`, `validation.py` | Published reference maps held by hash and read with a bound CRS; the comparison of the detector with a published sinkhole map |
| `federation_context.py` | Read-only context from other producers' packages |
| `seeding.py`, `service.py` | Deterministic registry build; read-only queries |

Vocabularies reused rather than redefined: evidence tiers, the six spatial
states and certification states from `spiderweb/subsurface/evidence.py`; the
non-promotion bases and cardinalities from
`spiderweb/subsurface/svt_contract.py`; sensor, product-stage and coverage
vocabularies and the vertical reference from `gebco/marine_evidence.py`; the
identity default, distance and hashing from `federation/spatial_core.py`; and
the relation verbs from `federation/spatial_relations.py`.
