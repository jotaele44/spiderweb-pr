# Site Imagery Timeline Contract

Status: **Implemented offline, on synthetic fixtures. Live pixel acquisition is a
fail-closed stub. A separate, metadata-only scene inventory can read the Microsoft
Planetary Computer STAC catalog anonymously; it fetches no pixel. Every output is
provisional.**
Date: 2026-12-11 (scene inventory added; timeline 2026-11-11; first written 2026-11-05 as
a proposal)

## Purpose

Define how spiderweb-pr builds a dated satellite-scene timeline for sites that another
producer registers (first case: Puerto Rico solid-waste sites, a registry proposed for
aguayluz-pr in its ADR-0004), and how that timeline reaches the hub for visual review.

spiderweb-pr owns the imagery observations. It does **not** own the site registry, site
identity, or any claim about why a site changed.

## Status and precedence

**Interim path.** Hub ADR 0006 (Accepted, 2026-07-29) moves satellite-provider network
access, credentials and the imagery cache into thehub-pr. That ADR names thehub-pr and
skywatcher-pr, not this repository, and the hub has contracts for it but no acquisition
runtime yet. Until that runtime ships, acquisition here is repo-internal. Every adapter
that fetches pixels from a provider lives behind one seam,
`spiderweb/site_timeline/adapters.py`, so replacing it with hub-brokered artifacts later
changes one module (the metadata-only catalog reader, `catalog_stac.py`, is replaced or
retired with it). Trigger to revisit: the hub acquisition runtime ships.

The scene inventory (see "Scene inventory" below) is interim in the same way, and is
narrower: it reads only the public catalog's search endpoint, anonymously, and gets no
pixel, asset link, signature or credential. The hub's acquisition runtime was checked
against thehub-pr `9092f70` (2026-12-05) and holds contracts only, so the inventory does
not replace or pre-empt it. When the runtime ships, the reader is the module to move or
retire.

**Precedence (this repository's position, pending hub confirmation).** Hub rules take
priority where an activity crosses a repository boundary or yields a federation-level
claim: cross-producer identity equivalence, correlation, aggregation, certification and
promotion of evidence, frozen shared contracts, and the supported viewer. Producer rules
take priority for repo-internal activity: a producer's own records, pipelines and internal
schemas. An activity is cross-repo if its output leaves the repo, it depends on another
repo's records, or it asserts equivalence or correlation between records of two repos.
Where an Accepted hub ADR expressly reaches repo-internal activity, that ADR governs for
the repository it names. The wording matches aguayluz-pr ADR-0004; a producer repository
cannot bind the hub, so it stays a position until the hub confirms it.

## Implementation

| Part | Role |
|---|---|
| `spiderweb/site_timeline/models.py` | Frozen records (`Site`, `SceneRecord`, `EpochRecord`, `TemporalObservation`, `TemporalScore`), enums, guardrail names, confidence ceilings. |
| `spiderweb/site_timeline/epoch.py` | Epoch classification of a before and after pair. |
| `spiderweb/site_timeline/score.py` | Temporal change score (a port of the SATIM scorer) and the resolution rule. |
| `spiderweb/site_timeline/series.py` | Admission to a series, the exclusion ledger, comparison pairs. |
| `spiderweb/site_timeline/adapters.py` | The single acquisition seam for pixels: a synthetic adapter and a fail-closed live stub. |
| `spiderweb/site_timeline/metrics.py` | Change metrics: a fixture metric and the first-pass pixel difference. |
| `spiderweb/site_timeline/records.py` | The three separate output objects and their deterministic ids. |
| `spiderweb/site_timeline/timeline.py` | Orchestration, the document, and `validate_document`. |
| `spiderweb/site_timeline/fixtures.py` | Loading of site lists and synthetic scene fixtures. |
| `scripts/build_site_imagery_timeline.py` | Offline command that builds a timeline document. |
| `spiderweb/site_timeline/inventory.py` | Pure builder and validator of the scene inventory document (`spiderweb.site_scene_inventory.v1`). No network, clock, environment or image access. |
| `spiderweb/site_timeline/catalog_stac.py` | The only module that can reach a network: an anonymous, metadata-only reader of the Planetary Computer STAC search endpoint. Imported only by the inventory command. |
| `scripts/build_scene_inventory.py` | Command that builds an inventory from recorded catalog exchanges (`--catalog-fixture`) or, only when asked, live (`--live`). |
| `configs/site_lists/vertedero_lmop_2024-09_sites.json` | The nine Puerto Rico landfill sites the first inventory covers, with provenance in the file beside it. |
| `scripts/federation_export.py` | The export lane, behind `--site-imagery-timeline`. |

The timeline modules import no HTTP client, imaging library or provider at import time,
read no environment variable, and write no file. `tests/test_site_timeline_core.py` pins
all three. The one module in the package that can reach a network is `catalog_stac.py`:
it imports its HTTP client only inside its default transport function (it loads
`urllib.parse`, which handles strings only, at the top), no other module of the package
imports it, and only `scripts/build_scene_inventory.py` does. `tests/test_site_scene_inventory.py`
pins that, and also that the module's own code reads no environment variable and holds no
credential. The standard library's opener does honour the proxy and CA settings of the
environment it runs in, which a sandboxed network needs; the module neither sets nor
reads them.

## Inputs

A frozen site list, supplied as data. No code is imported from another repository.

| Field | Meaning |
|---|---|
| `external_site_id` | Opaque id minted by the registering producer. Never parsed or interpreted here. |
| `producer_entity_id` | The registering producer's hub entity id (`ent_` plus 32 hex). Carried as data and never derived here. It travels in the exported rows' `attributes`. |
| `name` | Display name. |
| `lat`, `lon` | WGS84 point. Polygons are not supported yet. |
| `geometry_precision_decimals` | Stated coordinate precision. Missing, or 3 or fewer, means a coarse seed. |
| `authority` | Optional label of the registering authority. |

Unknown keys and duplicate site ids are rejected. A coarse seed (roughly 100 m to 1 km of
coordinate uncertainty) gets a wide chip (about 2 km half-width) and a confidence ceiling
of 0.3. A precise point gets a tight chip (about 0.5 km half-width) and a ceiling of 0.6.
Both sizes and both ceilings are uncalibrated heuristics.

Proximity, name similarity and coordinates never establish that two records are the same
site. Equivalence is adjudicated by the hub. A pin in `configs/pin_registry.yaml` is a
discovery seed, not a site record.

## Admission to a timeline series

Only scenes with a provider-stated acquisition time (`acquired_at`, required by
`docs/contracts/SATELLITE_SOURCE_MANIFEST.md`) enter a series. Every scene a run considers
is either admitted or excluded with a reason, and the ledger must close:
`considered = admitted + excluded`.

| Exclusion reason | Meaning |
|---|---|
| `UNDATED_BASEMAP_CAPTURE` | A capture kind other than a provider scene, such as a consumer-map screenshot. Epoch unknown; never part of a series or a change claim. |
| `UNDATED` | No parseable acquisition time. |
| `UNKNOWN_PROVIDER` | No provider, so the epoch cannot be classed. |
| `DUPLICATE_SCENE_ID` | A scene id already admitted. |
| `SITE_OUTSIDE_SCENE_BBOX` | The scene does not cover the site point. |
| `CLOUD_COVER_UNKNOWN` | Unknown cloud cover is never treated as clear. |
| `CLOUD_COVER_ABOVE_CUTOFF` | Above the cutoff, which is inclusive, defaults to 20 percent and is configurable. It is a tunable heuristic, not a measured threshold. |

The exclusions matter because `imagery/manifest.py` stamps the current time on a missing
acquisition date and reports an unknown cloud cover as 0.0. A capture that reached it
unfiltered would acquire a false date and a false clear sky.

## Scene inventory (metadata only)

The timeline needs pixels: every admitted scene is fetched and checked against its pixel
hash (`SceneRecord.content_sha256`) before a change is scored, and live pixel acquisition
is a fail-closed stub. A catalog search cannot feed that honestly, so it does not. It
produces a different document, `spiderweb.site_scene_inventory.v1`, that records what is
verifiable without pixels: **which dated scenes a catalog lists for a site's chip, per
collection and year**, under the timeline's own admission rule (the same
`exclusion_reason` function), with a ledger that closes: `considered = admitted +
excluded`.

- Collections: `sentinel-2-l2a`, `landsat-c2-l2` and `naip`. A catalog item has no
  `eo:cloud_cover` for NAIP, so the unchanged rule excludes it as `CLOUD_COVER_UNKNOWN`.
  The reader reports a figure that is not a finite number from 0 to 100 as unknown too,
  and a scene built with such a figure is refused, so it is never read as clear sky. No
  special case is made: whether aerial imagery with no cloud figure should count is an
  open decision (open item 8).
- The document counts catalog **items** and distinct UTC acquisition **dates** separately,
  because the catalog can list one date twice (an original and a reprocessed item).
- It carries no `content_sha256`, asset link, signature or credential. `validate_inventory`
  rejects a document that holds, at any depth, a key of that kind (`assets`, `href`,
  `url`, `signature`, `token`, `secret`, `password` and the like) or a string value that
  looks like a URL or a signed query (`://`, `sig=`, `sv=`, `token=` and the like), and
  accepts only a plain https `catalog.endpoint` with no user, query or fragment. That is a
  check of names and shapes, not proof that no secret is present; the reader never asks
  for an asset link or a credential. `pixels_fetched` is always false, and eight `limits`
  statements travel in every document, among them that a catalog listing is not evidence
  of waste receipt, operation or closure.
- The validator checks the document's own consistency: the ledger, the per-year counts and
  the best-clear scene are recomputed from the scene rows (counts compare as JSON, so
  `true` or `1.0` is not the integer 1), and the form of each row. It cannot tell that
  rows were dropped consistently, that a scene exists, or that a `record_sha256` matches
  the catalog item, and it does not check that a row lies inside the window. Duplicate
  scene ids are settled on a fixed order (id, time, digest), so the same scenes give the
  same document in whatever order the catalog returned them.
- The reader sends anonymous POST searches to `planetarycomputer.microsoft.com` over
  https only, to the search path only. It follows a `next` link only when it names that
  host and path, so a link cannot lead to another endpoint of the host. It caps pages,
  items and response bytes, allows 30 s per socket operation and 15 minutes per site and
  collection (checked between pages, so one response from a very slow server can still
  take longer), pauses between pages, and fails closed: any failure, including a
  malformed number, a timestamp `datetime` cannot hold, a dropped connection or nested
  JSON, raises `AcquisitionUnavailable` and no partial result is reported. An item whose
  bbox is not four numbers, or crosses the antimeridian, fails the search; the nine
  Puerto Rico sites are far from both cases. It writes nothing; the command writes only
  with `--out`.
- The window is whole UTC days, both ends inclusive, searched to `23:59:59Z` on the last
  day; the document records the days searched, whatever form `--start` and `--end` took.
- Offline is the default for tests. `--catalog-fixture` replays a recorded exchange
  (`tests/fixtures/site_timeline/catalog_recording_2022-10.json`, a trimmed real
  recording of one month for two sites); `--live` must be named and needs network access.

## Epoch classes

| Class | Definition | Disposition |
|---|---|---|
| `same_epoch` | Same provider and the same acquisition date | Render consistency only: no change claim, no score. |
| `near_epoch` | Same provider, under 30 days apart | Scored, and always flagged for review. |
| `cross_epoch` | A different provider, or 30 or more days apart | Valid comparison. |
| `unknown_epoch` | A date or provider is missing, or the capture is not a provider scene | No change claim, no score. Never promoted. |

These follow skywatcher-pr's SATIM mixed-epoch validation spec and are re-implemented
here, not imported, because this repository forbids cross-repo imports. The 30-day
`near_epoch` window is this repository's own uncalibrated heuristic, not taken from the
spec. The existing score-delta tool in `earthgpt/temporal_epoch_compare.py` is not
extended: it compares scores between pipeline snapshots and carries no epoch provenance.

A series produces consecutive pairs and, with three or more scenes, a baseline-to-latest
pair.

## Change claims

Allowed: **visible change between two dated epochs**, nothing more.

- Temporal classes: `STABLE`, `PROBABLE_CHANGE`, `CONFIRMED_VISIBLE_CHANGE`,
  `ARTIFACT_DRIVEN_CHANGE`, `INSUFFICIENT_EPOCH_ALIGNMENT`. `STABLE` means only that the
  score fell below the thresholds. It never asserts absence of change.
- Only coarse change classes (`EXPANSION`, `CONTRACTION`, `SURFACE_COVER_CHANGE`) are
  allowed when the imagery is coarser than 5 m or unknown, **or when the site geometry is
  coarse**. Finer classes are dropped and the drop is recorded as a review reason.
  Sentinel-2 at 10 m therefore supports no per-feature claim.
- The score is a port of the SATIM `score_temporal_change`. Its thresholds and weights
  are copied from the spec and are uncalibrated heuristics. The port is pinned to the
  original by 16 cases in `tests/test_site_timeline_score.py`; that shows the two agree,
  not that either is accurate.
- Score inputs are derived by stated heuristics: overlap is the share of the site chip
  covered by both scenes; registration is the lower scene `geometric_confidence`; scale is
  the finer resolution over the coarser (0.5 when unknown); view angle is 1.0 for the same
  platform and instrument and 0.7 otherwise, because view geometry is not measured;
  artifact confidence is the higher cloud cover as a fraction. Contradiction confidence is
  0.0 because no contradiction source is wired.
- The pixel-difference metric in `imagery/compare.py` is a first-pass, uncalibrated
  measurement, labelled so in the record (`calibrated: false`). It can only speak to
  `SURFACE_COVER_CHANGE`.
- Each change record's confidence is the adjusted change score capped at the site's
  ceiling. It is a bounded visible-change score, not a calibrated probability.

Forbidden: any causal inference (why a site changed), any statement about legality,
operator conduct or intent, any identity claim from proximity, and any change claim that
spans an unknown epoch. A pair that is artifact-driven or poorly aligned is classed as
such and flagged for review. Before and after provenance stay separate, and an original
epoch record is never rewritten: records are frozen. A change record's `result` holds a
closed set of keys, so cause, owner and purpose fields cannot appear.

## Outputs

Three separate objects per scene or comparison. They may reference one another and are
never collapsed into one mutable manifest (hub ADR 0006, object separation).

1. **Acquisition record** (`spiderweb.site_timeline.acquisition_record.v1`), carrying the
   facts of the hub's `acquisition_receipt.v1` contract: provider, requested and completed
   times, outcome, a SHA-256 request digest, artifact ids and classification. It is
   **not** a hub receipt and says so (`hub_receipt: false`): the hub schema requires an
   `audit_event_id` that only a hub acquisition runtime can issue. Synthetic records are
   classified `TEST_ONLY`.
2. **Source artifact reference** (`spiderweb.site_timeline.artifact_ref.v1`): the scene
   metadata and its content address, `sha256:` plus the pixel hash. No pixels and no path.
   Pixels are fetched in memory and never written by this package; a future live adapter's
   cache must be git-ignored. Provider licensing varies.
3. **Provisional change record**, conforming to the hub's `satim_provisional_signal.v1`
   contract: method, method version, parameters, result, confidence, `provisional: true`
   and a review status of `UNREVIEWED` or `NEEDS_REVIEW`. The hub schema allows no extra
   fields, so site, epoch and score context sit inside `result`. A pipeline never sets
   `APPROVED`.

Ids are deterministic digests of their inputs. A run reads no clock: the caller supplies
the timestamp.

The command line produces one JSON document (`spiderweb.site_imagery_timeline.v1`) that
carries the guardrails, the prohibited outputs, an interim-acquisition note and, per
site, the ledger, exclusions, epochs, acquisitions, artifacts and comparisons.
`validate_document` checks it and is the gate for both the command and the export. It does
not trust labels a document carries about itself:

- The epoch class of every comparison is recomputed from the scenes it references, so a
  same-date pair cannot keep a change claim and a near-epoch pair cannot skip review.
- The `synthetic` flag must agree across the document, its artifacts, its acquisition
  records and its change records, and an acquisition is classified `TEST_ONLY` exactly when
  it is synthetic. A flag cleared on some records but not others is rejected, so test data
  cannot reach a production export.
- The epoch records, acquisition records and each change record's before and after
  references must describe the artifacts they name, and scene ids are unique within a site.
  Artifact ids are content hashes, so two scenes with identical pixels share one; scenes are
  therefore identified by scene id.

### Hub rows

The hub receives rows in the `federation_source`, `federation_entity` and
`federation_observation` streams, following hub ADR 0008 and the PPP geometry lane in
`scripts/federation_export.py` (this repository already publishes geometry as observation
rows naming another producer's entity). The lane is omitted unless
`--site-imagery-timeline` names a document.

| Row | Content |
|---|---|
| Source | `satellite_imagery_timeline`, with lineage addressed to the document's SHA-256. |
| Entity | One spiderweb-owned `site_imagery_series` entity per site. Its id is derived from the producer entity id and **never equals it**: equivalence is the hub's call (hub ADR 0009). |
| Observation `satellite_scene` | One per admitted scene, observed at its acquisition time. |
| Observation `satellite_visible_change` | One per scored comparison. Same-epoch and unknown-epoch pairs make no claim and are not exported. |

Observations point at the series entity through `entity_id` and carry the registering
producer's id in `attributes.producer_entity_id`, the external site id, and the scene or
comparison context. Scene rows declare `CURATED`, change rows `COMPUTED`, and both a
representative point; no row declares an observation state, so absence is never asserted.
Row confidence is bounded by the site's ceiling. A scene observation's id includes the
scene id as well as the artifact id, so identical pixels in two scenes still yield two
observations. Rows carry `synthetic` from the document, and `--mode production` refuses synthetic rows. An invalid document fails the
export instead of being skipped. Hub schemas are frozen: no hub schema change is proposed.

## Operating rules

- No default writes. The command prints a summary and writes only with `--out`, and it
  does not replace an existing file without `--overwrite`.
- Provider credentials come from environment variables only. They are never committed,
  logged or echoed. The live stub reads none: it raises a typed error and fetches nothing.
  The catalog reader needs no credential, signs no asset, and its own code reads no
  environment variable.
- Tests run offline against `synthetic: true` fixtures. The manifest contract's fixture
  rule still applies: a `synthetic: false` record may not reference fixture, test or mock
  assets.
- Live acquisition, when wired, must pass each scene through the satellite source manifest
  and `readiness/satellite_ingest.py`. Offline, `tests/test_site_timeline_export.py`
  confirms that synthetic scenes produce manifests the ingest accepts.
- Nothing here is evidence of record. All output is provisional until the hub reviews it.

## Open items

1. Hub confirmation of the precedence position above.
2. Whether hub ADR 0006 applies to this repository's `imagery/` package.
3. Live pixel acquisition (Sentinel-2 or any other): needs credentials supplied through
   environment variables, and an adapter that is replaced when the hub acquisition runtime
   ships. The metadata-only inventory is not a substitute: it lists scenes and compares
   nothing.
4. The first real site list is `configs/site_lists/vertedero_lmop_2024-09_sites.json`,
   nine landfills registered by aguayluz-pr (ADR-0004, Proposed). Their
   `producer_entity_id` values are recomputed by the registry's own rule, and 6 of the 9
   equal rows in the hub aggregate at thehub-pr `9092f70`; Florida, Vega Baja and Isabela
   compute the same way but are absent from that snapshot (whether it is older or those
   rows were not exported is unverified). The timeline itself still runs only on
   synthetic sites.
5. Every threshold, weight and window is uncalibrated. Calibration needs real imagery and
   a labelled set.
6. No contradiction source is wired, so the first test case stays open: the registry
   records the Arroyo landfill as closed in 2019, while an undated screenshot suggests
   activity. Only dated imagery can discriminate.
7. Aerial-archive licensing for pre-2015 baselines is unverified.
8. NAIP items carry no cloud-cover figure, so the unchanged admission rule excludes every
   one. In the recorded exchange (October 2022, Arroyo and Florida) the catalog returned 4
   NAIP items per site: 3 fall outside the item's bounding box and the 1 that covers the
   point is excluded as `CLOUD_COVER_UNKNOWN`. Whether and how NAIP should count is a
   decision for the timeline's owner; the inventory does not make it.
