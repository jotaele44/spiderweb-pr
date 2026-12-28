/**
 * Layer adapter: turns entries of the backend layer catalog
 * (gis-layer-catalog/1.0, GET /gis/catalog) into what the 2D map needs to draw
 * them — where the data is, and which MapLibre paint layers to add.
 *
 * It only reads catalog entries the backend already serves as GeoJSON under
 * /geo/. It adds no tile sources: vector-tile delivery stays the single
 * municipios source governed by the tile-delivery contract.
 */
import type * as maplibregl from "maplibre-gl";

import type { GisCatalog, GisCatalogLayer } from "../gis/gisApi";
import { layerStyle } from "./layerStyles";

/** What a layer's features are, as far as the catalog says. */
export type LayerShape = "polygon" | "point" | "mixed";

export interface LayerDef {
  id: string;
  title: string;
  category: string;
  shape: LayerShape;
  /** Path of the layer's GeoJSON, relative to the API base. */
  path: string;
  /** false when the backend reports no data file for the layer here. */
  dataAvailable: boolean | null;
  blockedReason: string | null;
  defaultOn: boolean;
  /** One of the layers the map draws even when the catalog cannot be read. */
  builtin: boolean;
}

export interface LayerGroup {
  category: string;
  layers: LayerDef[];
}

const builtin = (id: string, title: string, category: string, shape: LayerShape, defaultOn = false): LayerDef => ({
  id,
  title,
  category,
  shape,
  path: `/geo/${id}.geojson`,
  dataAvailable: null,
  blockedReason: null,
  defaultOn,
  builtin: true,
});

/** Drawn whether or not the catalog can be fetched, so the map never loses them. */
export const BUILTIN_LAYER_DEFS: readonly LayerDef[] = [
  builtin("municipios", "Municipios", "Administrative Geographies", "polygon", true),
  builtin("tracts", "Census tracts", "Administrative Geographies", "polygon"),
  builtin("places", "Places", "Administrative Geographies", "polygon"),
  builtin("barrios", "Barrios", "Administrative Geographies", "polygon"),
  builtin("gazetteer_pr_domestic_names", "Natural features", "Reference / Gazetteer", "point"),
];

const BUILTIN_IDS = new Set(BUILTIN_LAYER_DEFS.map((def) => def.id));
const GEO_PATH = /^\/geo\/[A-Za-z0-9_]+\.geojson$/;

export function shapeOf(geometryTypes: readonly string[]): LayerShape {
  if (geometryTypes.length === 0) return "mixed";
  if (geometryTypes.every((type) => type === "Polygon" || type === "MultiPolygon")) return "polygon";
  if (geometryTypes.every((type) => type === "Point" || type === "MultiPoint")) return "point";
  return "mixed";
}

/**
 * The catalog entry as a drawable layer, or null when this adapter cannot draw
 * it: not GeoJSON, blocked, or a URL that is not one of the backend's own
 * /geo/ files (the URL comes from a response, so it is checked, not trusted).
 */
export function layerDefFromCatalog(layer: GisCatalogLayer): LayerDef | null {
  const source = layer.source;
  if (source?.kind !== "geojson" || !source.url || !GEO_PATH.test(source.url)) return null;
  if (layer.status === "blocked") return null;
  return {
    id: layer.layer_id,
    title: layer.title,
    category: layer.category,
    shape: shapeOf(layer.geometry_types),
    path: source.url,
    dataAvailable: layer.data_available ?? null,
    blockedReason: layer.blocked_reason ?? null,
    defaultOn: false,
    builtin: false,
  };
}

/**
 * Every layer the map can offer: the built-in ones first, then the rest of
 * the catalog. With no catalog (backend down, or still loading) it is the
 * built-in list alone. Built-in layers keep their own titles and defaults and
 * take only availability from the catalog.
 */
export function layerDefs(catalog: GisCatalog | null): LayerDef[] {
  const byId = new Map((catalog?.layers ?? []).map((layer) => [layer.layer_id, layer]));
  const defs: LayerDef[] = BUILTIN_LAYER_DEFS.map((def) => {
    const entry = byId.get(def.id);
    return entry ? { ...def, dataAvailable: entry.data_available ?? null, blockedReason: entry.blocked_reason ?? null } : def;
  });
  for (const layer of catalog?.layers ?? []) {
    if (BUILTIN_IDS.has(layer.layer_id)) continue;
    const def = layerDefFromCatalog(layer);
    if (def) defs.push(def);
  }
  return defs;
}

/** Layers grouped by catalog category, in first-seen order. */
export function groupLayers(defs: readonly LayerDef[]): LayerGroup[] {
  const groups = new Map<string, LayerDef[]>();
  for (const def of defs) {
    const group = groups.get(def.category);
    if (group) group.push(def);
    else groups.set(def.category, [def]);
  }
  return [...groups].map(([category, layers]) => ({ category, layers }));
}

export function sourceIdFor(layerId: string): string {
  return `geo-${layerId}`;
}

const PAINT_SUFFIXES = ["circle", "line", "fill"] as const;

/**
 * Add the paint layers for one source. A layer of unknown geometry gets all
 * three kinds, each filtered to its own geometry type, so whatever the file
 * holds is drawn.
 */
export function addPaintLayers(
  map: maplibregl.Map,
  layer: Pick<LayerDef, "id" | "shape">,
  sourceId: string,
  sourceLayer?: string,
): void {
  const style = layerStyle(layer.id);
  const common = sourceLayer ? { source: sourceId, "source-layer": sourceLayer } : { source: sourceId };
  const mixed = layer.shape === "mixed";
  if (layer.shape !== "point") {
    map.addLayer({
      id: `${sourceId}-fill`,
      type: "fill",
      ...common,
      ...(mixed ? { filter: ["==", "$type", "Polygon"] } : {}),
      paint: { "fill-color": style.color, "fill-opacity": style.fillOpacity },
    });
    map.addLayer({
      id: `${sourceId}-line`,
      type: "line",
      ...common,
      ...(mixed ? { filter: ["!=", "$type", "Point"] } : {}),
      layout: { "line-join": "round", "line-cap": "round" },
      paint: { "line-color": style.color, "line-width": mixed ? 1.2 : 0.8, "line-opacity": mixed ? 0.8 : 0.6 },
    });
  }
  if (layer.shape !== "polygon") {
    map.addLayer({
      id: `${sourceId}-circle`,
      type: "circle",
      ...common,
      ...(mixed ? { filter: ["==", "$type", "Point"] } : {}),
      paint: {
        "circle-radius": style.circleRadius,
        "circle-color": style.color,
        "circle-opacity": 0.75,
        "circle-stroke-color": "#0b1220",
        "circle-stroke-width": 0.5,
      },
    });
  }
}

export function removePaintLayers(map: maplibregl.Map, sourceId: string): void {
  for (const suffix of PAINT_SUFFIXES) {
    if (map.getLayer(`${sourceId}-${suffix}`)) map.removeLayer(`${sourceId}-${suffix}`);
  }
}
