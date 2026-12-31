import { describe, expect, it } from "vitest";

import pinnedCoastline from "../../../public/assets/pr-archipelago-coastline.geojson?raw";
import pinnedProvenance from "../../../public/assets/pr-archipelago-coastline.provenance.json?raw";
import { ARCHIPELAGO_BOUNDS, parseArchipelago } from "./archipelago";

interface Fixture {
  type: string;
  features: { geometry: { type: string; coordinates: [number, number][] } }[];
}

/** The pinned file itself, parsed afresh so each test may alter its own copy. */
function pinned(): Fixture {
  return JSON.parse(pinnedCoastline) as Fixture;
}

async function sha256Hex(text: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, "0")).join("");
}

describe("pinned archipelago shoreline", () => {
  it("is the file its provenance record describes", async () => {
    const provenance = JSON.parse(pinnedProvenance) as { line_sha256: string; bounded_source_line_features: number; scope: string };
    expect(await sha256Hex(pinnedCoastline)).toBe(provenance.line_sha256);
    expect(provenance.bounded_source_line_features).toBe(196);
    expect(provenance.scope).toContain("not all named islands or proven canonical land polygons");
  });

  it("parses to every source line and coordinate, without thinning", () => {
    const lines = parseArchipelago(pinned());
    expect(lines).toHaveLength(196);
    expect(lines.reduce((count, line) => count + line.length, 0)).toBe(36575);
    const lngs = lines.flatMap((line) => line.map(([lng]) => lng));
    const lats = lines.flatMap((line) => line.map(([, lat]) => lat));
    const min = (values: number[]): number => values.reduce((a, b) => Math.min(a, b));
    const max = (values: number[]): number => values.reduce((a, b) => Math.max(a, b));
    expect([[min(lngs), min(lats)], [max(lngs), max(lats)]]).toEqual(ARCHIPELAGO_BOUNDS);
  });

  it("refuses a file with a line missing", () => {
    const doc = pinned();
    expect(() => parseArchipelago({ ...doc, features: doc.features.slice(1) })).toThrow("feature count");
  });

  it("refuses a file with a coordinate dropped or moved outside the pinned extent", () => {
    const thinned = pinned();
    thinned.features[0].geometry.coordinates.pop();
    expect(() => parseArchipelago(thinned)).toThrow("coordinate count or extent");
    const moved = pinned();
    moved.features[0].geometry.coordinates[0] = [-100, 18.2];
    expect(() => parseArchipelago(moved)).toThrow("coordinate count or extent");
  });

  it("refuses geometry that is not a line, and anything that is not a feature collection", () => {
    const doc = pinned();
    doc.features[0].geometry.type = "Polygon";
    expect(() => parseArchipelago(doc)).toThrow("Invalid shoreline geometry");
    expect(() => parseArchipelago(null)).toThrow("feature count");
    expect(() => parseArchipelago({ type: "Feature" })).toThrow("feature count");
  });
});
