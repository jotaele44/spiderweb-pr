import type { SceneLine, SceneMesh, SceneSide, SceneVolume } from "../runtime/reconstructionScene";
import { clipLine, clipPolygon, dishMesh } from "./shapes";
import type {
  Certainty,
  ReconstructionSite,
  ReconstructionStep,
  ReconstructionStructure,
  StructurePart,
  StructureState,
} from "./site";

export interface VisibleState {
  structure: ReconstructionStructure;
  state: StructureState;
  /** The day falls inside a vague start or end date, so this state may not have applied yet, or still. */
  timingUncertain: boolean;
}

/** First and last day of the site's timeline. */
export function siteRange(site: ReconstructionSite): { start: number; end: number } {
  return { start: site.steps[0].date.earliest, end: site.steps[site.steps.length - 1].date.latest };
}

/** The latest step that has begun by `day`; the first step before any has. */
export function activeStepIndex(site: ReconstructionSite, day: number): number {
  let index = 0;
  site.steps.forEach((step, i) => {
    if (step.date.earliest <= day) index = i;
  });
  return index;
}

/**
 * What stands on `day`. A vague date takes effect on its earliest day, and is
 * reported as uncertain until its latest.
 */
export function statesAt(site: ReconstructionSite, day: number): VisibleState[] {
  return site.structures.flatMap((structure) =>
    structure.states
      .filter((state) => state.from.earliest <= day && (!state.until || day < state.until.earliest))
      .map((state) => {
        const starting = day < state.from.latest;
        // The state this one replaced may have ended on a vague date too.
        const replacing = structure.states.some((other) =>
          other !== state && other.until !== undefined
          && other.certainty !== "planned" && state.certainty !== "planned"
          && other.until.earliest <= day && day < other.until.latest);
        return { structure, state, timingUncertain: starting || replacing };
      }));
}

const TONES: Record<StructurePart["tone"], string> = {
  stone: "#e4dccb",
  concrete: "#aeb4b8",
  steel: "#6f7f8c",
  roof: "#a8674a",
  earth: "#8d7452",
  green: "#5d8f58",
  water: "#4b86ab",
};
const EDGE = "#26313a";

/** Only documented structures get the realistic tones: the others must not pass for a record. */
export const CERTAINTY_STYLE: Record<Exclude<Certainty, "documented">, { fill: string; edge: string; opacity: number }> = {
  inferred: { fill: "#e0a93b", edge: "#ffd37a", opacity: 0.6 },
  planned: { fill: "#6fb1ff", edge: "#d3e7ff", opacity: 0.4 },
};

export const PAD_ID = "ground-pad";

const CABLE_WIDTH_PX = 1.5;

export interface SceneShapes { volumes: SceneVolume[]; meshes: SceneMesh[]; lines: SceneLine[] }

/** Adds the states to the scene, without what lies outside `kept`. */
function draw(visible: VisibleState[], side: SceneSide, kept: ReconstructionSite["bounds"], into: SceneShapes): void {
  for (const { structure, state } of visible) {
    state.parts.forEach((part, index) => {
      const id = `${structure.id}/${structure.states.indexOf(state)}/${index}`;
      const style = state.certainty === "documented"
        ? { fill: TONES[part.tone], edge: EDGE, opacity: 1 }
        : CERTAINTY_STYLE[state.certainty];
      if (part.shape === "prism") {
        const ring = clipPolygon(part.footprint, kept);
        if (ring.length >= 3) into.volumes.push({ id, ring, baseM: part.baseM, topM: part.topM, side, ...style });
      } else if (part.shape === "dish") {
        const mesh = dishMesh(part, kept);
        const { fill, opacity } = style;
        if (mesh.indices.length > 0) into.meshes.push({ id, key: `${id}/${kept.join()}`, ...mesh, fill, opacity, side });
      } else {
        part.paths.flatMap((path) => clipLine(path, kept)).forEach((points, line) => {
          into.lines.push({ id: `${id}/${line}`, points, color: style.fill, widthPx: CABLE_WIDTH_PX, side });
        });
      }
    });
  }
}

/** The flat base under a site, for the sides that have no aerial photo. */
export function groundPad(site: ReconstructionSite, side: SceneSide): SceneVolume {
  const [west, south, east, north] = site.bounds;
  return {
    id: PAD_ID,
    ring: [[west, south], [east, south], [east, north], [west, north]],
    baseM: -1,
    topM: 0,
    fill: "#55646b",
    edge: "#8fa3ad",
    opacity: 1,
    side,
  };
}

/**
 * The structures to draw. With `compareDay` (left of the divider) and `day`
 * (right), a state standing on both is drawn once across the whole view.
 */
export function sceneShapes(
  site: ReconstructionSite,
  day: number,
  compareDay: number | null,
  kept: ReconstructionSite["bounds"] = site.bounds,
): SceneShapes {
  const shapes: SceneShapes = { volumes: [], meshes: [], lines: [] };
  const right = statesAt(site, day);
  if (compareDay === null) {
    draw(right, "both", kept, shapes);
    return shapes;
  }
  const left = statesAt(site, compareDay);
  const has = (list: VisibleState[], entry: VisibleState) => list.some((other) => other.state === entry.state);
  draw(right.filter((entry) => has(left, entry)), "both", kept, shapes);
  draw(left.filter((entry) => !has(right, entry)), "left", kept, shapes);
  draw(right.filter((entry) => !has(left, entry)), "right", kept, shapes);
  return shapes;
}

const MEASURE_COLOR = "#7fd3dc";
const MEASURE_TICK_DEGREES = 0.0001;

/** The measuring line of a step: upright, with a tick at each end and each quarter. */
export function measureLines(step: ReconstructionStep): SceneLine[] {
  if (!step.measure) return [];
  const { at: [lng, lat], fromM, toM } = step.measure;
  const line = (part: string, points: SceneLine["points"]): SceneLine =>
    ({ id: `measure/${step.id}/${part}`, points, color: MEASURE_COLOR, widthPx: 3, side: "both" });
  return [
    line("line", [[lng, lat, fromM], [lng, lat, toM]]),
    ...[0, 0.25, 0.5, 0.75, 1].map((share) => {
      const height = fromM + share * (toM - fromM);
      const reach = MEASURE_TICK_DEGREES * (share === 0 || share === 1 ? 1 : 0.4);
      return line(`tick-${share}`, [[lng - reach, lat, height], [lng + reach, lat, height]]);
    }),
  ];
}

/** Id of the NOAA flight to drape on `day`, or null for the plain base. */
export function groundAt(site: ReconstructionSite, day: number): string | null {
  return site.ground
    .filter((entry) => entry.from.earliest <= day)
    .sort((a, b) => b.from.earliest - a.from.earliest)[0]?.dataset ?? null;
}
