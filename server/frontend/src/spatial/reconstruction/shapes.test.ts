import { describe, expect, it } from "vitest";

import { clipLine, clipPolygon, dishMesh } from "./shapes";
import type { DishPart } from "./site";

const KEPT: [number, number, number, number] = [0, 0, 1, 1];
const everywhere: [number, number, number, number] = [-180, -90, 180, 90];
const dish: DishPart = {
  shape: "dish", tone: "steel", center: [-66.75, 18.34], lowestM: 100, radiusM: 150, curvatureRadiusM: 265, gaps: [],
};

describe("clipPolygon", () => {
  it("leaves alone what is inside, and drops what is outside", () => {
    const inside = [[0.1, 0.1], [0.9, 0.1], [0.5, 0.9]];
    expect(clipPolygon(inside, KEPT)).toEqual(inside);
    expect(clipPolygon([[2, 2], [3, 2], [3, 3]], KEPT)).toEqual([]);
  });
  it("cuts at the edge, heights included", () => {
    const cut = clipPolygon([[0.5, 0, 0], [1.5, 0, 10], [1.5, 1, 10], [0.5, 1, 0]], KEPT);
    expect(cut).toHaveLength(4);
    expect(cut).toContainEqual([1, 0, 5]);
    expect(cut).toContainEqual([1, 1, 5]);
  });
});

describe("clipLine", () => {
  it("keeps a line that stays inside in one piece", () => {
    expect(clipLine([[0.1, 0.1, 1], [0.5, 0.5, 2], [0.9, 0.1, 3]], KEPT)).toEqual([[[0.1, 0.1, 1], [0.5, 0.5, 2], [0.9, 0.1, 3]]]);
  });
  it("splits a line that leaves and comes back", () => {
    const paths = clipLine([[0.5, 0.5, 0], [1.5, 0.5, 10], [0.5, 0.6, 0]], KEPT);
    expect(paths).toHaveLength(2);
    expect(paths[0][1]).toEqual([1, 0.5, 5]);
  });
  it("drops a line that misses", () => expect(clipLine([[2, 0, 0], [2, 1, 0]], KEPT)).toEqual([]));
});

describe("dishMesh", () => {
  const heights = (part: DishPart, kept = everywhere) => dishMesh(part, kept).positions.filter((_, i) => i % 3 === 2);
  it("curves from its lowest point to its rim", () => {
    expect(Math.min(...heights(dish))).toBe(100);
    expect(Math.max(...heights(dish))).toBeCloseTo(100 + 265 - Math.sqrt(265 ** 2 - 150 ** 2), 6);
  });
  it("leaves out gaps, and what a slice cuts away", () => {
    const whole = dishMesh(dish, everywhere).indices.length;
    const gap: [number, number][] = [[-66.7505, 18.3395], [-66.7495, 18.3395], [-66.7495, 18.3405], [-66.7505, 18.3405]];
    expect(dishMesh({ ...dish, gaps: [gap] }, everywhere).indices.length).toBeLessThan(whole);
    const half = dishMesh(dish, [-180, -90, -66.75, 90]).positions.filter((_, i) => i % 3 === 0);
    expect(Math.max(...half)).toBeCloseTo(-66.75, 9);
  });
});
