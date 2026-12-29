# Optimization strategy — spiderweb-pr (2026-12-28)

**Snapshot.** This is a dated audit, so it describes `main` as it stood on this day
(`debbe1a`). The status that stays current lives in
[`unfinished_implementation_ledger.v1.json`](unfinished_implementation_ledger.v1.json),
and that file is the single status authority. Where an older audit disagrees with the
ledger, the ledger wins. The older audits are [`../AUDIT.md`](../AUDIT.md),
[`MATURITY_AUDIT.md`](MATURITY_AUDIT.md), [`ROAD_TO_100.md`](ROAD_TO_100.md) and
[`BLOCKERS_AND_UNBLOCK_PLAN_2026-09-28.md`](BLOCKERS_AND_UNBLOCK_PLAN_2026-09-28.md).

## The desired outcome

The README's operating contract states it. Certification needs current regression,
source, geometry, rendered desktop and iPhone, and federation-consumer evidence, all with
frozen hashes and zero material in-scope residue. The ledger turns that into a weighted
score. This audit puts it at **71.2 / 100**, up from 70.9 on 2026-08-04.

## Where the repo stands

The capability is ahead of its own bookkeeping. The main risk is convergence, not missing
features: the status documents contradict each other, and the quality gates cover a
shrinking share of the code.

| Area | Desired | Measured 2026-12-28 | Gap |
|---|---|---|---|
| Regression suite | Green | Green. CI runs the core suite with coverage | None |
| Coverage gate | A ratchet on production code | The floor was 62 while the README badge said 64. The source set includes only `spiderweb.subsurface` of the 33.8k-LOC `spiderweb/` package, and leaves out `server/`, `tools/` and `scripts/` | The gate misses where most new code lands (SPW-014) |
| Style and type gate | Covers the codebase | ruff, black and mypy gate 13 of 810 tracked Python files. Repo-wide ruff reports 6,716 findings (1,870 in July); 6,111 are E501. 257 files are already ruff-clean but ungated | The debt keeps growing (SPW-015) |
| Bug-class lint | Every file | Was 5 live findings: an undefined name and redundant re-imports | Closed in this change |
| Frontend | One tested UI | `server/frontend` has gated lint, typecheck and vitest jobs. Dependencies are semver-pinned | The parity gate is missing (SPW-002) |
| Structure | Logic in the package | `scripts/` has 188 files and 36.1k LOC; 94 of them are referenced by no test | SPW-016 |
| CI surface | Gates with clear triggers | 49 workflows. 20 have no push, PR or schedule trigger | SPW-017 |
| Status docs | One authority | Two competing scores (56% and 70.9). The ledger was untouched since August. `AUDIT.md` called an intentional entrypoint a stub | Closed in this change |
| Open PRs | No stale queue | 10 open (22 in November). One is from October (#419) | See the triage below |

## What this change does

1. Makes the ledger the status authority. It is re-scored, every open item is tagged
   `agent`, `operator` or `maintainer_decision`, and the new findings are added
   (SPW-009..017).
2. Marks the older audits as superseded snapshots, and corrects the `production.py`
   "stub" claim.
3. Raises the coverage floor from 62 to 64, matching the README badge and the changelog.
4. Adds a repo-wide **bug-class** ruff gate in CI and `make lint-bugs`
   (`F821,F811,F822,F823,F632,F7,E9`). It also fixes the five findings that gate exposed.
5. Syncs the Makefile `LINT_PATHS` with CI by adding `federation/namespace.py`, and
   points `make validate-schemas` at `scripts/validate_schemas.py`, the command
   `federation.json` declares.

## Strategy, in order

1. **Keep the ledger true.** A PR that closes or opens tracked work edits the ledger in
   the same change. New dated audits link to the ledger instead of keeping a separate
   score.
2. **Keep the PR queue short.** Aim for no more than about five open drafts. Each stale
   PR gets merged, closed, or superseded with a link.
3. **Widen the gates as ratchets** (agent work, one PR each):
   - Add `spiderweb/` to the coverage source, with its floor set at the measured value
     (SPW-014).
   - Decide the line length once. Then apply `ruff --fix` (361 safe fixes) and gate every
     ruff-clean file, with a shrinking denylist in place of the allowlist (SPW-015).
4. **Structural work:**
   - typed base errors (SPW-003);
   - moving script logic into `spiderweb/` as tests are written for it (SPW-016);
   - one parameterised certification workflow (SPW-017);
   - the GUI-parity gate, then inert controls (SPW-002, SPW-012);
   - packaging certification (SPW-001).
5. **Items only the operator or maintainer can unblock.** These are tracked separately so
   they stop reading as engineering debt:
   - authoritative hydrology and infrastructure layers (SPW-008);
   - provider credentials and network runs (SPW-009);
   - SPDX policy (SPW-010);
   - schema renames coordinated with `thehub-pr` (SPW-011);
   - Ferrocarril evidence (SPW-013).

## Open-PR triage (recommendations only; nothing was merged or closed)

| PR | Opened | State | Recommendation |
|---|---|---|---|
| #570, #571, #572, #578, #579, #580 | Dec 26–28 | ready | Review and merge in dependency order. These are active work. |
| #583, #584, #585 | Dec 28 | draft | Keep. They are active, and #583 reconciles the others with `main`. |
| #419 USGS test exports | Oct 16 | ready | Re-run CI against current `main`. Merge if it is green; otherwise close it with a superseded-by note. |
