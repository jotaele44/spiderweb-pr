import type { SceneLine, SceneMesh } from "../runtime/reconstructionScene";
import type { Land, LandLayer, Slice } from "./land";

/**
 * Turns the ground of a site into what is drawn: the terrain, coloured by the
 * rock at the surface, and the walls of the block, which show the layers. A
 * slice moves one wall inward, so a cut face is an ordinary wall and always
 * meets the terrain above it.
 */
type Bounds = [number, number, number, number];
type LngLat = [number, number];

/** Thinner than this is not there: the layer has pinched out or been eroded. */
const THIN_M = 0.05;
/** Never cut the block away completely. */
const MIN_KEPT = 0.02;
const LINE_OFFSET_M = 1.5;
const METRES_PER_DEGREE = 111_320;

/** Which part of the site a slice leaves standing. */
export function keptBounds([west, south, east, north]: Bounds, slice: Slice | null): Bounds {
  if (!slice) return [west, south, east, north];
  if (slice.axis === "north-south") return [west, south, west + Math.max(slice.at, MIN_KEPT) * (east - west), north];
  return [west, south + Math.min(slice.at, 1 - MIN_KEPT) * (north - south), east, north];
}

/** Whole grid lines from `from` to `to`, with those two ends exactly. */
function gridLines(from: number, to: number): number[] {
  const lines = [from];
  for (let line = Math.floor(from) + 1; line < to; line += 1) lines.push(line);
  lines.push(to);
  return lines;
}

interface Column { lngLat: LngLat; /** Ground, then the bottom of every layer. */ heights: number[] }

class Sampler {
  private readonly surfaces: (number[] | null)[];
  constructor(private readonly land: Land, private readonly bounds: Bounds) {
    this.surfaces = [land.groundM, ...land.layers.map((layer) => layer.baseM ?? null)];
  }

  column(x: number, y: number): Column {
    const { columns, rows, floorM } = this.land;
    const [west, south, east, north] = this.bounds;
    const x0 = Math.min(Math.floor(x), columns - 2);
    const y0 = Math.min(Math.floor(y), rows - 2);
    const [u, v, i] = [x - x0, y - y0, y0 * columns + x0];
    return {
      lngLat: [west + (x / (columns - 1)) * (east - west), south + (y / (rows - 1)) * (north - south)],
      heights: this.surfaces.map((grid) => (grid === null ? floorM
        : (1 - v) * ((1 - u) * grid[i] + u * grid[i + 1])
          + v * ((1 - u) * grid[i + columns] + u * grid[i + columns + 1]))),
    };
  }

  /** The grid coordinates left standing by a slice. */
  kept(slice: Slice | null): { xs: number[]; ys: number[] } {
    const { columns, rows } = this.land;
    const [west, south, east, north] = this.bounds;
    const [, keptSouth, keptEast] = keptBounds(this.bounds, slice);
    return {
      xs: gridLines(0, ((keptEast - west) / (east - west)) * (columns - 1)),
      ys: gridLines(((keptSouth - south) / (north - south)) * (rows - 1), rows - 1),
    };
  }

  /** The columns along the cut, or along the south edge when nothing is cut. */
  cut(slice: Slice | null): Column[] {
    const { xs, ys } = this.kept(slice);
    return slice?.axis === "north-south"
      ? ys.map((y) => this.column(xs[xs.length - 1], y))
      : xs.map((x) => this.column(x, ys[0]));
  }
}

class MeshBuilder {
  positions: number[] = [];
  indices: number[] = [];
  private readonly shared = new Map<number, number>();

  vertex([lng, lat]: LngLat, height: number, shareAs?: number): number {
    const known = shareAs === undefined ? undefined : this.shared.get(shareAs);
    if (known !== undefined) return known;
    const index = this.positions.length / 3;
    this.positions.push(lng, lat, height);
    if (shareAs !== undefined) this.shared.set(shareAs, index);
    return index;
  }
}

/** Index of the layer at the surface over three columns. */
function outcrop(corners: Column[]): number {
  const layers = corners[0].heights.length - 1;
  for (let layer = 0; layer < layers; layer += 1) {
    const thickness = corners.reduce((sum, { heights }) => sum + heights[layer] - heights[layer + 1], 0) / 3;
    if (thickness > THIN_M) return layer;
  }
  return layers - 1;
}

/** The terrain between grid lines, shared out over the layers at the surface. */
function terrain(sampler: Sampler, xs: number[], ys: number[], into: MeshBuilder[]): void {
  const columns = ys.map((y) => xs.map((x) => sampler.column(x, y)));
  const triangle = (corners: [number, number][]) => {
    const at = corners.map(([i, j]) => columns[j][i]);
    const builder = into[outcrop(at)];
    corners.forEach(([i, j], k) => {
      builder.indices.push(builder.vertex(at[k].lngLat, at[k].heights[0], j * xs.length + i));
    });
  };
  for (let j = 0; j + 1 < ys.length; j += 1) {
    for (let i = 0; i + 1 < xs.length; i += 1) {
      triangle([[i, j], [i + 1, j], [i + 1, j + 1]]);
      triangle([[i, j], [i + 1, j + 1], [i, j + 1]]);
    }
  }
}

/** One side of the block. The columns run left to right as seen from outside. */
function wall(columns: Column[], into: MeshBuilder[]): void {
  into.forEach((builder, layer) => {
    for (let k = 0; k + 1 < columns.length; k += 1) {
      const [left, right] = [columns[k], columns[k + 1]];
      const thickness = Math.max(
        left.heights[layer] - left.heights[layer + 1],
        right.heights[layer] - right.heights[layer + 1],
      );
      if (thickness <= THIN_M) continue;
      const a = builder.vertex(left.lngLat, left.heights[layer + 1]);
      const b = builder.vertex(right.lngLat, right.heights[layer + 1]);
      const c = builder.vertex(right.lngLat, right.heights[layer]);
      const d = builder.vertex(left.lngLat, left.heights[layer]);
      builder.indices.push(a, b, c, a, c, d);
    }
  });
}

/** The boundaries between layers on a wall: solid where mapped, dashed where estimated. */
function boundaries(columns: Column[], layers: LandLayer[], outward: LngLat, name: string): SceneLine[] {
  const lift = (lngLat: LngLat): LngLat => [lngLat[0] + outward[0], lngLat[1] + outward[1]];
  return layers.slice(0, -1).flatMap((layer, index) => {
    const paths: [number, number, number][][] = [];
    let path: [number, number, number][] = [];
    const finish = () => {
      if (path.length > 1) paths.push(path);
      path = [];
    };
    columns.forEach(({ lngLat, heights }, k) => {
      const above = heights[index] - heights[index + 1] > THIN_M;
      const below = heights[index + 1] - heights[heights.length - 1] > THIN_M;
      if (!above || !below) {
        finish();
        return;
      }
      path.push([...lift(lngLat), heights[index + 1]]);
      if (layer.baseCertainty === "inferred") {
        if (k % 4 === 2) finish();
        else if (k % 4 === 3) path = [];
      }
    });
    finish();
    return paths.map((points, part) => ({
      id: `land/${name}/${layer.id}/${part}`,
      points,
      color: "#10171c",
      widthPx: 2,
      side: "both" as const,
    }));
  });
}

function mix(from: string, to: string, share: number): string {
  const part = (color: string, i: number) => parseInt(color.slice(1 + i * 2, 3 + i * 2), 16);
  return `#${[0, 1, 2]
    .map((i) => Math.round(part(from, i) * (1 - share) + part(to, i) * share).toString(16).padStart(2, "0"))
    .join("")}`;
}

/** Everything drawn for the ground. `selected` is the id of the layer to pick out. */
export function landBlock(land: Land, bounds: Bounds, slice: Slice | null, selected: string | null): {
  meshes: SceneMesh[];
  lines: SceneLine[];
} {
  const sampler = new Sampler(land, bounds);
  const { xs, ys } = sampler.kept(slice);
  const surface = land.layers.map(() => new MeshBuilder());
  const sides = land.layers.map(() => new MeshBuilder());
  terrain(sampler, xs, ys, surface);

  const [x0, x1, y0, y1] = [xs[0], xs[xs.length - 1], ys[0], ys[ys.length - 1]];
  const step = LINE_OFFSET_M / METRES_PER_DEGREE;
  const lines: SceneLine[] = [];
  const add = (name: string, columns: Column[], outward: LngLat) => {
    wall(columns, sides);
    lines.push(...boundaries(columns, land.layers, outward, name));
  };
  add("south", xs.map((x) => sampler.column(x, y0)), [0, -step]);
  add("east", ys.map((y) => sampler.column(x1, y)), [step, 0]);
  add("north", [...xs].reverse().map((x) => sampler.column(x, y1)), [0, step]);
  add("west", [...ys].reverse().map((y) => sampler.column(x0, y)), [-step, 0]);

  const where = slice ? `${slice.axis}@${slice.at}` : "whole";
  const meshes = land.layers.flatMap((layer, index) => {
    const dimmed = selected !== null && selected !== layer.id;
    const paint = (color: string) => (dimmed ? mix(color, "#26313a", 0.55) : color);
    return ([["surface", surface[index], mix(layer.color, "#5f7d55", 0.45)], ["sides", sides[index], layer.color]] as const)
      .filter(([, builder]) => builder.indices.length > 0)
      .map(([part, { positions, indices }, color]): SceneMesh => ({
        id: `land/${layer.id}/${part}`,
        key: `land/${layer.id}/${part}/${where}/${paint(color)}`,
        pickId: layer.id,
        positions,
        indices,
        fill: paint(color),
        opacity: 1,
        side: "both",
      }));
  });
  return { meshes, lines };
}

export interface LayerOnCut {
  layer: LandLayer;
  /** Altitudes along the cut, or null where the cut misses the layer. */
  extent: { topM: number; baseM: number; thickestM: number } | null;
}

/** Every layer, with its altitudes along the cut. */
export function layersOnCut(land: Land, bounds: Bounds, slice: Slice | null): LayerOnCut[] {
  const columns = new Sampler(land, bounds).cut(slice);
  return land.layers.map((layer, index) => {
    const present = columns.filter(({ heights }) => heights[index] - heights[index + 1] > THIN_M);
    if (present.length === 0) return { layer, extent: null };
    return {
      layer,
      extent: {
        topM: Math.max(...present.map(({ heights }) => heights[index])),
        baseM: Math.min(...present.map(({ heights }) => heights[index + 1])),
        thickestM: Math.max(...present.map(({ heights }) => heights[index] - heights[index + 1])),
      },
    };
  });
}
