import { describe, expect, it } from "vitest";

import raw from "./sites/arecibo-observatory.json";
import { layersOnCut } from "./landBlock";
import { parseSite } from "./site";
import { measureLines, sceneShapes } from "./timeline";

const site = parseSite(raw);
const land = site.land!;
const [west, south, east, north] = site.bounds;
const day = (iso: string) => Date.parse(`${iso}T00:00:00Z`);
const index = (lng: number, lat: number) =>
  Math.round(((lat - south) / (north - south)) * (land.rows - 1)) * land.columns
  + Math.round(((lng - west) / (east - west)) * (land.columns - 1));
const rockAt = (lng: number, lat: number) => {
  const i = index(lng, lat);
  return land.layers.find(({ baseM }) => land.groundM[i] - (baseM?.[i] ?? land.floorM) > 0.05)?.id;
};
const drawn = (iso: string) => {
  const { volumes, meshes, lines } = sceneShapes(site, day(iso), null);
  return new Set([...volumes, ...meshes, ...lines].map(({ id }) => id.split("/")[0]));
};

describe("Arecibo Observatory site", () => {
  it("has the sinkhole floor where Professional Paper 899 puts it, at 225 m", () => {
    expect(Math.abs(land.groundM[index(-66.75269, 18.344226)] - 225)).toBeLessThan(6);
  });

  it("starts the well at the ground, and drops it to its recorded depth", () => {
    const tops = sceneShapes(site, day("1961-06-01"), null).volumes;
    const ground = land.groundM[index(-66.7532308, 18.3468946)];
    expect(Math.abs(Math.max(...tops.map(({ topM }) => topM)) - ground)).toBeLessThan(8);
    expect(Math.abs(ground - Math.min(...tops.map(({ baseM }) => baseM)) - 274)).toBeLessThan(4);
  });

  it("shows volcanic rock south of the sinkhole and limestone around it, as mapped", () => {
    const rocks = new Set<string | undefined>();
    for (let lat = 18.3375; lat < 18.341; lat += 0.0002) rocks.add(rockAt(-66.7535, lat));
    expect(rocks).toContain("volcanic");
    expect(rockAt(-66.7532308, 18.3468946)).toBe("cibao");
  });

  it("never shows the unknown zone as if it were mapped at the surface", () => {
    const shown = land.groundM.filter((_, i) => {
      const [, lares, unknown] = land.layers.map(({ baseM }) => baseM?.[i] ?? land.floorM);
      return land.groundM[i] - lares <= 0.05 && lares - unknown > 0.05;
    });
    expect(shown).toHaveLength(0);
  });

  it("keeps the ground under the dish", () => {
    const dish = site.structures.find(({ id }) => id === "dish")!.states[0].parts[0];
    if (dish.shape !== "dish") throw new Error("not a dish");
    const over = land.groundM.flatMap((ground, i) => {
      const lng = west + ((i % land.columns) / (land.columns - 1)) * (east - west);
      const lat = south + (Math.floor(i / land.columns) / (land.rows - 1)) * (north - south);
      const r = Math.hypot((lng - dish.center[0]) * 105_650, (lat - dish.center[1]) * 110_690);
      if (r >= dish.radiusM) return [];
      return [ground - (dish.lowestM + dish.curvatureRadiusM - Math.sqrt(dish.curvatureRadiusM ** 2 - r ** 2))];
    });
    expect(over.length).toBeGreaterThan(400);
    expect(Math.max(...over)).toBeLessThan(0);
  });

  it("tells the telescope's story", () => {
    expect(drawn("1959-06-01")).toEqual(new Set());
    expect(drawn("1961-06-01")).toEqual(new Set(["well"]));
    expect(drawn("1970-01-01")).toContain("cables-4");
    expect(drawn("1970-01-01")).not.toContain("gregorian");
    expect(drawn("2000-01-01")).toContain("gregorian");
    const cables = (iso: string) => sceneShapes(site, day(iso), null).lines.length;
    expect(cables("2020-08-11")).toBeLessThan(cables("2020-08-09"));
    expect(cables("2020-11-07")).toBeLessThan(cables("2020-08-11"));
    expect(cables("2020-12-02")).toBe(0);
  });

  it("cuts the well open with the ground on its step", () => {
    const { slice } = site.steps.find(({ id }) => id === "well")!;
    expect(layersOnCut(land, site.bounds, slice!).filter(({ extent }) => extent)).toHaveLength(4);
  });

  it("measures the telescope in the scene", () => {
    const step = site.steps.find(({ measure }) => measure)!;
    expect(measureLines(step)[0].points.map(([, , height]) => height)).toEqual([step.measure!.fromM, step.measure!.toM]);
  });

  it.each<[string, (value: typeof raw) => void, RegExp]>([
    ["an unsourced layer", (v) => { v.land.layers[0].sources = ["nowhere"]; }, /nowhere/],
    ["a land block with aerial photos", (v) => { (v as Record<string, unknown>).ground = [{ from: "2020", dataset: "x" }]; }, /aerial photos/],
    ["a slice without land", (v) => { delete (v as Record<string, unknown>).land; }, /no land/],
  ])("is refused with %s", (_, change, reason) => {
    const value = structuredClone(raw);
    change(value);
    expect(() => parseSite(value)).toThrow(reason);
  });
});
