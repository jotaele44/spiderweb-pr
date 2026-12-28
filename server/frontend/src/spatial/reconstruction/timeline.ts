import type { SceneSide, SceneVolume } from "../runtime/reconstructionScene";
import type {
  Certainty,
  ReconstructionSite,
  ReconstructionStructure,
  StructurePart,
  StructureState,
} from "./site";

export interface VisibleState {
  structure: ReconstructionStructure;
  state: StructureState;
  /** The day falls inside a vague start or end date, so this state may not have applied yet, or still. */
  timingUncertain: boolean;
  timingLabels: string[];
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
        const replacing = structure.states.filter((other) =>
          other !== state && other.until !== undefined
          && other.certainty !== "planned" && state.certainty !== "planned"
          && other.until.earliest <= day && day < other.until.latest);
        const timingLabels = [...new Set([
          ...(starting ? [state.from.label] : []),
          ...replacing.map((other) => other.until!.label),
        ])];
        return { structure, state, timingUncertain: timingLabels.length > 0, timingLabels };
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

function volumes(visible: VisibleState[], side: SceneSide): SceneVolume[] {
  return visible.flatMap(({ structure, state }) =>
    state.parts.map((part, index) => {
      const style = state.certainty === "documented"
        ? { fill: TONES[part.tone], edge: EDGE, opacity: 1 }
        : CERTAINTY_STYLE[state.certainty];
      return {
        id: `${structure.id}/${structure.states.indexOf(state)}/${index}`,
        ring: part.footprint,
        baseM: part.baseM,
        topM: part.topM,
        side,
        ...style,
      };
    }));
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
export function sceneVolumes(site: ReconstructionSite, day: number, compareDay: number | null): SceneVolume[] {
  const right = statesAt(site, day);
  if (compareDay === null) return volumes(right, "both");
  const left = statesAt(site, compareDay);
  const has = (list: VisibleState[], entry: VisibleState) => list.some((other) => other.state === entry.state);
  return [
    ...volumes(right.filter((entry) => has(left, entry)), "both"),
    ...volumes(left.filter((entry) => !has(right, entry)), "left"),
    ...volumes(right.filter((entry) => !has(left, entry)), "right"),
  ];
}

/** Id of the NOAA flight to drape on `day`, or null for the plain base. */
export function groundAt(site: ReconstructionSite, day: number): string | null {
  return site.ground
    .filter((entry) => entry.from.earliest <= day)
    .sort((a, b) => b.from.earliest - a.from.earliest)[0]?.dataset ?? null;
}
