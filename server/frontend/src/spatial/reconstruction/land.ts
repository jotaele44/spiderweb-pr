import { z } from "zod";

/**
 * The ground of a site as a block: real terrain, and the rock layers below it
 * down to a floor. Every surface is a grid of altitudes over the site bounds,
 * row by row from the south, each row from the west.
 */
const text = z.string().trim().min(1);

const layerSchema = z.strictObject({
  id: text,
  name: text,
  rock: text,
  age: text,
  color: z.string().regex(/^#[0-9a-f]{6}$/i, "must be a colour like #a0b1c2"),
  /** "unknown": the evidence does not reach here. Drawn grey, never as a rock. */
  certainty: z.enum(["documented", "inferred", "unknown"]),
  description: text,
  sources: z.array(text).min(1, "needs at least one source"),
  /** Altitude of the bottom of the layer. The lowest layer ends at the floor. */
  baseM: z.array(z.number()).optional(),
  /** Whether that bottom is mapped (solid line) or estimated (dashed). */
  baseCertainty: z.enum(["documented", "inferred"]).default("inferred"),
});

export const landSchema = z.strictObject({
  columns: z.number().int().min(2).max(400),
  rows: z.number().int().min(2).max(400),
  floorM: z.number(),
  groundM: z.array(z.number()),
  /** What the terrain shows, for the dates it does not. */
  groundNote: text,
  sources: z.array(text).min(1, "needs at least one source"),
  /** Top to bottom. */
  layers: z.array(layerSchema).min(1),
});

/** "north-south" cuts along a meridian and shows the west half, "east-west" along a parallel and shows the north half. */
export const sliceSchema = z.strictObject({
  axis: z.enum(["north-south", "east-west"]),
  /** Where the cut is: 0 at the west or south edge, 1 at the east or north edge. */
  at: z.number().min(0).max(1),
});

export type Land = z.infer<typeof landSchema>;
export type LandLayer = Land["layers"][number];
export type Slice = z.infer<typeof sliceSchema>;

export function landProblems(land: Land): string[] {
  const problems: string[] = [];
  const size = land.columns * land.rows;
  if (land.groundM.length !== size) problems.push(`land.groundM needs ${size} heights, has ${land.groundM.length}`);
  if (land.groundM.some((height) => height < land.floorM)) problems.push("land: the ground reaches below floorM");
  const ids = land.layers.map((layer) => layer.id);
  if (new Set(ids).size !== ids.length) problems.push("land: a layer id is used twice");

  let above = land.groundM;
  land.layers.forEach((layer, index) => {
    const last = index === land.layers.length - 1;
    if (last) {
      if (layer.baseM) problems.push(`layer "${layer.id}" is the lowest and ends at floorM, so it takes no baseM`);
      return;
    }
    const base = layer.baseM;
    if (base?.length !== size) {
      problems.push(`layer "${layer.id}" needs ${size} heights in baseM, has ${base?.length ?? 0}`);
      return;
    }
    if (base.some((height, i) => height > above[i])) {
      problems.push(`layer "${layer.id}" has its bottom above ${index === 0 ? "the ground" : "the layer over it"}`);
    }
    if (base.some((height) => height < land.floorM)) problems.push(`layer "${layer.id}" reaches below floorM`);
    above = base;
  });
  return problems;
}
