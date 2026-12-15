/**
 * What the 3D scene draws on top of its base: site markers and boundary
 * outlines. Runtime-neutral data; CesiumRegionalRuntime turns it into
 * entities. These are overlays the module hands to the scene, not catalog
 * layer bindings, so `cesium_enabled` in the spatial registry is unaffected.
 */
export type SceneSiteTone = "anomaly" | "sensitive" | "default";

export interface SceneSite {
  id: string;
  name: string;
  lng: number;
  lat: number;
  tone: SceneSiteTone;
}

/** A closed or open line as [lon, lat] pairs. */
export type SceneLine = [number, number][];

export interface SceneOverlays {
  sites: SceneSite[];
  boundaries: SceneLine[];
}

export const EMPTY_OVERLAYS: SceneOverlays = { sites: [], boundaries: [] };

/** Vertices kept per ring. Detailed census boundaries are far denser than a regional 3D view can show. */
export const MAX_RING_POINTS = 400;

function isPosition(value: unknown): value is [number, number] {
  return (
    Array.isArray(value) &&
    value.length >= 2 &&
    typeof value[0] === "number" &&
    typeof value[1] === "number" &&
    Number.isFinite(value[0]) &&
    Number.isFinite(value[1]) &&
    Math.abs(value[0]) <= 180 &&
    Math.abs(value[1]) <= 90
  );
}

/** Thin a ring to at most `limit` points by an even stride, always keeping the last point. */
export function thinRing(ring: SceneLine, limit: number = MAX_RING_POINTS): SceneLine {
  if (ring.length <= limit) return ring;
  const stride = Math.ceil(ring.length / (limit - 1));
  const thinned = ring.filter((_, index) => index % stride === 0);
  const last = ring[ring.length - 1];
  const tail = thinned[thinned.length - 1];
  if (tail[0] !== last[0] || tail[1] !== last[1]) thinned.push(last);
  return thinned;
}

function ringFrom(value: unknown, limit: number): SceneLine | null {
  if (!Array.isArray(value)) return null;
  const ring = value.filter(isPosition).map((position): [number, number] => [position[0], position[1]]);
  return ring.length >= 2 ? thinRing(ring, limit) : null;
}

/**
 * The outlines in a GeoJSON document, as lines: every ring of every Polygon
 * and MultiPolygon, and every LineString. Anything malformed is skipped rather
 * than thrown on: a bad feature must not take the 3D view down.
 */
export function boundaryLines(geojson: unknown, limit: number = MAX_RING_POINTS): SceneLine[] {
  const lines: SceneLine[] = [];
  const push = (candidate: unknown) => {
    const ring = ringFrom(candidate, limit);
    if (ring) lines.push(ring);
  };
  const visit = (geometry: unknown) => {
    if (!geometry || typeof geometry !== "object") return;
    const { type, coordinates, geometries } = geometry as { type?: unknown; coordinates?: unknown; geometries?: unknown };
    if (type === "GeometryCollection" && Array.isArray(geometries)) geometries.forEach(visit);
    if (!Array.isArray(coordinates)) return;
    if (type === "LineString") push(coordinates);
    else if (type === "Polygon" || type === "MultiLineString") coordinates.forEach(push);
    else if (type === "MultiPolygon") coordinates.forEach((polygon) => Array.isArray(polygon) && polygon.forEach(push));
  };
  if (!geojson || typeof geojson !== "object") return lines;
  const root = geojson as { type?: unknown; features?: unknown; geometry?: unknown };
  if (root.type === "FeatureCollection" && Array.isArray(root.features)) {
    root.features.forEach((feature) => visit((feature as { geometry?: unknown } | null)?.geometry));
  } else if (root.type === "Feature") visit(root.geometry);
  else visit(root);
  return lines;
}
