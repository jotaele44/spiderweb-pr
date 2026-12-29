import type { SceneMesh } from "../runtime/reconstructionScene";
import type { DishPart } from "./site";

/** Shapes that are more than a raised footprint, and cutting shapes at a slice. */
type Bounds = [number, number, number, number];
type Point = [number, number, number];

const DISH_RINGS = 40;
const DISH_SECTORS = 96;
const METRES_PER_DEGREE = 111_320;

/** Keep the part of a polygon inside the bounds (Sutherland-Hodgman). Fewer than 3 corners: nothing is left. */
export function clipPolygon<T extends readonly number[]>(ring: T[], [west, south, east, north]: Bounds): T[] {
  const cuts: ((point: T) => number)[] = [
    (point) => point[0] - west,
    (point) => east - point[0],
    (point) => point[1] - south,
    (point) => north - point[1],
  ];
  return cuts.reduce((corners, inside) => corners.flatMap((point, index) => {
    const before = corners[(index + corners.length - 1) % corners.length];
    const [here, there] = [inside(point), inside(before)];
    const crossing = () => {
      const share = there / (there - here);
      return before.map((value, axis) => value + share * (point[axis] - value)) as unknown as T;
    };
    if (here >= 0) return there >= 0 ? [point] : [crossing(), point];
    return there >= 0 ? [crossing()] : [];
  }), ring);
}

/** The part of a line inside the bounds, segment by segment. */
export function clipLine(points: Point[], [west, south, east, north]: Bounds): Point[][] {
  const paths: Point[][] = [];
  for (let i = 0; i + 1 < points.length; i += 1) {
    const [from, to] = [points[i], points[i + 1]];
    let [start, end] = [0, 1];
    const limit = (a: number, b: number) => { // inside where a + t * (b - a) >= 0
      if (a < 0 && b < 0) [start, end] = [1, 0];
      else if (a < 0) start = Math.max(start, a / (a - b));
      else if (b < 0) end = Math.min(end, a / (a - b));
    };
    limit(from[0] - west, to[0] - west);
    limit(east - from[0], east - to[0]);
    limit(from[1] - south, to[1] - south);
    limit(north - from[1], north - to[1]);
    if (start >= end) continue;
    const at = (t: number) => from.map((value, axis) => value + t * (to[axis] - value)) as Point;
    const [first, last] = [start === 0 ? from : at(start), end === 1 ? to : at(end)];
    const [open] = paths.slice(-1) as (Point[] | undefined)[];
    if (open?.[open.length - 1] === from) open.push(last);
    else paths.push([first, last]);
  }
  return paths;
}

function contains(ring: [number, number][], lng: number, lat: number): boolean {
  let inside = false;
  ring.forEach(([x1, y1], index) => {
    const [x2, y2] = ring[(index + ring.length - 1) % ring.length];
    if ((y1 > lat) !== (y2 > lat) && lng < ((x2 - x1) * (lat - y1)) / (y2 - y1) + x1) inside = !inside;
  });
  return inside;
}

/** The bowl of a dish as triangles, inside `kept`. */
export function dishMesh(part: DishPart, kept: Bounds): Pick<SceneMesh, "positions" | "indices"> {
  const [lng, lat] = part.center;
  const perLng = 1 / (METRES_PER_DEGREE * Math.cos((lat * Math.PI) / 180));
  const at = (ring: number, sector: number): Point => {
    const r = (ring / DISH_RINGS) * part.radiusM;
    const angle = (sector / DISH_SECTORS) * 2 * Math.PI;
    return [
      lng + r * Math.cos(angle) * perLng,
      lat + (r * Math.sin(angle)) / METRES_PER_DEGREE,
      part.lowestM + part.curvatureRadiusM - Math.sqrt(part.curvatureRadiusM ** 2 - r ** 2),
    ];
  };
  const positions: number[] = [];
  const indices: number[] = [];
  const add = (corners: Point[]) => {
    const middle = [0, 1].map((axis) => corners.reduce((sum, corner) => sum + corner[axis], 0) / corners.length);
    if (part.gaps.some((gap) => contains(gap, middle[0], middle[1]))) return;
    const clipped = clipPolygon(corners, kept);
    if (clipped.length < 3) return;
    const first = positions.length / 3;
    positions.push(...clipped.flat());
    for (let k = 1; k + 1 < clipped.length; k += 1) indices.push(first, first + k, first + k + 1);
  };
  for (let ring = 0; ring < DISH_RINGS; ring += 1) {
    for (let sector = 0; sector < DISH_SECTORS; sector += 1) {
      const outer = [at(ring + 1, sector), at(ring + 1, sector + 1)];
      add(ring === 0 ? [at(0, 0), ...outer] : [at(ring, sector), ...outer, at(ring, sector + 1)]);
    }
  }
  return { positions, indices };
}
