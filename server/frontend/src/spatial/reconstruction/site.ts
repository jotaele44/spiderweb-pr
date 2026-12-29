import { z } from "zod";

import type { ReconstructionCamera } from "../runtime/reconstructionScene";
import { parseDateSpec, type DateSpec } from "./dates";
import { landProblems, landSchema, sliceSchema } from "./land";
import { MODELS } from "./models";

/**
 * A reconstruction site file: one site, its dated steps, its structures and the
 * sources behind each. The format is described in docs/RECONSTRUCTION_MODE.md.
 *
 * A file is accepted or refused whole. Dropping only the bad structure would
 * leave a scene that looks complete and is not.
 */
export type Certainty = "documented" | "inferred" | "planned";

const text = z.string().trim().min(1);
const lngLat = z.tuple([z.number().min(-180).max(180), z.number().min(-90).max(90)]);
const date = z.union([z.string(), z.strictObject({ from: z.string(), to: z.string(), label: text })])
  .transform((raw, ctx): DateSpec => {
    try {
      return parseDateSpec(raw);
    } catch (error) {
      ctx.addIssue({ code: "custom", message: error instanceof Error ? error.message : "bad date" });
      return z.NEVER;
    }
  });
const sourceIds = z.array(text).min(1, "needs at least one source");

const tone = z.enum(["stone", "concrete", "steel", "roof", "earth", "green", "water"]);

/** A footprint raised from baseM to topM. What a part is when it names no shape. */
const prismSchema = z.strictObject({
  shape: z.literal("prism"),
  tone,
  footprint: z.array(lngLat).min(3),
  baseM: z.number(),
  topM: z.number(),
}).refine((part) => part.topM > part.baseM, "topM must be above baseM");

/** A bowl cut from a sphere, open side up, without the areas in `gaps`. */
const dishSchema = z.strictObject({
  shape: z.literal("dish"),
  tone,
  center: lngLat,
  lowestM: z.number(),
  radiusM: z.number().positive(),
  curvatureRadiusM: z.number().positive(),
  gaps: z.array(z.array(lngLat).min(3)).default([]),
}).refine((part) => part.curvatureRadiusM >= part.radiusM, "curvatureRadiusM must not be smaller than radiusM");

/** Straight lines through [lon, lat, metres] points. */
const cableSchema = z.strictObject({
  shape: z.literal("cable"),
  tone,
  paths: z.array(z.array(z.tuple([...lngLat.def.items, z.number()])).min(2)).min(1),
});

/** A model from ./models, or only the parts of it named here. It brings its own position and colours. */
const modelSchema = z.strictObject({
  shape: z.literal("model"),
  model: text,
  parts: z.array(text).min(1).optional(),
});

const partSchema = z.preprocess(
  (raw) => (typeof raw === "object" && raw !== null && !("shape" in raw) ? { shape: "prism", ...raw } : raw),
  z.discriminatedUnion("shape", [prismSchema, dishSchema, cableSchema, modelSchema]),
);

/** Every [lon, lat] a part reaches, for the check against the site bounds. */
function partCorners(part: z.infer<typeof partSchema>): [number, number][] {
  if (part.shape === "prism") return part.footprint;
  if (part.shape === "cable") return part.paths.flat().map(([lng, lat]) => [lng, lat]);
  if (part.shape === "dish") return [part.center];
  const bounds = MODELS.get(part.model)?.bounds;
  return bounds ? [[bounds[0], bounds[1]], [bounds[2], bounds[3]]] : [];
}

/** Names in a model part that match nothing. */
function modelProblems(part: z.infer<typeof partSchema>): string[] {
  if (part.shape !== "model") return [];
  const model = MODELS.get(part.model);
  if (!model) return [`names unknown model "${part.model}"`];
  return (part.parts ?? [])
    .filter((id) => !model.parts.some((entry) => entry.id === id))
    .map((id) => `names unknown part "${id}" of model "${part.model}"`);
}

const stateSchema = z.strictObject({
  label: text,
  from: date,
  /** First day the state is gone. Left out while it still stands. */
  until: date.optional(),
  certainty: z.enum(["documented", "inferred", "planned"]),
  sources: sourceIds,
  parts: z.array(partSchema).min(1),
});

const siteSchema = z.strictObject({
  schema: z.literal("reconstruction_site_v1"),
  id: text,
  name: text,
  /** True for an invented site: it is then labelled as made up wherever it is shown. */
  synthetic: z.boolean(),
  bounds: z.tuple([z.number(), z.number(), z.number(), z.number()]),
  sources: z.array(z.strictObject({
    id: text,
    title: text,
    url: z.url({ protocol: /^https?$/ }).optional(),
  })).min(1),
  steps: z.array(z.strictObject({
    id: text,
    date,
    title: text,
    description: text,
    sources: sourceIds,
    camera: z.strictObject({
      target: lngLat,
      targetHeightM: z.number(),
      headingDegrees: z.number(),
      pitchDegrees: z.number().min(-90).max(-2),
      rangeM: z.number().min(20).max(20_000),
    }),
    /** Where the ground is cut open on this step. Only for a site with land. */
    slice: sliceSchema.optional(),
    /** A height to point out: a measuring line in the scene and a figure in the caption. */
    measure: z.strictObject({ label: text, at: lngLat, fromM: z.number(), toM: z.number() })
      .refine((measure) => measure.toM > measure.fromM, "toM must be above fromM")
      .optional(),
  })).min(1),
  structures: z.array(z.strictObject({ id: text, name: text, states: z.array(stateSchema).min(1) })).min(1),
  /** NOAA flights (ids from configs/eri_imagery_sources.yaml) to drape from a date on. */
  ground: z.array(z.strictObject({ from: date, dataset: text })).default([]),
  /** Real terrain and the rock below it. Heights in the file are then altitudes. */
  land: landSchema.optional(),
});

export type ReconstructionSite = z.infer<typeof siteSchema>;
export type ReconstructionStep = ReconstructionSite["steps"][number] & { camera: ReconstructionCamera };
export type ReconstructionStructure = ReconstructionSite["structures"][number];
export type StructureState = ReconstructionStructure["states"][number];
export type StructurePart = StructureState["parts"][number];
export type Tone = z.infer<typeof tone>;
export type DishPart = Extract<StructurePart, { shape: "dish" }>;

function repeated(ids: string[]): string | undefined {
  return ids.find((id, index) => ids.indexOf(id) !== index);
}

/** What the field-by-field schema cannot see: references, order and overlap. */
function crossChecks(site: ReconstructionSite): string[] {
  const problems: string[] = [];
  const [west, south, east, north] = site.bounds;
  if (west >= east || south >= north) problems.push("bounds must be [west, south, east, north]");

  for (const [kind, ids] of [
    ["source", site.sources.map((s) => s.id)],
    ["step", site.steps.map((s) => s.id)],
    ["structure", site.structures.map((s) => s.id)],
  ] as const) {
    const id = repeated(ids);
    if (id) problems.push(`${kind} id "${id}" is used twice`);
  }

  const known = new Set(site.sources.map((s) => s.id));
  const checkSources = (owner: string, ids: string[]) => {
    for (const id of ids) if (!known.has(id)) problems.push(`${owner} names unknown source "${id}"`);
  };

  site.steps.forEach((step, index) => {
    checkSources(`step "${step.id}"`, step.sources);
    if (index > 0 && step.date.earliest <= site.steps[index - 1].date.earliest) {
      problems.push(`step "${step.id}" must start after the step before it`);
    }
  });

  if (site.land) {
    problems.push(...landProblems(site.land));
    if (site.ground.length > 0) problems.push("a site with land cannot also drape aerial photos");
    for (const layer of site.land.layers) checkSources(`layer "${layer.id}"`, layer.sources);
    checkSources("land", site.land.sources);
  } else if (site.steps.some((step) => step.slice)) problems.push("a step has a slice but the site has no land");

  const end = site.steps[site.steps.length - 1].date.latest;
  for (const structure of site.structures) {
    for (const state of structure.states) {
      const owner = `structure "${structure.id}", "${state.label}"`;
      checkSources(owner, state.sources);
      problems.push(...state.parts.flatMap(modelProblems).map((problem) => `${owner} ${problem}`));
      if (state.until && state.until.earliest <= state.from.earliest) problems.push(`${owner} ends before it starts`);
      if (state.from.earliest > end) problems.push(`${owner} starts after the last step, so it would never show`);
      const outside = state.parts.some((part) =>
        partCorners(part).some(([lng, lat]) => lng < west || lng > east || lat < south || lat > north));
      if (outside) problems.push(`${owner} reaches outside the site bounds`);
    }
    // A plan may be drawn over what stands; two built states at once may not.
    const built = structure.states
      .filter((state) => state.certainty !== "planned")
      .sort((a, b) => a.from.earliest - b.from.earliest);
    built.slice(1).forEach((state, index) => {
      const before = built[index];
      if (!before.until || before.until.earliest > state.from.earliest) {
        problems.push(`structure "${structure.id}": "${before.label}" and "${state.label}" overlap`);
      }
    });
  }
  return problems;
}

/** Validate a site file. Throws an Error whose message lists every problem found. */
export function parseSite(raw: unknown): ReconstructionSite {
  const result = siteSchema.safeParse(raw);
  if (!result.success) {
    throw new Error(result.error.issues
      .map((issue) => `${issue.path.map(String).join(".") || "file"}: ${issue.message}`)
      .join("; "));
  }
  const problems = crossChecks(result.data);
  if (problems.length > 0) throw new Error(problems.join("; "));
  return result.data;
}

export interface SiteCatalog {
  sites: ReconstructionSite[];
  /** Files that were refused, and why. Shown in the panel, never swallowed. */
  refused: { file: string; reason: string }[];
}

export function loadSites(files: Record<string, unknown>): SiteCatalog {
  const catalog: SiteCatalog = { sites: [], refused: [] };
  for (const [path, raw] of Object.entries(files)) {
    const file = path.split("/").pop() ?? path;
    try {
      const site = parseSite(raw);
      if (catalog.sites.some((other) => other.id === site.id)) throw new Error(`site id "${site.id}" is already in use`);
      catalog.sites.push(site);
    } catch (error) {
      catalog.refused.push({ file, reason: error instanceof Error ? error.message : String(error) });
    }
  }
  return catalog;
}

/** Every site file bundled with the app: drop a JSON file in ./sites to add one. */
export const SITE_CATALOG: SiteCatalog = loadSites(
  import.meta.glob("./sites/*.json", { eager: true, import: "default" }),
);
