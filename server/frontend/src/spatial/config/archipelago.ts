import type * as maplibregl from "maplibre-gl";

// The pinned shoreline is Census linework as published: open and closed lines,
// not land polygons and not an inventory of islands. Its provenance file sits
// beside it in public/assets.
export const ARCHIPELAGO_SOURCE_ID = "prii-archipelago-coastline";
export const ARCHIPELAGO_URL = "/assets/pr-archipelago-coastline.geojson";
export const ARCHIPELAGO_ATTRIBUTION = "U.S. Census Bureau TIGER/Line 2025 COASTLINE";
export const ARCHIPELAGO_COLOR = "#7ee5d3";
/** West/south and east/north corners of the pinned file's coordinates. */
export const ARCHIPELAGO_BOUNDS: [[number, number], [number, number]] = [
  [-67.951393, 17.881229],
  [-65.221027, 18.516091],
];
const ARCHIPELAGO_LINE_COUNT = 196;
const ARCHIPELAGO_COORDINATE_COUNT = 36575;

export type CoastLine = [number, number][];

/**
 * The pinned file as plain lines, or an error when it is not the file that was
 * pinned: the line count, coordinate count and extent must all match, so a
 * truncated, thinned or substituted file is refused rather than drawn.
 */
export function parseArchipelago(value: unknown): CoastLine[] {
  const doc = value as { type?: unknown; features?: unknown } | null;
  if (doc?.type !== "FeatureCollection" || !Array.isArray(doc.features) || doc.features.length !== ARCHIPELAGO_LINE_COUNT) {
    throw new Error("Unexpected shoreline feature count");
  }
  let count = 0;
  let west = Infinity;
  let south = Infinity;
  let east = -Infinity;
  let north = -Infinity;
  const lines = doc.features.map((feature: unknown): CoastLine => {
    const geometry = (feature as { geometry?: { type?: unknown; coordinates?: unknown } } | null)?.geometry;
    if (geometry?.type !== "LineString" || !Array.isArray(geometry.coordinates) || geometry.coordinates.length < 2) {
      throw new Error("Invalid shoreline geometry");
    }
    return geometry.coordinates.map((position: unknown): [number, number] => {
      if (!Array.isArray(position) || position.length !== 2 || !position.every((part) => Number.isFinite(part))) {
        throw new Error("Invalid shoreline coordinate");
      }
      const [lng, lat] = position as [number, number];
      count += 1;
      west = Math.min(west, lng);
      south = Math.min(south, lat);
      east = Math.max(east, lng);
      north = Math.max(north, lat);
      return [lng, lat];
    });
  });
  const [[expectedWest, expectedSouth], [expectedEast, expectedNorth]] = ARCHIPELAGO_BOUNDS;
  if (
    count !== ARCHIPELAGO_COORDINATE_COUNT ||
    west !== expectedWest ||
    south !== expectedSouth ||
    east !== expectedEast ||
    north !== expectedNorth
  ) {
    throw new Error("Unexpected shoreline coordinate count or extent");
  }
  return lines;
}

export async function loadArchipelago(signal: AbortSignal): Promise<CoastLine[]> {
  const response = await fetch(ARCHIPELAGO_URL, { signal });
  if (!response.ok) throw new Error(`Shoreline unavailable: HTTP ${response.status}`);
  return parseArchipelago(await response.json());
}

/** Draws the shoreline on a MapLibre map whose style has loaded. */
export function addArchipelagoCoastline(map: maplibregl.Map): void {
  map.addSource(ARCHIPELAGO_SOURCE_ID, { type: "geojson", data: ARCHIPELAGO_URL, attribution: ARCHIPELAGO_ATTRIBUTION });
  map.addLayer({
    id: ARCHIPELAGO_SOURCE_ID,
    type: "line",
    source: ARCHIPELAGO_SOURCE_ID,
    paint: { "line-color": ARCHIPELAGO_COLOR, "line-width": 1.35, "line-opacity": 0.95 },
    layout: { "line-join": "round", "line-cap": "round" },
  });
}
