import type { Feature, FeatureCollection, Polygon } from "geojson";

type Position = [number, number];

const EARTH_RADIUS_M = 6371008.8; // mean radius, as @turf/area v7 and federation/spatial_core.py use

/**
 * Geodesic polygon area on the WGS84 sphere (m^2) — the same spherical-excess
 * ring formula @turf/area uses, kept local to avoid another dependency.
 * Accepts an open or closed ring; fewer than 3 distinct vertices -> 0.
 */
export function ringAreaM2(ring: Position[]): number {
  const coords = ring.length > 1 && ring[0][0] === ring[ring.length - 1][0] && ring[0][1] === ring[ring.length - 1][1]
    ? ring.slice(0, -1)
    : ring;
  if (coords.length < 3) return 0;
  const rad = Math.PI / 180;
  let total = 0;
  for (let i = 0; i < coords.length; i += 1) {
    const lower = coords[i];
    const middle = coords[(i + 1) % coords.length];
    const upper = coords[(i + 2) % coords.length];
    total += (upper[0] * rad - lower[0] * rad) * Math.sin(middle[1] * rad);
  }
  return Math.abs((total * EARTH_RADIUS_M * EARTH_RADIUS_M) / 2);
}

const MAX_AOI_VERTICES = 1024;
const EPS = 1e-12;
const orient = (a: Position, b: Position, c: Position) =>
  (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const onSegment = (p: Position, a: Position, b: Position) =>
  Math.abs(orient(a, b, p)) <= EPS &&
  p[0] >= Math.min(a[0], b[0]) - EPS && p[0] <= Math.max(a[0], b[0]) + EPS &&
  p[1] >= Math.min(a[1], b[1]) - EPS && p[1] <= Math.max(a[1], b[1]) + EPS;
const crosses = (a: Position, b: Position, c: Position, d: Position) => {
  const x = orient(c, d, a), y = orient(c, d, b), z = orient(a, b, c), w = orient(a, b, d);
  return (x !== 0 && y !== 0 && z !== 0 && w !== 0 && (x > 0) !== (y > 0) && (z > 0) !== (w > 0)) ||
    onSegment(a, c, d) || onSegment(b, c, d) || onSegment(c, a, b) || onSegment(d, a, b);
};

/** Drawn single-ring AOI validation; backend independently validates requests. */
export function polygonProblem(vertices: Position[]): string | null {
  const n = vertices.length;
  if (n < 3) return "Add at least three points.";
  if (n > MAX_AOI_VERTICES) return "The polygon exceeds 1024 vertices. Clear and redraw.";
  if (vertices.some(([x, y]) => !Number.isFinite(x) || !Number.isFinite(y) || Math.abs(x) > 180 || Math.abs(y) > 90))
    return "Invalid coordinates. Clear and redraw.";
  if (new Set(vertices.map(p => JSON.stringify(p))).size !== n)
    return "Repeated vertices. Clear and redraw.";
  if (Math.max(...vertices.map(p => p[0])) - Math.min(...vertices.map(p => p[0])) > 180)
    return "Antimeridian polygons are unsupported. Clear and redraw.";
  let twiceArea = 0;
  for (let i = 0; i < n; i++) twiceArea += orient(vertices[0], vertices[i], vertices[(i + 1) % n]);
  if (Math.abs(twiceArea) <= EPS) return "Polygon has no usable area. Clear and redraw.";
  for (let i = 0; i < n; i++) {
    const a = vertices[(i + n - 1) % n], b = vertices[i], c = vertices[(i + 1) % n];
    if (Math.abs(orient(a, b, c)) <= EPS &&
        (a[0] - b[0]) * (c[0] - b[0]) + (a[1] - b[1]) * (c[1] - b[1]) > 0)
      return "Polygon retraces an edge. Clear and redraw.";
    for (let j = i + 2; j < n; j++) {
      if (i === 0 && j === n - 1) continue;
      if (crosses(b, c, vertices[j], vertices[(j + 1) % n]))
        return "Polygon edges cross or touch. Clear and redraw.";
    }
  }
  return null;
}

export function polygonFromVertices(vertices: Position[]): Feature<Polygon> | null {
  if (polygonProblem(vertices)) return null;
  return {
    type: "Feature",
    properties: {},
    geometry: { type: "Polygon", coordinates: [[...vertices, vertices[0]]] },
  };
}

/** Vertices as points plus the closed polygon once there are three. */
export function drawPolygonCollection(vertices: Position[]): FeatureCollection {
  const polygon = polygonFromVertices(vertices);
  return {
    type: "FeatureCollection",
    features: [
      ...vertices.map((coordinates) => ({
        type: "Feature" as const,
        properties: {},
        geometry: { type: "Point" as const, coordinates },
      })),
      ...(polygon ? [polygon] : vertices.length >= 2
        ? [{ type: "Feature" as const, properties: {}, geometry: { type: "LineString" as const, coordinates: vertices } }]
        : []),
    ],
  };
}

export function formatArea(m2: number): string {
  if (m2 >= 1_000_000) return `${(m2 / 1_000_000).toFixed(2)} km² · ${(m2 / 2_589_988.11).toFixed(2)} mi²`;
  return `${Math.round(m2).toLocaleString("en-US")} m² · ${(m2 / 4046.8564224).toFixed(2)} acres`;
}
