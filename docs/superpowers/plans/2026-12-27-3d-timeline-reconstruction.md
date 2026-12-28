# 3D Timeline Reconstruction Implementation Plan

**Goal:** Add a Reconstruction tool to the Spatial 3D view, with one made-up demo site.

**Architecture:** Pure site/timeline logic turns a validated site file and one or two
dates into runtime-neutral volumes. `CesiumRegionalRuntime` draws them through a
separate layer class. A React hook owns the state; a panel and a map overlay show it.

**Tech stack:** existing only: React, Cesium 1.148, zod, vitest.

**Spec:** `docs/superpowers/specs/2026-12-27-3d-timeline-reconstruction-design.md`

## Global constraints
- No new dependency. New code under `server/frontend/src/spatial/reconstruction/`,
  except the Cesium layer in `spatial/runtime/`.
- On-screen text: "Digital reconstruction, geometry approximate"; the demo also shows
  "Made-up demo, not a real place".
- 2D behaviour and the 3D view with the tool closed do not change.

## Review focus (each pinned by a test in the named task)
1. Google tiles finish loading after the tool opens: they stay hidden (task 2).
2. Falling back to the grid while the tool is open: closing still restores (task 2).
3. An unsourced structure or a misspelled field: file refused with a reason (task 1).
4. Dates a day off in time zones west of UTC: all date maths is UTC (task 1).
5. Reduced-motion preference: the camera jumps instead of flying (task 3).

## Tasks
- [ ] **1. Site file and timeline logic**: `dates.ts` (`parseDateSpec`, `formatDay`),
  `site.ts` (`parseSite`, `loadSites`), `timeline.ts` (`statesAt`, `activeStepIndex`,
  `sceneFor`), `sites/demo-plaza.json`, tests.
- [ ] **2. Cesium layer**: `reconstructionScene.ts` (types), `cesiumReconstruction.ts`
  (`ReconstructionLayer`), optional `setReconstruction`, `setReconstructionSplit` and
  `flyToReconstruction` on `SpatialRuntime`, tests.
- [ ] **3. Tool**: `useReconstruction.ts`, `ReconstructionPanel.tsx`,
  `ReconstructionOverlay.tsx`, wiring in `SpatialIntelligence.tsx`, styles, tests.
- [ ] **4. Real-browser check and docs**: screenshots of playback, swipe and planned
  overlay; `docs/RECONSTRUCTION_MODE.md`, `docs/GUI_AUDIT.md`, `CHANGELOG.md`;
  lint, typecheck, full tests, build, docs-sync.
