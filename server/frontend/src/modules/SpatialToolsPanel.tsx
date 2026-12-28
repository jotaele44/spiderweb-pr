import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useRef, useState } from "react";
import type { MutableRefObject } from "react";
import * as maplibregl from "maplibre-gl";
import { featureCollection, point } from "@turf/helpers";
import type { Feature, FeatureCollection, GeoJsonProperties, Point, Polygon } from "geojson";
import turfLength from "@turf/length";
import turfDistance from "@turf/distance";
import turfCircle from "@turf/circle";
import booleanPointInPolygon from "@turf/boolean-point-in-polygon";
import turfNearestPoint from "@turf/nearest-point";
import { bboxGeometry, type GisClient, type IdentifyResponse, type QueryGeometry, type QueryResponse } from "../spatial/gis/gisApi";
import { drawPolygonCollection, formatArea, polygonFromVertices, polygonProblem, ringAreaM2 } from "../spatial/gis/measure";
import { googleMapsPointUrl, googleStreetViewUrl } from "../spatial/gis/externalLinks";
import { downloadBlob } from "../spatial/gis/printMap";

/** How the area of a backend query is given. */
export type QueryArea = "polygon" | "view" | "radius";
export const QUERY_RADII_KM = [0.5, 1, 5, 10, 25];

export type ToolMode = "off" | "measure" | "area" | "buffer" | "nearest" | "identify" | "query";
const CLIENT_MODES: ToolMode[] = ["off", "measure", "area", "buffer", "nearest"];
const SERVER_MODES: ToolMode[] = ["identify", "query"];

/**
 * Backend-backed tools (identify, polygon query/export) — present only when the
 * host passes a GIS client. `activeLayers` returns the catalog layer ids the
 * user currently has switched on; queries run against exactly those.
 */
export interface SpatialToolsGisOptions {
  client: GisClient;
  activeLayers: () => string[];
  exportable: (layerId: string) => boolean;
}

type RemoteState<T> =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; data: T }
  | { status: "error"; message: string };
type Position = [number, number];

interface QueryEvidence {
  candidateCount: number;
  excludedCount: number;
  identityEffect: "NONE";
  origin: Position;
  sourceError: string | null;
  state: "PASS" | "FAIL" | "CANDIDATE_NOT_IDENTITY" | "UNRESOLVED";
  targetKey: string;
}

type BufferResult = QueryEvidence & {
  count: number;
  radiusKm: number;
};

type NearestResult = QueryEvidence & {
  candidateLabel?: string;
  distanceKm?: number;
  properties?: GeoJsonProperties;
};

const MEASURE_SOURCE = "tool-measure-line";
const BUFFER_SOURCE = "tool-buffer-circle";
const NEAREST_SOURCE = "tool-nearest-highlight";
const DRAW_SOURCE = "tool-draw-polygon";
const BUFFER_RADII_KM = [1, 5, 10, 25];
const EMPTY_COLLECTION: FeatureCollection = { type: "FeatureCollection", features: [] };

function finitePosition(coordinates: unknown): coordinates is Position {
  return Array.isArray(coordinates)
    && coordinates.length >= 2
    && Number.isFinite(coordinates[0])
    && Number.isFinite(coordinates[1]);
}

export function pointCandidateSet(features: Feature[] = []) {
  const points: Feature<Point>[] = [];
  let excludedCount = 0;
  for (const candidate of features) {
    if (candidate.geometry?.type === "Point" && finitePosition(candidate.geometry.coordinates)) {
      points.push(candidate as Feature<Point>);
    } else {
      excludedCount += 1;
    }
  }
  return { features: points, excludedCount };
}

export function measureFeatureCollection(coordinates: Position[]): FeatureCollection {
  const validCoordinates = coordinates.filter(finitePosition);
  const features: Feature[] = validCoordinates.map((coordinate) => point(coordinate));
  if (validCoordinates.length >= 2) {
    features.unshift({
      type: "Feature",
      properties: {},
      geometry: { type: "LineString", coordinates: validCoordinates },
    });
  }
  return featureCollection(features);
}

export function bufferPointCandidates(origin: Position, radiusKm: number, candidates: Feature[] = []) {
  if (!finitePosition(origin) || !Number.isFinite(radiusKm) || radiusKm <= 0) return null;
  const candidateSet = pointCandidateSet(candidates);
  const polygon = turfCircle(point(origin), radiusKm, { steps: 64, units: "kilometers" });
  const matches = candidateSet.features.filter((candidate) => booleanPointInPolygon(candidate, polygon));
  return { polygon, matches, ...candidateSet };
}

export function nearestPointCandidate(origin: Position, candidates: Feature[] = []) {
  if (!finitePosition(origin)) return null;
  const candidateSet = pointCandidateSet(candidates);
  if (candidateSet.features.length === 0) {
    return { nearest: null, distanceKm: null, ...candidateSet };
  }
  const queryPoint = point(origin);
  const nearest = turfNearestPoint(queryPoint, featureCollection(candidateSet.features));
  return {
    nearest,
    distanceKm: turfDistance(queryPoint, nearest, { units: "kilometers" }),
    ...candidateSet,
  };
}

function ensureLineSource(map: maplibregl.Map, id: string, color: string) {
  if (!map.getSource(id)) {
    map.addSource(id, { type: "geojson", data: EMPTY_COLLECTION });
    map.addLayer({
      id: `${id}-line`,
      type: "line",
      source: id,
      layout: { "line-join": "round", "line-cap": "round" },
      paint: { "line-color": color, "line-width": 2 },
    });
    map.addLayer({
      id: `${id}-points`,
      type: "circle",
      source: id,
      filter: ["==", ["geometry-type"], "Point"],
      paint: { "circle-radius": 4, "circle-color": color },
    });
  }
}

function ensureFillSource(map: maplibregl.Map, id: string, color: string) {
  if (!map.getSource(id)) {
    map.addSource(id, { type: "geojson", data: EMPTY_COLLECTION });
    map.addLayer({
      id: `${id}-fill`,
      type: "fill",
      source: id,
      paint: { "fill-color": color, "fill-opacity": 0.15 },
    });
    map.addLayer({
      id: `${id}-outline`,
      type: "line",
      source: id,
      paint: { "line-color": color, "line-width": 1.5 },
    });
  }
}

function setSourceData(map: maplibregl.Map | null, id: string, data: FeatureCollection) {
  if (!map) return;
  // eslint-disable-next-line @typescript-eslint/no-unnecessary-type-assertion
  const source = map.getSource(id) as maplibregl.GeoJSONSource | undefined;
  // GeoJSON source updates are asynchronous. Hide the previous polygon fill
  // immediately when the current drawn ring is invalid or cleared.
  if (id === DRAW_SOURCE && map.getLayer(`${id}-fill`)) {
    const visibility = data.features.some(f => f.geometry.type === "Polygon") ? "visible" : "none";
    map.setLayoutProperty(`${id}-fill`, "visibility", visibility);
  }
  void source?.setData(data);
}

function readTarget(targets: Record<string, () => Feature[]>, targetKey: string) {
  try {
    const value = targets[targetKey]?.();
    return { candidates: Array.isArray(value) ? value : [], sourceError: null };
  } catch (error) {
    return { candidates: [], sourceError: error instanceof Error ? error.message : String(error) };
  }
}

function candidateLabel(properties: GeoJsonProperties) {
  if (!properties) return "unnamed candidate";
  for (const key of ["asset_id", "event_id", "alert_id", "id", "name"]) {
    const value = properties[key] as unknown;
    if (typeof value === "string" || typeof value === "number") return String(value);
  }
  return "unnamed candidate";
}

export function useSpatialTools(opts: {
  mapRef: MutableRefObject<maplibregl.Map | null>;
  mapReady: boolean;
  /** True only while the host exposes this tool panel on the active 2D map. */
  active?: boolean;
  targets: Record<string, () => Feature[]>;
  interactionLockRef: MutableRefObject<boolean>;
  gis?: SpatialToolsGisOptions;
}) {
  const { gis, interactionLockRef, mapRef, mapReady, targets, active = true } = opts;
  const targetKeys = Object.keys(targets);
  const [mode, setMode] = useState<ToolMode>("off");
  const [targetKey, setTargetKey] = useState(targetKeys[0] ?? "");
  const [measurePoints, setMeasurePoints] = useState<Position[]>([]);
  const [bufferCenter, setBufferCenter] = useState<Position | null>(null);
  const [bufferRadiusKm, setBufferRadiusKm] = useState(5);
  const [bufferResult, setBufferResult] = useState<BufferResult | null>(null);
  const [nearestOrigin, setNearestOrigin] = useState<Position | null>(null);
  const [nearestResult, setNearestResult] = useState<NearestResult | null>(null);
  const [drawVertices, setDrawVertices] = useState<Position[]>([]);
  const [identifyState, setIdentifyState] = useState<RemoteState<IdentifyResponse>>({ status: "idle" });
  const [queryState, setQueryState] = useState<RemoteState<QueryResponse>>({ status: "idle" });
  const [exportError, setExportError] = useState<string | null>(null);
  const [queryArea, setQueryAreaState] = useState<QueryArea>("polygon");
  const [queryCenter, setQueryCenter] = useState<Position | null>(null);
  const [queryRadiusKm, setQueryRadiusKmState] = useState(1);
  // The geometry of the last query that was run: an export must cover exactly
  // the area whose counts are on screen, even if the map has moved since.
  const [queriedGeometry, setQueriedGeometry] = useState<QueryGeometry | null>(null);
  // One generation for the currently admitted read-only request and its
  // exports. Late completions must not revive cleared or superseded results.
  const requestGeneration = useRef(0);
  const scopeKey = JSON.stringify((gis?.activeLayers() ?? []).map((id) => [id, gis?.exportable(id) ?? false]));

  const invalidateRemote = () => {
    requestGeneration.current += 1;
    setIdentifyState({ status: "idle" });
    setQueryState({ status: "idle" });
    setQueriedGeometry(null);
    setExportError(null);
  };

  // Reset rendered state synchronously when the host changes its binding;
  // do not expose one render of results from a previous view or catalog.
  const usable = active && mapReady;
  const [binding, setBinding] = useState({ scopeKey, client: gis?.client, usable });
  if (binding.scopeKey !== scopeKey || binding.client !== gis?.client || binding.usable !== usable) {
    setBinding({ scopeKey, client: gis?.client, usable });
    setIdentifyState({ status: "idle" });
    setQueryState({ status: "idle" });
    setQueriedGeometry(null);
    setExportError(null);
    if (!usable) {
      setMode("off");
      setMeasurePoints([]);
      setBufferCenter(null);
      setBufferResult(null);
      setNearestOrigin(null);
      setNearestResult(null);
      setDrawVertices([]);
      setQueryCenter(null);
    }
  }
  // Commit-time invalidation protects pending asynchronous work; the JSX
  // state above is already retired. The map is an external imperative sink.
  useLayoutEffect(() => {
    requestGeneration.current += 1;
    if (!usable) {
      const map = mapRef.current;
      for (const id of [MEASURE_SOURCE, BUFFER_SOURCE, NEAREST_SOURCE, DRAW_SOURCE]) {
        setSourceData(map, id, EMPTY_COLLECTION);
      }
    }
  }, [scopeKey, gis?.client, usable, mapRef]);
  // Unmount also revokes any pending completion or local file download.
  useLayoutEffect(() => () => { requestGeneration.current += 1; }, []);

  useLayoutEffect(() => {
    interactionLockRef.current = active && mapReady && mode !== "off";
    return () => {
      interactionLockRef.current = false;
    };
  }, [interactionLockRef, mode, active, mapReady]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    function setup() {
      if (!map) return;
      ensureLineSource(map, MEASURE_SOURCE, "#facc15");
      ensureFillSource(map, BUFFER_SOURCE, "#38bdf8");
      ensureLineSource(map, NEAREST_SOURCE, "#f472b6");
      ensureFillSource(map, DRAW_SOURCE, "#a3e635");
      if (!map.getLayer(`${DRAW_SOURCE}-points`)) {
        map.addLayer({
          id: `${DRAW_SOURCE}-points`,
          type: "circle",
          source: DRAW_SOURCE,
          filter: ["==", ["geometry-type"], "Point"],
          paint: { "circle-radius": 4, "circle-color": "#a3e635" },
        });
      }
    }
    if (map.isStyleLoaded()) setup();
    else map.once("styledata", setup);
    return () => { map.off("styledata", setup); };
  }, [mapRef, mapReady]);

  const clearAll = () => {
    setMeasurePoints([]);
    setBufferCenter(null);
    setBufferResult(null);
    setNearestOrigin(null);
    setNearestResult(null);
    setDrawVertices([]);
    invalidateRemote();
    setQueryCenter(null);
    const map = mapRef.current;
    setSourceData(map, MEASURE_SOURCE, EMPTY_COLLECTION);
    setSourceData(map, BUFFER_SOURCE, EMPTY_COLLECTION);
    setSourceData(map, NEAREST_SOURCE, EMPTY_COLLECTION);
    setSourceData(map, DRAW_SOURCE, EMPTY_COLLECTION);
  };

  const runIdentify = useCallback((lngLat: Position) => {
    if (!gis || !active || !mapReady) return;
    const generation = ++requestGeneration.current;
    setIdentifyState({ status: "loading" });
    gis.client
      .identify(lngLat[0], lngLat[1], gis.activeLayers())
      .then((data) => { if (requestGeneration.current === generation) setIdentifyState({ status: "ready", data }); })
      .catch((error: unknown) => { if (requestGeneration.current === generation) setIdentifyState({ status: "error", message: error instanceof Error ? error.message : String(error) }); });
  }, [gis, active, mapReady]);

  /** The area the query would cover right now, or why there is none yet. */
  const currentQueryGeometry = (): { geometry: QueryGeometry } | { problem: string } => {
    if (queryArea === "polygon") {
      const polygon = polygonFromVertices(drawVertices);
      return polygon ? { geometry: { type: "polygon", geojson: polygon.geometry } } : { problem: polygonProblem(drawVertices) ?? "Invalid polygon." };
    }
    if (queryArea === "radius") {
      if (!queryCenter) return { problem: "Click the map to set the centre." };
      return { geometry: { type: "radius", lon: queryCenter[0], lat: queryCenter[1], radius_m: queryRadiusKm * 1000 } };
    }
    const bounds = mapRef.current?.getBounds();
    const geometry = bounds ? bboxGeometry(bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()) : null;
    return geometry ? { geometry } : { problem: "The current view cannot be queried as one box." };
  };

  const runAreaQuery = () => {
    if (!gis || !active || !mapReady) return;
    const generation = ++requestGeneration.current;
    setQueriedGeometry(null);
    setExportError(null);
    const area = currentQueryGeometry();
    if ("problem" in area) {
      setQueryState({ status: "error", message: area.problem });
      return;
    }
    const layers = gis.activeLayers();
    if (layers.length === 0) {
      setQueryState({ status: "error", message: "Switch on at least one catalog layer to query." });
      return;
    }
    setQueryState({ status: "loading" });
    setExportError(null);
    setQueriedGeometry(area.geometry);
    gis.client
      .query(area.geometry, layers)
      .then((data) => { if (requestGeneration.current === generation) setQueryState({ status: "ready", data }); })
      .catch((error: unknown) => { if (requestGeneration.current === generation) setQueryState({ status: "error", message: error instanceof Error ? error.message : String(error) }); });
  };

  const exportAreaQuery = (format: "geojson" | "csv") => {
    if (!gis || !active || !mapReady || !queriedGeometry || queryState.status !== "ready") return;
    const generation = requestGeneration.current;
    const layers = queryState.data.layers.filter((layer) => !layer.error && gis.exportable(layer.layer_id)).map((layer) => layer.layer_id);
    if (layers.length === 0) {
      setExportError("None of the queried layers is exportable (only PUBLIC layers are).");
      return;
    }
    setExportError(null);
    gis.client
      .exportQuery(queriedGeometry, layers, format)
      .then((blob) => {
        if (requestGeneration.current === generation) downloadBlob(blob, `gis-export.${format === "csv" ? "csv" : "geojson"}`);
      })
      .catch((error: unknown) => { if (requestGeneration.current === generation) setExportError(error instanceof Error ? error.message : String(error)); });
  };

  const showQueryCircle = (center: Position | null, radiusKm: number) => {
    const shape = center ? turfCircle(point(center), radiusKm, { steps: 64, units: "kilometers" }) : null;
    setSourceData(mapRef.current, DRAW_SOURCE, shape && center ? featureCollection<Polygon | Point>([shape, point(center)]) : EMPTY_COLLECTION);
  };

  const setQueryArea = (next: QueryArea) => {
    setQueryAreaState(next);
    setDrawVertices([]);
    setQueryCenter(null);
    invalidateRemote();
    setSourceData(mapRef.current, DRAW_SOURCE, EMPTY_COLLECTION);
  };

  const setQueryRadiusKm = (next: number) => {
    setQueryRadiusKmState(next);
    invalidateRemote();
    showQueryCircle(queryCenter, next);
  };

  const setModeAndReset = (next: ToolMode) => {
    clearAll();
    setMode(next);
  };

  const runBuffer = useCallback((origin: Position, radiusKm: number, selectedTargetKey: string) => {
    const { candidates, sourceError } = readTarget(targets, selectedTargetKey);
    const analysis = bufferPointCandidates(origin, radiusKm, candidates);
    if (!analysis) return;
    setSourceData(mapRef.current, BUFFER_SOURCE, featureCollection([analysis.polygon]));
    setBufferResult({
      count: analysis.matches.length,
      candidateCount: analysis.features.length,
      excludedCount: analysis.excludedCount,
      identityEffect: "NONE",
      origin,
      radiusKm,
      sourceError,
      state: sourceError ? "FAIL" : "PASS",
      targetKey: selectedTargetKey,
    });
  }, [mapRef, targets]);

  const runNearest = useCallback((origin: Position, selectedTargetKey: string) => {
    const { candidates, sourceError } = readTarget(targets, selectedTargetKey);
    const analysis = nearestPointCandidate(origin, candidates);
    if (!analysis?.nearest) {
      setSourceData(mapRef.current, NEAREST_SOURCE, EMPTY_COLLECTION);
      setNearestResult({
        candidateCount: analysis?.features.length ?? 0,
        excludedCount: analysis?.excludedCount ?? 0,
        identityEffect: "NONE",
        origin,
        sourceError,
        state: sourceError ? "FAIL" : "UNRESOLVED",
        targetKey: selectedTargetKey,
      });
      return;
    }
    const connector: Feature = {
      type: "Feature",
      properties: {},
      geometry: { type: "LineString", coordinates: [origin, analysis.nearest.geometry.coordinates] },
    };
    setSourceData(mapRef.current, NEAREST_SOURCE, featureCollection([connector, analysis.nearest]));
    setNearestResult({
      candidateCount: analysis.features.length,
      candidateLabel: candidateLabel(analysis.nearest.properties),
      distanceKm: analysis.distanceKm,
      excludedCount: analysis.excludedCount,
      identityEffect: "NONE",
      origin,
      properties: analysis.nearest.properties,
      sourceError,
      state: sourceError ? "FAIL" : "CANDIDATE_NOT_IDENTITY",
      targetKey: selectedTargetKey,
    });
  }, [mapRef, targets]);

  const setTargetAndRecompute = (nextTargetKey: string) => {
    setTargetKey(nextTargetKey);
    if (mode === "buffer" && bufferCenter) runBuffer(bufferCenter, bufferRadiusKm, nextTargetKey);
    if (mode === "nearest" && nearestOrigin) runNearest(nearestOrigin, nextTargetKey);
  };

  const setRadiusAndRecompute = (nextRadiusKm: number) => {
    setBufferRadiusKm(nextRadiusKm);
    if (bufferCenter) runBuffer(bufferCenter, nextRadiusKm, targetKey);
  };

  const onMapClick = useEffectEvent((map: maplibregl.Map, event: maplibregl.MapMouseEvent) => {
    if (!active || !mapReady || mode === "off") return;
    const lngLat: Position = [event.lngLat.lng, event.lngLat.lat];
    if (!finitePosition(lngLat)) return;

    if (mode === "query" && queryArea === "view") return;
    if (mode === "query" && queryArea === "radius") {
      setQueryCenter(lngLat);
      invalidateRemote();
      showQueryCircle(lngLat, queryRadiusKm);
      return;
    }
    if (mode === "area" || mode === "query") {
      setDrawVertices((previous) => {
        const next = [...previous, lngLat];
        setSourceData(map, DRAW_SOURCE, drawPolygonCollection(next));
        return next;
      });
      if (mode === "query") invalidateRemote();
      return;
    }
    if (mode === "identify") {
      runIdentify(lngLat);
      return;
    }
    if (mode === "measure") {
      setMeasurePoints((previous) => {
        const next = [...previous, lngLat];
        setSourceData(map, MEASURE_SOURCE, measureFeatureCollection(next));
        return next;
      });
      return;
    }
    if (mode === "buffer") {
      setBufferCenter(lngLat);
      runBuffer(lngLat, bufferRadiusKm, targetKey);
      return;
    }
    if (mode === "nearest") {
      setNearestOrigin(lngLat);
      runNearest(lngLat, targetKey);
    }
  });

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const onClick = (event: maplibregl.MapMouseEvent) => onMapClick(map, event);
    map.on("click", onClick);
    return () => {
      map.off("click", onClick);
    };
  }, [mapRef, mapReady]);

  const measureLengthKm = measurePoints.length >= 2
    ? turfLength({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: measurePoints } }, { units: "kilometers" })
    : 0;

  const drawAreaM2 = polygonProblem(drawVertices) === null ? ringAreaM2(drawVertices) : 0;

  return {
    mode,
    setMode: setModeAndReset,
    gisEnabled: Boolean(gis),
    exportable: gis?.exportable ?? (() => false),
    drawVertices,
    drawAreaM2,
    identifyState,
    queryState,
    exportError,
    queryArea,
    setQueryArea,
    queryCenter,
    queryRadiusKm,
    setQueryRadiusKm,
    runAreaQuery,
    exportAreaQuery,
    targetKey,
    setTargetKey: setTargetAndRecompute,
    targetKeys,
    measurePoints,
    measureLengthKm,
    bufferRadiusKm,
    setBufferRadiusKm: setRadiusAndRecompute,
    bufferResult,
    nearestResult,
    clearAll,
  };
}

function EvidenceReadout({ result }: { result: QueryEvidence }) {
  return (
    <div className="tools-readout">
      <p>Target: <strong>{result.targetKey}</strong> · valid {result.candidateCount} · excluded malformed {result.excludedCount}</p>
      <p>Query: {result.origin.map((value) => value.toFixed(5)).join(", ")}</p>
      <p>Discovery only · identity effect <strong>{result.identityEffect}</strong> · state {result.state}</p>
      {result.sourceError && <p role="alert">Target error: {result.sourceError}</p>}
    </div>
  );
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "object") return JSON.stringify(value);
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") return value.toString();
  return "—";
}

/** Location-context values: boundary {name,id}, grid lookup {status,cell_ids}, or null. */
function locationText(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (typeof value !== "object") return formatValue(value);
  const record = value as Record<string, unknown>;
  if (Array.isArray(record.cell_ids)) {
    const cells = record.cell_ids as unknown[];
    return cells.length ? `${cells.map(String).join(", ")} (${formatValue(record.binding)})` : formatValue(record.status);
  }
  if ("name" in record) return `${formatValue(record.name)} (${formatValue(record.id)})`;
  return formatValue(value);
}

function IdentifyReadout({ state }: { state: RemoteState<IdentifyResponse> }) {
  if (state.status === "idle") return <p>Click the map to identify features in the active catalog layers.</p>;
  if (state.status === "loading") return <p>Identifying…</p>;
  if (state.status === "error") return <p role="alert">Identify failed: {state.message}</p>;
  const { point: clicked, hits, location } = state.data;
  return (
    <div className="tools-readout">
      <p>
        Point {clicked.lat.toFixed(6)}, {clicked.lon.toFixed(6)} ·{" "}
        <a href={googleMapsPointUrl(clicked.lon, clicked.lat)} target="_blank" rel="noreferrer noopener">Google Maps</a> ·{" "}
        <a href={googleStreetViewUrl(clicked.lon, clicked.lat)} target="_blank" rel="noreferrer noopener">Street View</a>
      </p>
      {Object.entries(location).map(([key, value]) => (
        <p key={key}>{key}: {locationText(value)}</p>
      ))}
      {hits.length === 0 && <p>No features within {state.data.tolerance_m} m.</p>}
      {hits.map((hit, index) => (
        <details key={`${hit.layer_id}-${hit.feature_id ?? index}`} open={index === 0}>
          <summary>{hit.layer_id} · {hit.feature_id ?? "unidentified"} · {hit.distance_m} m</summary>
          <dl>
            {Object.entries(hit.properties).map(([key, value]) => (
              <div key={key}><dt>{key}</dt><dd>{formatValue(value)}</dd></div>
            ))}
          </dl>
        </details>
      ))}
      <p>Spatial relation only · evidence {state.data.evidence_state} · identity effect NONE</p>
    </div>
  );
}

function QueryReadout({ state, exportable, onExport, exportError }: {
  state: RemoteState<QueryResponse>;
  exportable: (layerId: string) => boolean;
  onExport: (format: "geojson" | "csv") => void;
  exportError: string | null;
}) {
  if (state.status === "idle") return null;
  if (state.status === "loading") return <p>Querying…</p>;
  if (state.status === "error") return <p role="alert">Query failed: {state.message}</p>;
  const anyExportable = state.data.layers.some((layer) => !layer.error && exportable(layer.layer_id));
  const unavailable = state.data.layers.filter((layer) => Boolean(layer.error)).length;
  return (
    <div className="tools-readout">
      {unavailable === state.data.layers.length && unavailable > 0 ? (
        <p>No queried layer available; no count established.</p>
      ) : (
        <p><strong>{state.data.total_matched}</strong> layer match{state.data.total_matched === 1 ? "" : "es"} in {unavailable ? "available layers" : "the area"} (not unique identities){unavailable > 0 && ` · ${unavailable} unavailable layer(s)`}</p>
      )}
      {state.data.layers.map((layer) => (
        <p key={layer.layer_id}>
          {layer.layer_id}: {layer.error ? "unavailable" : layer.matched_count}{layer.truncated ? ` (first ${layer.returned_count} returned)` : ""}
          {layer.excluded_count > 0 ? ` · ${layer.excluded_count} without usable geometry` : ""}
          {layer.error ? ` · ${layer.error}` : ""}
          {layer.error ? " · export unavailable" : exportable(layer.layer_id) ? "" : " · not exportable"}
        </p>
      ))}
      <p>Evidence {state.data.evidence_state} · identity effect NONE</p>
      {anyExportable && (
        <div className="row">
          <button className="navbtn" onClick={() => onExport("geojson")}>Export GeoJSON</button>
          <button className="navbtn" onClick={() => onExport("csv")}>Export CSV</button>
        </div>
      )}
      {exportError && <p role="alert">Export failed: {exportError}</p>}
    </div>
  );
}

const QUERY_AREA_LABEL: Record<QueryArea, string> = {
  polygon: "Polygon",
  view: "Current view",
  radius: "Radius",
};

const MODE_LABEL: Record<ToolMode, string> = {
  off: "Off",
  measure: "Measure",
  area: "Area",
  buffer: "Buffer",
  nearest: "Nearest",
  identify: "Identify",
  query: "Area query",
};

export function SpatialToolsPanel(state: ReturnType<typeof useSpatialTools>) {
  const { mode, setMode, targetKey, setTargetKey, targetKeys, measureLengthKm, measurePoints, bufferRadiusKm, setBufferRadiusKm, bufferResult, nearestResult, clearAll, gisEnabled, exportable, drawVertices, drawAreaM2, identifyState, queryState, exportError, queryArea, setQueryArea, queryCenter, queryRadiusKm, setQueryRadiusKm, runAreaQuery, exportAreaQuery } = state;
  const drawProblem = polygonProblem(drawVertices);
  const modes = gisEnabled ? [...CLIENT_MODES, ...SERVER_MODES] : CLIENT_MODES;

  return (
    <div className="tools-panel">
      <h2>Spatial tools</h2>
      <div className="row">
        {modes.map((candidateMode) => (
          <button
            key={candidateMode}
            className="navbtn"
            data-active={mode === candidateMode}
            aria-pressed={mode === candidateMode}
            onClick={() => setMode(candidateMode)}
          >
            {MODE_LABEL[candidateMode]}
          </button>
        ))}
      </div>
      {(["buffer", "nearest"] as ToolMode[]).includes(mode) && targetKeys.length > 0 && (
        <label className="tools-target">
          <span>Target layer</span>
          <select value={targetKey} onChange={(event) => setTargetKey(event.target.value)}>
            {targetKeys.map((key) => (
              <option key={key} value={key}>{key}</option>
            ))}
          </select>
        </label>
      )}
      {mode === "measure" && (
        <div className="tools-readout">
          <p>Click to add visible vertices; distance updates after the second point.</p>
          {measurePoints.length >= 2 && (
            <p><strong>{measureLengthKm.toFixed(2)} km</strong> · {(measureLengthKm * 0.621371).toFixed(2)} mi</p>
          )}
        </div>
      )}
      {mode === "area" && (
        <div className="tools-readout">
          <p>Click to add polygon vertices; area updates after the third point.</p>
          {drawVertices.length >= 3 && (drawProblem ? <p role="alert">{drawProblem}</p> : <p><strong>{formatArea(drawAreaM2)}</strong></p>)}
        </div>
      )}
      {mode === "identify" && <IdentifyReadout state={identifyState} />}
      {mode === "query" && (
        <div className="tools-readout">
          <div className="row" role="group" aria-label="Query area">
            {(Object.keys(QUERY_AREA_LABEL) as QueryArea[]).map((area) => (
              <button key={area} className="act" data-on={queryArea === area} aria-pressed={queryArea === area} onClick={() => setQueryArea(area)}>
                {QUERY_AREA_LABEL[area]}
              </button>
            ))}
          </div>
          {queryArea === "polygon" && (
            <>
              <p>Click to add polygon vertices, then run the query against the active catalog layers.</p>
              {drawVertices.length >= 3 && (drawProblem ? <p role="alert">{drawProblem}</p> : <p>{formatArea(drawAreaM2)}</p>)}
            </>
          )}
          {queryArea === "view" && <p>Queries everything inside the map as it is framed when you run it.</p>}
          {queryArea === "radius" && (
            <>
              <p>Click the map to set the centre. Radius:</p>
              <div className="row">
                {QUERY_RADII_KM.map((radius) => (
                  <button key={radius} className="act" data-on={queryRadiusKm === radius} aria-pressed={queryRadiusKm === radius} onClick={() => setQueryRadiusKm(radius)}>
                    {radius} km
                  </button>
                ))}
              </div>
              {queryCenter && <p>Centre {queryCenter[1].toFixed(5)}, {queryCenter[0].toFixed(5)}</p>}
            </>
          )}
          <button
            className="navbtn"
            disabled={queryState.status === "loading" || (queryArea === "polygon" && drawProblem !== null) || (queryArea === "radius" && !queryCenter)}
            onClick={runAreaQuery}
          >
            Run query
          </button>
          <QueryReadout state={queryState} exportable={exportable} onExport={exportAreaQuery} exportError={exportError} />
        </div>
      )}
      {mode === "buffer" && (
        <div className="tools-readout">
          <p>Click to set the center. Radius:</p>
          <div className="row">
            {BUFFER_RADII_KM.map((radiusKm) => (
              <button
                key={radiusKm}
                className="navbtn"
                data-active={bufferRadiusKm === radiusKm}
                aria-pressed={bufferRadiusKm === radiusKm}
                onClick={() => setBufferRadiusKm(radiusKm)}
              >
                {radiusKm} km
              </button>
            ))}
          </div>
          {bufferResult && <p><strong>{bufferResult.count}</strong> feature{bufferResult.count === 1 ? "" : "s"} within {bufferResult.radiusKm} km</p>}
          {bufferResult && <EvidenceReadout result={bufferResult} />}
        </div>
      )}
      {mode === "nearest" && (
        <div className="tools-readout">
          <p>Click to query the nearest feature.</p>
          {nearestResult?.distanceKm != null && <p><strong>{nearestResult.candidateLabel}</strong> · {nearestResult.distanceKm.toFixed(2)} km away</p>}
          {nearestResult?.state === "UNRESOLVED" && <p>No valid point candidate is available.</p>}
          {nearestResult && <EvidenceReadout result={nearestResult} />}
        </div>
      )}
      {mode !== "off" && (
        <button className="linklike" onClick={clearAll}>Clear</button>
      )}
    </div>
  );
}
