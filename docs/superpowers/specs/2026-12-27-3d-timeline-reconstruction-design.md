# 3D timeline reconstruction: short design

Status: approved in conversation, 2026-12-27. First site: a made-up demo.

## Intent
Show how one site changed over time, in 3D, with the evidence for each step on
screen. The model is a news-style reconstruction video: fixed site, dated steps,
source credits, a before/after comparison and a "not yet built" overlay.

## Goals
- A Reconstruction tool in the Spatial 3D view: pick a site, play or drag the date;
  structures appear, change or disappear and the camera flies to each step.
- Every step shows its date, its sources and "geometry approximate". A vague date
  stays vague ("March to late April 2025").
- Documented, inferred and planned structures look different; planned is
  translucent blue. A structure with no source is rejected.
- Before/after swipe between any two dates.
- One file per site: structures, dates, sources. Shapes are footprints raised to a
  height; detailed models can replace them later.
- Ground: NOAA aerial photos where a site names one, otherwise a plain base.
- The demo is labelled as made up wherever it is shown.

## Non-goals
Crowds, demolition effects, interiors, video export, automatic modelling from photos,
hub export, a backend store. The look is a massing model, not a realistic rendering.

## Anti-goal
Making a guess look like a record: undated, unsourced or uncertain things must never
be drawn as if documented.

## Constraints
- The app is diagnostic (ADR 0001); a public version belongs in the hub.
- Google's 3D tiles show the present day and must not be mixed with another base map
  (`CesiumRegionalRuntime`). So all Google content is hidden while the tool is open.
  This is broader than the "hidden at the site" wording first discussed.

## Approaches
1. **One Cesium scene, split in the shader (picked).** Volumes and ground photos carry
   a side; one camera, one viewer. Cost: a small custom shader.
2. Two stacked viewers, as the 2D swipe does. Simple, but a second 3D engine on screen
   doubles the graphics load and the cameras must be kept in step.
3. Pre-rendered video or glTF per step. Best looking, but no free date, no swipe, and
   every site needs a modeller.

## Builder's calls
- Site files are bundled with the frontend and checked with zod. A bad file is refused
  whole, with the reason shown in the panel; it is never partly drawn.
- A structure shows from the earliest day its date allows and is listed as "timing
  uncertain" until the latest.
- The demo sits in open sea south of Puerto Rico, on nobody's property.
- Swipe: the main date is on the right, the comparison date on the left.
