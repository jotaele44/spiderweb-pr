import { describe, expect, it } from "vitest";

import { layersOnCut } from "./landBlock";
import { parseSite } from "./site";
import raw from "./sites/canon-san-cristobal.json";

const site = parseSite(raw);
const land = site.land!;

describe("Cañón de San Cristóbal site", () => {
  it("is about as deep as the Planning Board's plan says, 200 m", () => {
    const { fromM, toM } = site.steps.find(({ id }) => id === "measured")!.measure!;
    expect(Math.abs(toM - fromM - 200)).toBeLessThan(10);
  });

  it("measures down to the ground drawn there", () => {
    const [west, south, east, north] = site.bounds;
    const { at, fromM } = site.steps.find(({ id }) => id === "measured")!.measure!;
    const row = Math.round(((at[1] - south) / (north - south)) * (land.rows - 1));
    const column = Math.round(((at[0] - west) / (east - west)) * (land.columns - 1));
    expect(Math.abs(land.groundM[row * land.columns + column] - fromM)).toBeLessThan(1);
  });

  it("shows both rocks on every cut it opens", () => {
    const cuts = site.steps.flatMap(({ slice }) => (slice ? [slice] : []));
    expect(cuts).toHaveLength(2);
    for (const cut of cuts) expect(layersOnCut(land, site.bounds, cut).every(({ extent }) => extent !== null)).toBe(true);
  });
});
