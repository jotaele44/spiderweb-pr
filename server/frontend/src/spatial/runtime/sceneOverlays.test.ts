import { describe, expect, it } from "vitest";

import { boundaryLines, thinRing, type SceneLine } from "./sceneOverlays";

const square: SceneLine = [[-66, 18], [-65, 18], [-65, 19], [-66, 19], [-66, 18]];

describe("boundaryLines", () => {
  it("takes every ring of polygons and multipolygons, and line strings", () => {
    const lines = boundaryLines({
      type: "FeatureCollection",
      features: [
        { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [square, square.slice(0, 4)] } },
        { type: "Feature", properties: {}, geometry: { type: "MultiPolygon", coordinates: [[square], [square]] } },
        { type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: [[-66, 18], [-65, 18.5]] } },
        { type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [-66, 18] } },
      ],
    });
    expect(lines).toHaveLength(5);
    expect(lines[0]).toEqual(square);
    expect(lines[4]).toEqual([[-66, 18], [-65, 18.5]]);
  });

  it("accepts a bare feature or geometry and drops the height of 3D positions", () => {
    expect(boundaryLines({ type: "Feature", geometry: { type: "Polygon", coordinates: [square] } })).toEqual([square]);
    expect(boundaryLines({ type: "LineString", coordinates: [[-66, 18, 120], [-65, 19, 80]] })).toEqual([[[-66, 18], [-65, 19]]]);
  });

  it("skips what is malformed instead of throwing", () => {
    expect(boundaryLines(null)).toEqual([]);
    expect(boundaryLines("nope")).toEqual([]);
    expect(boundaryLines({ type: "FeatureCollection", features: [null, { geometry: null }, { geometry: { type: "Polygon", coordinates: "x" } }] })).toEqual([]);
    // Positions out of range or not numbers are dropped; a ring left with one point is not a line.
    expect(boundaryLines({ type: "Polygon", coordinates: [[[-66, 18], [900, 18], ["a", 1], [-65, 95]]] })).toEqual([]);
    expect(boundaryLines({ type: "Polygon", coordinates: [[[-66, 18], [900, 18], [-65, 19]]] })).toEqual([[[-66, 18], [-65, 19]]]);
  });

  it("thins dense rings to the limit and keeps the closing point", () => {
    const dense: SceneLine = Array.from({ length: 5000 }, (_, i) => [-66 + i / 10000, 18]);
    const [line] = boundaryLines({ type: "Polygon", coordinates: [dense] }, 100);
    expect(line.length).toBeLessThanOrEqual(100);
    expect(line[0]).toEqual(dense[0]);
    expect(line[line.length - 1]).toEqual(dense[dense.length - 1]);
    expect(thinRing(square, 100)).toBe(square);
  });
});
