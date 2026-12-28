import { describe, expect, it } from "vitest";

import type { SceneMesh } from "../runtime/reconstructionScene";
import type { Land, Slice } from "./land";
import { landProblems } from "./land";
import { keptBounds, landBlock, layersOnCut } from "./landBlock";

const BOUNDS: [number, number, number, number] = [0, 0, 0.01, 0.01];
const N = 5;
const grid = (height: (x: number, y: number) => number) =>
  Array.from({ length: N * N }, (_, i) => height(i % N, Math.floor(i / N)));
const layer = (id: string, more: Partial<Land["layers"][number]>): Land["layers"][number] => ({
  id, name: id, rock: "rock", age: "age", color: "#aabbcc", certainty: "inferred", baseCertainty: "inferred",
  description: "d", sources: ["s"], ...more,
});

/** Ground rises to the north; the cap is missing on the southernmost row. */
const land = (more: Partial<Land> = {}): Land => ({
  columns: N,
  rows: N,
  floorM: 0,
  groundM: grid((_, y) => 100 + 10 * y),
  groundNote: "n",
  sources: ["s"],
  layers: [
    layer("cap", { baseM: grid(() => 100), baseCertainty: "documented" }),
    layer("unknown", { certainty: "unknown", color: "#59636a", baseM: grid((x) => 40 + x) }),
    layer("deep", {}),
  ],
  ...more,
});
const cuts: (Slice | null)[] = [
  null,
  { axis: "north-south", at: 0.4 },
  { axis: "east-west", at: 0.4 },
  { axis: "north-south", at: 0 },
  { axis: "north-south", at: 1 },
  { axis: "east-west", at: 0 },
  { axis: "east-west", at: 1 },
];
const corners = (mesh: SceneMesh) =>
  mesh.indices.map((i) => mesh.positions.slice(i * 3, i * 3 + 3) as [number, number, number]);

describe("landBlock", () => {
  it.each(cuts)("closes the top and sides with no gaps, cut at %j", (slice) => {
    // Every edge of a closed skin without a bottom is shared by two triangles, except along the floor.
    const pieces = landBlock(land(), BOUNDS, slice, null).meshes.flatMap(corners);
    const key = (p: number[]) => p.map((v, axis) => v.toFixed(axis === 2 ? 4 : 9)).join();
    const ends = new Map<string, number>();
    for (let t = 0; t < pieces.length; t += 3) {
      for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) {
        const [from, to] = [pieces[t + a], pieces[t + b]];
        if (key(from) === key(to)) continue; // a layer that has thinned to nothing
        const same = `${key(from)}|${key(to)}`;
        const back = `${key(to)}|${key(from)}`;
        // Opposite directions cancel out when both faces look outward.
        if (ends.has(back)) {
          const left = ends.get(back)! - 1;
          if (left === 0) ends.delete(back);
          else ends.set(back, left);
        } else ends.set(same, (ends.get(same) ?? 0) + 1);
      }
    }
    const open = [...ends.keys()].filter((edge) => edge.split("|").some((end) => Number(end.split(",")[2]) > 0));
    expect(open).toEqual([]);
    expect(pieces.length).toBeGreaterThan(0);
  });

  it("removes the east part for a north-south cut and the south part for an east-west cut", () => {
    expect(keptBounds(BOUNDS, { axis: "north-south", at: 0.4 })).toEqual([0, 0, 0.004, 0.01]);
    expect(keptBounds(BOUNDS, { axis: "east-west", at: 0.4 })).toEqual([0, 0.004, 0.01, 0.01]);
    const { meshes } = landBlock(land(), BOUNDS, { axis: "north-south", at: 0.4 }, null);
    expect(Math.max(...meshes.flatMap(corners).map(([lng]) => lng))).toBeCloseTo(0.004, 9);
  });

  it("draws mapped boundaries as one line and estimated ones as dashes", () => {
    const { lines } = landBlock(land(), BOUNDS, { axis: "north-south", at: 0.5 }, null);
    const east = (id: string) => lines.filter((line) => line.id.startsWith(`land/east/${id}/`));
    expect(east("cap")).toHaveLength(1);
    // Five columns: a dash over the first three, then a gap.
    expect(east("cap")[0].points).toHaveLength(4);
    expect(east("unknown")[0].points).toHaveLength(3);
  });

  it("keeps what is not known in its own colour on the cut", () => {
    const sides = landBlock(land(), BOUNDS, null, null).meshes.find((mesh) => mesh.id === "land/unknown/sides");
    expect(sides).toMatchObject({ fill: "#59636a", pickId: "unknown" });
  });

  it("dims every layer but the selected one", () => {
    const fill = (id: string) => landBlock(land(), BOUNDS, null, "cap").meshes.find((mesh) => mesh.id === id)?.fill;
    expect(fill("land/cap/sides")).toBe("#aabbcc");
    expect(fill("land/deep/sides")).not.toBe("#aabbcc");
  });

  it("gives each layer's altitudes on the cut, and none where the cut misses it", () => {
    const at = (slice: Slice | null) => layersOnCut(land(), BOUNDS, slice).map((entry) => entry.extent);
    expect(at({ axis: "east-west", at: 0 })[0]).toBeNull();
    expect(at({ axis: "east-west", at: 0.5 })[0]).toEqual({ topM: 120, baseM: 100, thickestM: 20 });
    expect(at({ axis: "north-south", at: 0.5 })[2]).toEqual({ topM: 42, baseM: 0, thickestM: 42 });
  });
});

describe("landProblems", () => {
  it("accepts layers that touch but never cross", () => expect(landProblems(land())).toEqual([]));

  const broken = (change: (value: Land) => void) => {
    const value = structuredClone(land());
    change(value);
    return landProblems(value).join("; ");
  };
  it.each<[string, (value: Land) => void, RegExp]>([
    ["a grid of the wrong size", (v) => v.groundM.pop(), /groundM needs 25 heights, has 24/],
    ["a layer above the ground", (v) => { v.layers[0].baseM![3] = 500; }, /"cap" has its bottom above the ground/],
    ["layers that cross", (v) => { v.layers[1].baseM![3] = 100.5; }, /"unknown" has its bottom above the layer over it/],
    ["a layer below the floor", (v) => { v.layers[1].baseM![3] = -1; }, /"unknown" reaches below floorM/],
    ["a missing surface", (v) => { delete v.layers[1].baseM; }, /"unknown" needs 25 heights/],
    ["a bottom for the lowest layer", (v) => { v.layers[2].baseM = grid(() => 5); }, /takes no baseM/],
    ["an id used twice", (v) => { v.layers[1].id = "cap"; }, /used twice/],
  ])("refuses %s", (_, change, reason) => expect(broken(change)).toMatch(reason));
});
