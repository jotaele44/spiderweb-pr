/**
 * Typed client for the backend /gis/* API (docs/GIS_VIEWER_API.md).
 * Contracts: schemas/gis_layer_catalog_v1.schema.json, gis_query_v1.schema.json.
 */
import type { Feature, Polygon } from "geojson";

export type QueryMode = "point" | "radius" | "bbox" | "polygon";

export interface GisCatalogLayer {
  layer_id: string;
  title: string;
  category: string;
  group: string | null;
  access_default: "PUBLIC" | "RESTRICTED" | "OBSERVE_ONLY" | null;
  status: "active" | "deferred" | "blocked";
  geometry_types: string[];
  min_zoom: number | null;
  max_zoom: number | null;
  identify_fields: string[];
  search_fields: string[];
  query_modes: QueryMode[];
  temporal_field: string | null;
  exportable: boolean;
  data_available?: boolean;
  /** Where the layer's data is served from, when the backend serves it. */
  source?: { kind: string; url: string | null; source_layer: string | null } | null;
  default_visible?: boolean;
  blocked_reason?: string | null;
}

export interface GisCatalog {
  contract_version: "gis-layer-catalog/1.0";
  producer_repo: string;
  layers: GisCatalogLayer[];
}

export interface IdentifyHit {
  layer_id: string;
  feature_id: string | null;
  distance_m: number;
  properties: Record<string, unknown>;
  anchor: [number, number] | null;
  bbox: [number, number, number, number] | null;
}

export interface IdentifyResponse {
  point: { lon: number; lat: number };
  tolerance_m: number;
  hits: IdentifyHit[];
  location: Record<string, unknown>;
  evidence_state: "COMPUTED";
}

export interface SearchHit {
  kind: "feature" | "coordinate";
  layer_id: string | null;
  feature_id: string | null;
  label: string;
  field: string | null;
  rank: number;
  anchor: [number, number] | null;
  bbox: [number, number, number, number] | null;
}

export interface QueryLayerResult {
  layer_id: string;
  matched_count: number;
  returned_count: number;
  excluded_count: number;
  truncated: boolean;
  error: string | null;
  features: Feature[];
}

export interface QueryResponse {
  contract_version: "gis-query/1.0";
  layers: QueryLayerResult[];
  total_matched: number;
  summary: Record<string, unknown>;
  evidence_state: "COMPUTED";
}

/** The area forms of gis-query/1.0 (schemas/gis_query_v1.schema.json). */
export type QueryGeometry =
  | { type: "radius"; lat: number; lon: number; radius_m: number }
  | { type: "bbox"; west: number; south: number; east: number; north: number }
  | { type: "polygon"; geojson: Polygon };

/**
 * The switched-on layers a backend question may name: only ids the catalog
 * lists, and not ones it reports as having no data. A catalog that does not
 * report availability is read the way the backend reads it, as available.
 */
export function backendQueryLayers(catalog: GisCatalog | null, switchedOn: Readonly<Record<string, boolean>>): string[] {
  return (catalog?.layers ?? [])
    .filter((layer) => switchedOn[layer.layer_id] && layer.data_available !== false)
    .map((layer) => layer.layer_id);
}

/** Why identify did not run: nothing is switched on to ask about. */
export const NO_IDENTIFY_LAYERS = "Switch on at least one catalog layer to identify.";

export interface GisClient {
  catalog(signal?: AbortSignal): Promise<GisCatalog>;
  identify(lon: number, lat: number, layers: string[], toleranceM?: number): Promise<IdentifyResponse>;
  search(query: string, signal?: AbortSignal): Promise<SearchHit[]>;
  query(geometry: QueryGeometry, layers: string[]): Promise<QueryResponse>;
  exportQuery(geometry: QueryGeometry, layers: string[], format: "geojson" | "csv"): Promise<Blob>;
  queryPolygon(polygon: Feature<Polygon>, layers: string[]): Promise<QueryResponse>;
  exportPolygon(polygon: Feature<Polygon>, layers: string[], format: "geojson" | "csv"): Promise<Blob>;
}

async function readJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = `${detail}: ${body.detail}`;
    } catch { /* non-JSON error body */ }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function queryBody(geometry: QueryGeometry, layers: string[]) {
  return { contract_version: "gis-query/1.0", geometry, layers };
}

export function polygonQueryBody(polygon: Feature<Polygon>, layers: string[]) {
  return queryBody({ type: "polygon", geojson: polygon.geometry }, layers);
}

/**
 * A map view as a bbox query. Returns null when the view cannot be one box in
 * the contract's range: it spans the antimeridian or is not finite.
 */
export function bboxGeometry(west: number, south: number, east: number, north: number): QueryGeometry | null {
  if (![west, south, east, north].every(Number.isFinite)) return null;
  if (west < -180 || east > 180 || west >= east || south >= north) return null;
  return { type: "bbox", west, south: Math.max(-90, south), east, north: Math.min(90, north) };
}

export function createGisClient(apiBase: string, fetchImpl: typeof fetch = fetch): GisClient {
  const post = (path: string, body: unknown) =>
    fetchImpl(`${apiBase}${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  return {
    async catalog(signal) {
      return readJson<GisCatalog>(await fetchImpl(`${apiBase}/gis/catalog`, { signal }));
    },
    async identify(lon, lat, layers, toleranceM = 25) {
      // The backend reads a missing `layers` as "every layer with data", so an
      // empty list is refused here rather than sent as a wider question.
      if (layers.length === 0) throw new Error(NO_IDENTIFY_LAYERS);
      const params = new URLSearchParams({ lon: String(lon), lat: String(lat), tol_m: String(toleranceM) });
      params.set("layers", layers.join(","));
      return readJson<IdentifyResponse>(await fetchImpl(`${apiBase}/gis/identify?${params.toString()}`));
    },
    async search(query, signal) {
      const params = new URLSearchParams({ q: query });
      const body = await readJson<{ hits: SearchHit[] }>(await fetchImpl(`${apiBase}/gis/search?${params.toString()}`, { signal }));
      return body.hits;
    },
    async query(geometry, layers) {
      return readJson<QueryResponse>(await post("/gis/query", queryBody(geometry, layers)));
    },
    async exportQuery(geometry, layers, format) {
      const response = await post("/gis/export", { ...queryBody(geometry, layers), format });
      if (!response.ok) await readJson<never>(response);
      return response.blob();
    },
    queryPolygon(polygon, layers) {
      return this.query({ type: "polygon", geojson: polygon.geometry }, layers);
    },
    exportPolygon(polygon, layers, format) {
      return this.exportQuery({ type: "polygon", geojson: polygon.geometry }, layers, format);
    },
  };
}
