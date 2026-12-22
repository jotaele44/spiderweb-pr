// MapLibre side of the pin information panel: which pins are under the
// pointer, where every rendered pin sits on screen, and the hover wiring.
import type * as maplibregl from "maplibre-gl";

import { choosePanelSide, pinPanelWidth } from "./pinInfoModel";
import type { PanelInsets, PanelSide, PinProperties, ScreenPoint } from "./pinInfoModel";
import type { PinItem } from "./usePinPanel";

/**
 * The parts of a rendered feature the panel reads. MapLibre's own
 * MapGeoJSONFeature satisfies it; tests pass plain objects.
 */
export interface PinFeature {
  id?: string | number;
  layer?: { id: string };
  geometry?: { type: string; coordinates?: unknown };
  properties?: PinProperties | null;
}

interface PointLike {
  x: number;
  y: number;
}

function pointCoordinates(feature: PinFeature | null | undefined): [number, number] | null {
  if (feature?.geometry?.type !== "Point") return null;
  const coordinates = feature.geometry.coordinates;
  return Array.isArray(coordinates) ? (coordinates as [number, number]) : null;
}

// The properties MapLibre returns for a feature, keys sorted so the copies one
// feature leaves in neighbouring tiles read the same.
function propertiesKey(properties: PinProperties | null | undefined): string {
  if (!properties || typeof properties !== "object") return "";
  try {
    return JSON.stringify(properties, Object.keys(properties).sort());
  } catch {
    return "";
  }
}

// One key per source feature. Without a feature id, features that share a
// point (many records can sit on one place) are told apart by their properties,
// so they stay separate pins while a feature's own tile copies still collapse.
function featureKey(feature: PinFeature | null | undefined): string {
  const coordinates = pointCoordinates(feature);
  const id = feature?.id;
  const clusterId = feature?.properties?.cluster_id;
  return [
    feature?.layer?.id ?? "",
    id ?? "",
    coordinates ? coordinates.join(",") : "",
    typeof clusterId === "string" || typeof clusterId === "number" ? clusterId : "",
    id == null && clusterId == null ? propertiesKey(feature?.properties) : "",
  ].join("|");
}

function presentLayers(map: maplibregl.Map, layers: readonly string[]): string[] {
  return layers.filter((id) => {
    try {
      return Boolean(map.getLayer(id));
    } catch {
      return false;
    }
  });
}

function unique<T extends PinFeature>(features: readonly T[] | null | undefined): T[] {
  const seen = new Set<string>();
  const out: T[] = [];
  for (const feature of features ?? []) {
    const key = featureKey(feature);
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(feature);
  }
  return out;
}

/** Every pin of `layers` under a screen point; overlapping pins all count. */
export function featuresAt(map: maplibregl.Map, point: PointLike, layers: readonly string[]): maplibregl.MapGeoJSONFeature[] {
  const ids = presentLayers(map, layers);
  if (!ids.length) return [];
  try {
    return unique(map.queryRenderedFeatures([point.x, point.y], { layers: ids }));
  } catch {
    return [];
  }
}

/** Screen position of every rendered pin; a cluster weighs its point count. */
export function renderedPinPoints(map: maplibregl.Map, layers: readonly string[]): ScreenPoint[] {
  const ids = presentLayers(map, layers);
  if (!ids.length) return [];
  let features: maplibregl.MapGeoJSONFeature[];
  try {
    features = unique(map.queryRenderedFeatures({ layers: ids }));
  } catch {
    return [];
  }
  const points: ScreenPoint[] = [];
  for (const feature of features) {
    const coordinates = pointCoordinates(feature);
    if (!coordinates) continue;
    let projected: PointLike;
    try {
      projected = map.project(coordinates);
    } catch {
      continue;
    }
    const count = Number((feature.properties as PinProperties | null | undefined)?.point_count);
    points.push({ x: projected.x, y: projected.y, weight: Number.isFinite(count) && count > 0 ? count : 1 });
  }
  return points;
}

/** Size of the map's own box, which the insets are measured against. */
export function mapSize(map: maplibregl.Map): { width: number; height: number } {
  const element = map.getContainer() as HTMLElement | null | undefined;
  return { width: element?.clientWidth ?? 0, height: element?.clientHeight ?? 0 };
}

export interface PinHoverEvent {
  features: maplibregl.MapGeoJSONFeature[];
  point: PointLike;
}

export interface PinHoverOptions {
  layers: readonly string[];
  onHover?: (event: PinHoverEvent) => void;
  onLeave?: () => void;
  onMove?: (event: maplibregl.MapMouseEvent) => void;
  isLocked?: () => boolean;
}

/**
 * Hover wiring for pin layers. `onHover({ features, point })` fires as soon as
 * the pointer reaches a pin (and again when it moves onto a different one);
 * `onLeave()` when it leaves; `onMove(event)` for every pointer move over the
 * map, so the panel can tell the pointer is travelling towards it. Returns the
 * function that removes every handler.
 *
 * While `isLocked()` holds nothing is reported, and the pin under the pointer
 * is forgotten, so the first move once the lock lifts reports it again.
 */
export function bindPinHover(map: maplibregl.Map, { layers, onHover, onLeave, onMove, isLocked = () => false }: PinHoverOptions): () => void {
  let lastKey: string | null = null;
  const hover = (event: maplibregl.MapLayerMouseEvent) => {
    if (isLocked()) {
      lastKey = null;
      return;
    }
    const features = featuresAt(map, event.point, layers);
    if (!features.length) return;
    const key = features.map(featureKey).join(";");
    if (key === lastKey) return;
    lastKey = key;
    onHover?.({ features, point: event.point });
  };
  const leave = () => {
    lastKey = null;
    onLeave?.();
  };
  const move = (event: maplibregl.MapMouseEvent) => onMove?.(event);
  for (const layer of layers) {
    map.on("mousemove", layer, hover);
    map.on("mouseleave", layer, leave);
  }
  map.on("mousemove", move);
  return () => {
    for (const layer of layers) {
      map.off("mousemove", layer, hover);
      map.off("mouseleave", layer, leave);
    }
    map.off("mousemove", move);
  };
}

/** Panel items for the pins under the pointer. Clusters are not locations. */
export function featuresToItems(
  features: readonly PinFeature[] | null | undefined,
  { layerLabels = {} }: { layerLabels?: Record<string, string> } = {},
): PinItem[] {
  return (features ?? [])
    .filter((feature) => !feature.properties?.cluster)
    .map((feature, i) => ({
      id: `${featureKey(feature)}#${i}`,
      layer: feature.layer ? (layerLabels[feature.layer.id] ?? null) : null,
      properties: feature.properties ?? {},
    }));
}

/**
 * The side of the map with fewer rendered pins for a panel about `layers`,
 * clear of the pin under `pointerX` where the panel (`mode` "preview" or
 * "full", `gap` from the frame's edge, as PinInfoPanel is given) allows.
 */
export function pinPanelSide(
  map: maplibregl.Map,
  layers: readonly string[],
  {
    insets = {},
    pointerX = null,
    mode = "preview",
    gap = 12,
  }: { insets?: PanelInsets; pointerX?: number | null; mode?: "preview" | "full"; gap?: number } = {},
): PanelSide {
  const size = mapSize(map);
  const panelWidth = pinPanelWidth({ width: size.width, insets, gap, mode });
  return choosePanelSide({ points: renderedPinPoints(map, layers), ...size, insets, pointerX, panelWidth, gap });
}
