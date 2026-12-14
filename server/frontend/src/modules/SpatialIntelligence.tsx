import { useCallback, useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties } from "react";
import type { Feature, GeoJSON, Point } from "geojson";
import * as maplibregl from "maplibre-gl";
import { point } from "@turf/helpers";
import { byId, fmtMoney } from "../lib/format";
import type { PriisData, Selection } from "../types/priis";
import { Pill } from "../components/Badges";
import { AnomalyCard } from "../components/AnomalyCard";
import {
  API_BASE,
  MUNICIPIOS_DELIVERY,
  martinTileJsonUrl,
  martinTileUrlTemplate,
} from "../config";
import { useSpatialRuntime } from "../spatial/runtime/useSpatialRuntime";
import { NO_INSETS } from "../spatial/runtime/SpatialRuntime";
import type { ViewInsets } from "../spatial/runtime/SpatialRuntime";
import { OverlayPanel, OverlayToggle } from "../components/overlay/OverlayPanel";
import { useOverlayLayout } from "../components/overlay/useOverlayLayout";
import { readSpatialMode, writeSpatialMode } from "../spatial/config/spatialModePreference";
import { BASEMAP_ID, DEFAULT_REGIONAL_SCENE_CONFIG } from "../spatial/config/regionalScene";
import { CompareOverlay } from "../spatial/imagery/CompareOverlay";
import { CoordinateReadout } from "../spatial/imagery/CoordinateReadout";
import { ImageryPanel } from "../spatial/imagery/ImageryPanel";
import { useImageryController } from "../spatial/imagery/useImageryController";
import { AccessPointsPanel } from "../spatial/accessPoints/AccessPointsPanel";
import { useAccessPointsController } from "../spatial/accessPoints/useAccessPointsController";
import { ControlCrossSection } from "../spatial/transect/ControlCrossSection";
import { VizPanel } from "../spatial/viz/VizPanel";
import type { SpatialRuntimeMode } from "../spatial/runtime/RuntimeFactory";
import { useSpatialTools, SpatialToolsPanel } from "./SpatialToolsPanel";
import { GisViewerControls, useGisViewer } from "./GisViewerControls";
import { createGisClient } from "../spatial/gis/gisApi";

type PolygonLayerKey = "municipios" | "tracts" | "places" | "barrios";
type PointLayerKey = "gazetteer_pr_domestic_names";
type MarkerLayerKey = "contracts" | "infrastructure" | "sensitive" | "anomaly";
type BackendLayerKey = PolygonLayerKey | PointLayerKey;
type LayerKey = MarkerLayerKey | BackendLayerKey;
export type LayerStatus = "idle" | "loading" | "source-ready" | "loaded" | "error";

interface DensityEnvelope {
  byGeoid: Record<string, number>;
  matchedCount: number;
  totalFeatures: number;
  unmatchedCount: number;
  scopeState: string;
}

export type DensityLoadState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "ready"; data: DensityEnvelope }
  | { status: "error"; message: string };

function objectValue(value: unknown): Record<string, unknown> {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error("density response must be an object");
  }
  return value as Record<string, unknown>;
}

function nonNegativeInteger(value: unknown, field: string) {
  if (!Number.isInteger(value) || Number(value) < 0) throw new Error(`${field} must be a non-negative integer`);
  return Number(value);
}

export function parseDensityEnvelope(value: unknown): DensityEnvelope {
  const body = objectValue(value);
  const rawByGeoid = objectValue(body.by_geoid);
  const byGeoid: Record<string, number> = {};
  for (const [geoid, count] of Object.entries(rawByGeoid)) {
    byGeoid[geoid] = nonNegativeInteger(count, `by_geoid.${geoid}`);
  }
  const matchedCount = nonNegativeInteger(body.matched_count, "matched_count");
  const unmatchedCount = nonNegativeInteger(body.unmatched, "unmatched");
  const totalFeatures = nonNegativeInteger(body.total_features, "total_features");
  if (matchedCount !== Object.values(byGeoid).reduce((sum, count) => sum + count, 0)) {
    throw new Error("matched_count does not equal the by_geoid sum");
  }
  if (matchedCount + unmatchedCount !== totalFeatures) {
    throw new Error("density arithmetic does not close");
  }
  const scope = objectValue(body.scope);
  if (scope.identity_effect !== "NONE") throw new Error("density identity_effect must be NONE");
  return {
    byGeoid,
    matchedCount,
    totalFeatures,
    unmatchedCount,
    scopeState: typeof scope.state === "string" ? scope.state : "UNRESOLVED",
  };
}

export function densityStatusText(enabled: boolean, state: DensityLoadState) {
  if (!enabled) return "off";
  if (state.status === "loading" || state.status === "idle") return "loading…";
  if (state.status === "error") return "error";
  if (state.data.matchedCount > 0) return "rendered";
  if (state.data.totalFeatures > 0) return "unresolved";
  return "empty source";
}

interface PolygonLayerConfig {
  fillOpacity: number;
  lineColor: string;
  fillColor: string;
  defaultOn: boolean;
  label: string;
}

const POLYGON_LAYERS: Record<PolygonLayerKey, PolygonLayerConfig> = {
  municipios: { fillOpacity: 0.08, fillColor: "#4dc4d6", lineColor: "#4dc4d6", defaultOn: true, label: "Municipios" },
  tracts:     { fillOpacity: 0.04, fillColor: "#f4b740", lineColor: "#f4b740", defaultOn: false, label: "Census tracts" },
  places:     { fillOpacity: 0.05, fillColor: "#a07cff", lineColor: "#a07cff", defaultOn: false, label: "Places" },
  barrios:    { fillOpacity: 0.04, fillColor: "#6f7782", lineColor: "#6f7782", defaultOn: false, label: "Barrios" },
};

const POLYGON_LAYER_KEYS = Object.keys(POLYGON_LAYERS) as PolygonLayerKey[];

interface PointLayerConfig {
  color: string;
  radius: number;
  defaultOn: boolean;
  label: string;
}

// Rendered as a native GL circle layer, not maplibregl.Marker DOM elements
// (the pattern MarkerLayerKey/site markers below use): at ~2,000 features,
// one DOM node per point would be a real rendering-performance regression.
const POINT_LAYERS: Record<PointLayerKey, PointLayerConfig> = {
  gazetteer_pr_domestic_names: { color: "#5eead4", radius: 2.5, defaultOn: false, label: "Natural features" },
};

const POINT_LAYER_KEYS = Object.keys(POINT_LAYERS) as PointLayerKey[];
const BACKEND_LAYER_KEYS: BackendLayerKey[] = [...POLYGON_LAYER_KEYS, ...POINT_LAYER_KEYS];

// AWS's free public Terrarium elevation tiles — no API key, same free-public-tile
// precedent as the OSM basemap and already proven in aguayluz-pr/ovnis-pr/skywatcher-pr.
// This is MapLibre-side raster-dem hillshade only; Cesium's real GEBCO-based terrain
// remains Phase 4 (see CesiumRegionalRuntime.ts) and is untouched by this.
const TERRAIN_DEM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png";
const TERRAIN_SOURCE_ID = "terrain-dem";
const TERRAIN_ATTRIBUTION = "Terrain: AWS Terrarium (Mapzen/Joerd)";

const MARKER_LABELS: Record<MarkerLayerKey, string> = {
  contracts: "Contracts",
  infrastructure: "Infrastructure",
  sensitive: "Sensitive sites",
  anomaly: "Anomalies",
};

function isPolygonKey(key: LayerKey): key is PolygonLayerKey {
  return key in POLYGON_LAYERS;
}
function isPointKey(key: LayerKey): key is PointLayerKey {
  return key in POINT_LAYERS;
}
function isBackendKey(key: LayerKey): key is BackendLayerKey {
  return (BACKEND_LAYER_KEYS as string[]).includes(key);
}
function layerLabel(key: LayerKey): string {
  if (isPolygonKey(key)) return POLYGON_LAYERS[key].label;
  if (isPointKey(key)) return POINT_LAYERS[key].label;
  return MARKER_LABELS[key];
}

export function layerStatusText(enabled: boolean, status?: LayerStatus): string {
  if (!enabled) return "off";
  if (status === "loading") return "loading…";
  if (status === "source-ready") return "source ready";
  if (status === "loaded") return "rendered";
  if (status === "error") return "error";
  return "on";
}

function addPolygonPaintLayers(
  map: maplibregl.Map,
  key: PolygonLayerKey,
  sourceId: string,
  sourceLayer?: string,
) {
  const cfg = POLYGON_LAYERS[key];
  const common = sourceLayer ? { source: sourceId, "source-layer": sourceLayer } : { source: sourceId };
  map.addLayer({
    id: `${sourceId}-fill`,
    type: "fill",
    ...common,
    paint: { "fill-color": cfg.fillColor, "fill-opacity": cfg.fillOpacity },
  });
  map.addLayer({
    id: `${sourceId}-line`,
    type: "line",
    ...common,
    layout: { "line-join": "round", "line-cap": "round" },
    paint: { "line-color": cfg.lineColor, "line-width": 0.8, "line-opacity": 0.6 },
  });
}

function removePolygonPaintLayers(map: maplibregl.Map, sourceId: string) {
  if (map.getLayer(`${sourceId}-line`)) map.removeLayer(`${sourceId}-line`);
  if (map.getLayer(`${sourceId}-fill`)) map.removeLayer(`${sourceId}-fill`);
}

function addCirclePaintLayer(map: maplibregl.Map, key: PointLayerKey, sourceId: string) {
  const cfg = POINT_LAYERS[key];
  map.addLayer({
    id: `${sourceId}-circle`,
    type: "circle",
    source: sourceId,
    paint: {
      "circle-radius": cfg.radius,
      "circle-color": cfg.color,
      "circle-opacity": 0.75,
      "circle-stroke-color": "#0b1220",
      "circle-stroke-width": 0.5,
    },
  });
}

function removeCirclePaintLayer(map: maplibregl.Map, sourceId: string) {
  if (map.getLayer(`${sourceId}-circle`)) map.removeLayer(`${sourceId}-circle`);
}

function useGeoJsonLayer(opts: {
  mapRef: React.MutableRefObject<maplibregl.Map | null>;
  ready: boolean;
  sourceId: string;
  url: string;
  isOn: boolean;
  addLayers: (map: maplibregl.Map, sourceId: string) => void;
  removeLayers: (map: maplibregl.Map) => void;
  onStatus: (status: LayerStatus) => void;
  /** Property to key feature-state by (e.g. "GEOID" for the density overlay). */
  promoteId?: string;
}) {
  const { mapRef, ready, sourceId, url, isOn, promoteId } = opts;
  const addLayers = useEffectEvent(opts.addLayers);
  const removeLayers = useEffectEvent(opts.removeLayers);
  const onStatus = useEffectEvent(opts.onStatus);

  useEffect(() => {
    const candidate = mapRef.current;
    if (candidate === null) return;
    const map: maplibregl.Map = candidate;

    function teardown() {
      removeLayers(map);
      if (map.getSource(sourceId)) map.removeSource(sourceId);
    }

    if (!isOn) {
      if (map.getStyle()) teardown();
      onStatus("idle");
      return;
    }

    const controller = new AbortController();
    let cancelled = false;

    async function load() {
      if (cancelled || map.getSource(sourceId)) return;
      onStatus("loading");
      try {
        const res = await fetch(url, { signal: controller.signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const geojson = (await res.json()) as GeoJSON;
        if (cancelled) return;
        // Backend/source retrieval succeeded. Do not call this rendered until
        // MapLibre's style is actually ready and the source/layers are attached.
        onStatus("source-ready");
        if (cancelled || map.getSource(sourceId)) return;
        map.addSource(sourceId, { type: "geojson", data: geojson, ...(promoteId ? { promoteId } : {}) });
        addLayers(map, sourceId);
        onStatus("loaded");
      } catch (err) {
        if (cancelled || (err instanceof DOMException && err.name === "AbortError")) return;
        onStatus("error");
      }
    }
    void load();

    return () => {
      cancelled = true;
      controller.abort();
      if (map.getStyle()) teardown();
    };
  }, [mapRef, ready, sourceId, url, isOn, promoteId]);
}

function useVectorTileLayer(opts: {
  mapRef: React.MutableRefObject<maplibregl.Map | null>;
  ready: boolean;
  sourceId: string;
  martinSourceId: string;
  sourceLayer: string;
  isOn: boolean;
  addLayers: (map: maplibregl.Map, sourceId: string, sourceLayer: string) => void;
  removeLayers: (map: maplibregl.Map) => void;
  onStatus: (status: LayerStatus) => void;
  /** Property to key feature-state by (e.g. "GEOID" for the density overlay). */
  promoteId?: string;
}) {
  const { mapRef, ready, sourceId, martinSourceId, sourceLayer, isOn, promoteId } = opts;
  const addLayers = useEffectEvent(opts.addLayers);
  const removeLayers = useEffectEvent(opts.removeLayers);
  const onStatus = useEffectEvent(opts.onStatus);

  useEffect(() => {
    const candidate = mapRef.current;
    if (candidate === null) return;
    const map: maplibregl.Map = candidate;

    function teardown() {
      removeLayers(map);
      if (map.getSource(sourceId)) map.removeSource(sourceId);
    }

    if (!isOn) {
      if (map.getStyle()) teardown();
      onStatus("idle");
      return;
    }

    const controller = new AbortController();
    let cancelled = false;
    const onMapError = (event: maplibregl.ErrorEvent) => {
      if ("sourceId" in event && event.sourceId === sourceId) onStatus("error");
    };
    map.on("error", onMapError);

    async function load() {
      if (cancelled || map.getSource(sourceId)) return;
      onStatus("loading");
      try {
        const res = await fetch(martinTileJsonUrl(martinSourceId), { signal: controller.signal });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const tilejson = (await res.json()) as {
          minzoom?: number;
          maxzoom?: number;
          tiles?: string[];
          vector_layers?: { id?: string }[];
        };
        if (!(tilejson.tiles ?? []).length) throw new Error("TileJSON has no tiles");
        if (tilejson.vector_layers?.length) {
          const advertised = new Set(tilejson.vector_layers.map((item) => item.id));
          if (!advertised.has(sourceLayer)) throw new Error(`missing source-layer ${sourceLayer}`);
        }
        if (cancelled) return;
        onStatus("source-ready");
        if (cancelled || map.getSource(sourceId)) return;
        map.addSource(sourceId, {
          type: "vector",
          tiles: [martinTileUrlTemplate(martinSourceId)],
          minzoom: tilejson.minzoom ?? 0,
          maxzoom: tilejson.maxzoom ?? 14,
          ...(promoteId ? { promoteId: { [sourceLayer]: promoteId } } : {}),
        });
        addLayers(map, sourceId, sourceLayer);
        onStatus("loaded");
      } catch (err) {
        if (cancelled || (err instanceof DOMException && err.name === "AbortError")) return;
        onStatus("error");
      }
    }
    void load();

    return () => {
      cancelled = true;
      controller.abort();
      map.off("error", onMapError);
      if (map.getStyle()) teardown();
    };
  }, [mapRef, ready, sourceId, martinSourceId, sourceLayer, isOn, promoteId]);
}

function usePolygonLayer(
  mapRef: React.MutableRefObject<maplibregl.Map | null>,
  ready: boolean,
  key: PolygonLayerKey,
  isOn: boolean,
  onStatus: (status: LayerStatus) => void,
  promoteId?: string,
) {
  const sourceId = `geo-${key}`;
  useGeoJsonLayer({
    mapRef,
    ready,
    sourceId,
    url: `${API_BASE}/geo/${key}.geojson`,
    isOn,
    onStatus,
    promoteId,
    addLayers: (map: maplibregl.Map, id: string) => addPolygonPaintLayers(map, key, id),
    removeLayers: (map: maplibregl.Map) => removePolygonPaintLayers(map, sourceId),
  });
}

function usePointLayer(
  mapRef: React.MutableRefObject<maplibregl.Map | null>,
  ready: boolean,
  key: PointLayerKey,
  isOn: boolean,
  onStatus: (status: LayerStatus) => void,
) {
  const sourceId = `geo-${key}`;
  useGeoJsonLayer({
    mapRef,
    ready,
    sourceId,
    url: `${API_BASE}/geo/${key}.geojson`,
    isOn,
    onStatus,
    addLayers: (map: maplibregl.Map, id: string) => addCirclePaintLayer(map, key, id),
    removeLayers: (map: maplibregl.Map) => removeCirclePaintLayer(map, sourceId),
  });
}

/**
 * How much of the Spatial module is on screen.
 *
 * - `full`: the Spatial tab. Map, launcher and overlay panels.
 * - `backdrop`: another module whose records are drawn on this map is open
 *   over it. The map is visible and usable; the Spatial tools are not shown.
 * - `hidden`: a module with no mapped records is open. The map stays mounted,
 *   so its camera, layers and tool state are still there on return.
 */
export type SpatialDisplayMode = "full" | "backdrop" | "hidden";

/**
 * The one place the Spatial tools are registered. The launcher and the dock
 * are both generated from this list; a tool that is not here does not exist.
 * `flatOnly` tools draw on the 2D map and are disabled in the 3D scene.
 */
const SPATIAL_PANELS = [
  { id: "search", label: "Search", title: "Map search, view and bookmarks", flatOnly: true },
  { id: "layers", label: "Layers", title: "Layers", flatOnly: false },
  { id: "tools", label: "Tools", title: "Spatial tools", flatOnly: true },
  { id: "imagery", label: "Imagery", title: "Aerial imagery", flatOnly: true },
  { id: "access", label: "Access points", title: "Access points", flatOnly: false },
  { id: "section", label: "Section", title: "Cross-section and visualization", flatOnly: true },
  { id: "anomalies", label: "Anomalies", title: "Top spatial anomalies", flatOnly: false },
] as const;
type SpatialPanelId = (typeof SPATIAL_PANELS)[number]["id"];
const SPATIAL_PANEL_IDS: readonly SpatialPanelId[] = SPATIAL_PANELS.map((panel) => panel.id);
// The layer panel's earlier storage key is kept in step, so a saved choice and
// the capture scripts that seed it keep working.
const LEGACY_PANEL_KEYS: Partial<Record<SpatialPanelId, string>> = { layers: "spiderweb_layer_collapsed" };
/** Gap between the dock and the edge it is anchored to (--fd-layout-overlay-gap, 0.75rem). */
const OVERLAY_GAP_PX = 12;

export function SpatialIntelligence({
  data,
  selection,
  setSelection,
  mode = "full",
  chromeInsets = NO_INSETS,
  compact = false,
}: {
  data: PriisData;
  selection: Selection | null;
  setSelection: (selection: Selection) => void;
  mode?: SpatialDisplayMode;
  /** Map area covered by the workbench chrome (command bar, tabs, rail, inspector, timeline). */
  chromeInsets?: ViewInsets;
  /** Small screen: panels open one at a time as a bottom sheet. */
  compact?: boolean;
}) {
  const [spatialMode, setSpatialMode] = useState<SpatialRuntimeMode>(readSpatialMode);
  const {
    hostRef,
    mapRef,
    runtimeRef,
    ready: mapReady,
    tilesFailed,
    setTilesFailed,
    activeMode,
    fallbackReason,
    graphicsUnavailableReason,
  } = useSpatialRuntime(DEFAULT_REGIONAL_SCENE_CONFIG, spatialMode);
  const markersRef = useRef<maplibregl.Marker[]>([]);
  const spatialToolActiveRef = useRef(false);
  // NOAA emergency-response imagery, base-map toggle and the shareable URL
  // fragment. MapLibre-only: in 3D mode mapRef is null and this stays idle.
  const imagery = useImageryController({
    mapRef,
    ready: mapReady && activeMode === "maplibre",
    basemapLayerId: BASEMAP_ID,
    clickSuppressedRef: spatialToolActiveRef,
  });
  // Inland and Off-Shore Access Point registries. MapLibre-only, like imagery:
  // in 3D mode mapRef is null, nothing is drawn, and the panel says so.
  const accessPoints = useAccessPointsController({
    mapRef,
    ready: mapReady && activeMode === "maplibre",
  });
  const densityGeoidsRef = useRef<Set<string>>(new Set());
  const [layerStatus, setLayerStatus] = useState<Partial<Record<BackendLayerKey, LayerStatus>>>({});
  const panels = useOverlayLayout("spiderweb_overlay_panels", SPATIAL_PANEL_IDS, {
    exclusive: compact,
    legacyCollapsedKeys: LEGACY_PANEL_KEYS,
  });
  const launcherRef = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);
  // What the launcher and the dock cover, on top of the workbench chrome.
  const [toolInsets, setToolInsets] = useState({ top: 0, right: 0, bottom: 0 });
  const [layers, setLayers] = useState<Record<LayerKey, boolean>>(() => ({
    contracts: true,
    infrastructure: true,
    sensitive: true,
    anomaly: true,
    ...(Object.fromEntries(
      POLYGON_LAYER_KEYS.map((k) => [k, POLYGON_LAYERS[k].defaultOn]),
    ) as Record<PolygonLayerKey, boolean>),
    ...(Object.fromEntries(
      POINT_LAYER_KEYS.map((k) => [k, POINT_LAYERS[k].defaultOn]),
    ) as Record<PointLayerKey, boolean>),
  }));

  const setStatus = (key: BackendLayerKey) => (status: LayerStatus) =>
    setLayerStatus((prev) => (prev[key] === status ? prev : { ...prev, [key]: status }));

  const municipiosViaMartin = MUNICIPIOS_DELIVERY === "martin";

  useVectorTileLayer({
    mapRef,
    ready: mapReady,
    sourceId: "mvt-municipios",
    martinSourceId: "municipios",
    sourceLayer: "municipios",
    isOn: layers.municipios && municipiosViaMartin,
    onStatus: setStatus("municipios"),
    promoteId: "GEOID",
    addLayers: (map, sourceId, sourceLayer) => addPolygonPaintLayers(map, "municipios", sourceId, sourceLayer),
    removeLayers: (map) => removePolygonPaintLayers(map, "mvt-municipios"),
  });
  usePolygonLayer(
    mapRef,
    mapReady,
    "municipios",
    layers.municipios && !municipiosViaMartin,
    setStatus("municipios"),
    "GEOID",
  );
  const municipiosSourceId = municipiosViaMartin ? "mvt-municipios" : "geo-municipios";
  usePolygonLayer(mapRef, mapReady, "tracts", layers.tracts, setStatus("tracts"));
  usePolygonLayer(mapRef, mapReady, "places", layers.places, setStatus("places"));
  usePolygonLayer(mapRef, mapReady, "barrios", layers.barrios, setStatus("barrios"));
  usePointLayer(
    mapRef,
    mapReady,
    "gazetteer_pr_domestic_names",
    layers.gazetteer_pr_domestic_names,
    setStatus("gazetteer_pr_domestic_names"),
  );

  // Map lifecycle (init/destroy/basemap-error) lives in useSpatialRuntime; this
  // effect owns the markers, including their teardown. `mapReady` is in the
  // deps on purpose: a 2D/3D switch swaps mapRef.current behind the same ref
  // object, which would not re-trigger this effect on its own — markers would
  // be missing on the rebuilt MapLibre map until some unrelated state changed,
  // and the ones bound to the destroyed map would leak.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    markersRef.current.forEach((m) => m.remove());
    markersRef.current = [];
    data.sites.forEach((site) => {
      const contractTotal = data.contracts
        .filter((c) => c.site === site.id)
        .reduce((sum, c) => sum + c.amount, 0);
      const anomaly = data.anomalies.find((a) => a.siteId === site.id);
      const visible =
        (layers.sensitive && (site.sensitive ?? false)) ||
        (layers.infrastructure && !!site.infrastructure_class) ||
        (layers.contracts && contractTotal > 0) ||
        (layers.anomaly && !!anomaly);
      if (!visible) return;
      const el = document.createElement("button");
      el.type = "button";
      el.className = "map-marker";
      const size = `${Math.max(14, Math.sqrt(contractTotal / 1_000_000) * 5)}px`;
      Object.assign(el.style, {
        width: size,
        height: size,
        borderRadius: "999px",
        border: "2px solid var(--surface-2)",
        background: anomaly ? "var(--alert)" : site.sensitive ? "var(--warn)" : "var(--t1)",
        boxShadow: "0 0 0 1px var(--ink)",
      });
      const markerLabel = `${site.name} · ${fmtMoney(contractTotal)} · ${anomaly?.id ?? "no anomaly"}`;
      el.title = markerLabel;
      el.setAttribute("aria-label", markerLabel);
      el.onclick = () => {
        if (spatialToolActiveRef.current) return;
        setSelection({
          kind: anomaly && layers.anomaly ? "anomaly" : "site",
          id: anomaly && layers.anomaly ? anomaly.id : site.id,
        });
      };
      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([site.lng, site.lat])
        .addTo(map);
      markersRef.current.push(marker);
    });

    return () => {
      markersRef.current.forEach((m) => m.remove());
      markersRef.current = [];
    };
  }, [data, layers, setSelection, mapRef, mapReady]);

  useEffect(() => {
    const runtime = runtimeRef.current;
    if (!runtime || !selection) return;
    let siteId: string | undefined;
    if (selection.kind === "site") siteId = selection.id;
    // Under the Anomaly Workbench, picking an anomaly shows where it is. On the
    // Spatial tab an anomaly is selected by clicking its marker, which is
    // already in view, so the camera stays put.
    else if (selection.kind === "anomaly" && mode === "backdrop") {
      siteId = data.anomalies.find((anomaly) => anomaly.id === selection.id)?.siteId;
    }
    const site = siteId ? byId(data.sites, siteId) : undefined;
    if (site) runtime.setView({ center: [site.lng, site.lat], zoom: 11 }, { animate: true, speed: 0.8 });
  }, [data.sites, data.anomalies, selection, runtimeRef, mode]);

  const spatialToolTargets = useMemo(() => ({
    Sites: () =>
      data.sites.map((site) =>
        point([site.lng, site.lat], { name: site.name, id: site.id }),
      ),
    "Natural features": () => {
      const map = mapRef.current;
      if (!map || !layers.gazetteer_pr_domestic_names) return [];
      return map.querySourceFeatures("geo-gazetteer_pr_domestic_names") as unknown as Feature<Point>[];
    },
  }), [data.sites, layers.gazetteer_pr_domestic_names, mapRef]);
  // Backend GIS API (/gis/*): identify, search, polygon query/export, catalog.
  // Queries run against exactly the catalog layers switched on above.
  const gisClient = useMemo(() => createGisClient(API_BASE), []);
  const activeBackendLayers = useMemo(
    () => BACKEND_LAYER_KEYS.filter((key) => layers[key]),
    [layers],
  );
  const gisSourceIdFor = useCallback(
    (layerId: string) => (layerId === "municipios" ? municipiosSourceId : isBackendKey(layerId as LayerKey) ? `geo-${layerId}` : null),
    [municipiosSourceId],
  );
  const applyGisLayerVisibility = useCallback((visible: Record<string, boolean>) => {
    setLayers((current) => {
      const next = { ...current };
      for (const [layerId, on] of Object.entries(visible)) {
        if (isBackendKey(layerId as LayerKey)) next[layerId as BackendLayerKey] = on;
      }
      return next;
    });
  }, []);
  const gisViewer = useGisViewer({
    mapRef,
    mapReady,
    client: gisClient,
    producerRepo: "spiderweb-pr",
    homeView: DEFAULT_REGIONAL_SCENE_CONFIG.initialView,
    activeLayers: activeBackendLayers,
    sourceIdFor: gisSourceIdFor,
    applyLayerVisibility: applyGisLayerVisibility,
  });
  const gisCatalog = gisViewer.catalog;
  const spatialToolsGis = useMemo(() => ({
    client: gisClient,
    activeLayers: () => activeBackendLayers,
    exportable: (layerId: string) => gisCatalog?.layers.find((layer) => layer.layer_id === layerId)?.exportable ?? false,
  }), [activeBackendLayers, gisCatalog, gisClient]);

  // Only attaches when the MapLibre (2D) runtime is active — mapRef stays
  // null in Cesium mode, so these tools simply don't render there yet.
  const spatialTools = useSpatialTools({ mapRef, mapReady, targets: spatialToolTargets, interactionLockRef: spatialToolActiveRef, gis: spatialToolsGis });

  // Gazetteer-density choropleth: off by default, and only meaningful with
  // the municipios boundary layer itself on (there's nothing to shade
  // otherwise). Reuses the municipios source's GEOID promoteId above for
  // feature-state, the same technique as aguayluz-pr's drought/event-density
  // fills.
  const [densityOn, setDensityOn] = useState(false);
  const [densityState, setDensityState] = useState<DensityLoadState>({ status: "idle" });
  const [densityRequest, setDensityRequest] = useState(0);
  const densityByGeoid = densityState.status === "ready" ? densityState.data.byGeoid : null;
  const toggleDensity = () => {
    if (densityOn) {
      setDensityOn(false);
      setDensityState({ status: "idle" });
      return;
    }
    setDensityState({ status: "loading" });
    setDensityOn(true);
  };
  const retryDensity = () => {
    setDensityState({ status: "loading" });
    setDensityRequest((request) => request + 1);
  };
  useEffect(() => {
    if (!densityOn) return;
    const controller = new AbortController();
    async function loadDensity() {
      try {
        const response = await fetch(
          `${API_BASE}/geo/municipios/density?layer=gazetteer_pr_domestic_names`,
          { signal: controller.signal },
        );
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const rawBody = await response.json() as unknown;
        setDensityState({ status: "ready", data: parseDensityEnvelope(rawBody) });
      } catch (error: unknown) {
        if (error instanceof DOMException && error.name === "AbortError") return;
        setDensityState({ status: "error", message: error instanceof Error ? error.message : String(error) });
      }
    }
    void loadDensity();
    return () => controller.abort();
  }, [densityOn, densityRequest]);

  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    const densityMap = map;
    const densityLayerId = "municipios-density-fill";
    const featureTarget = {
      source: municipiosSourceId,
      ...(municipiosViaMartin ? { sourceLayer: "municipios" } : {}),
    };
    function clearDensityState() {
      for (const geoid of densityGeoidsRef.current) {
        densityMap.removeFeatureState({ ...featureTarget, id: geoid }, "density");
      }
      densityGeoidsRef.current.clear();
    }
    function removeDensityLayer() {
      try {
        clearDensityState();
      } catch { /* source may not be ready or may have just been removed */ }
      if (densityMap.getLayer(densityLayerId)) densityMap.removeLayer(densityLayerId);
    }
    function apply() {
      if (!map) return;
      if (!densityOn || !densityByGeoid || !map.getSource(municipiosSourceId)) {
        removeDensityLayer();
        return;
      }
      try {
        clearDensityState();
      } catch { /* sourcedata will retry once the source is available */ }
      if (Object.keys(densityByGeoid).length === 0) {
        if (map.getLayer(densityLayerId)) map.removeLayer(densityLayerId);
        return;
      }
      const maxCount = Math.max(1, ...Object.values(densityByGeoid));
      for (const [geoid, count] of Object.entries(densityByGeoid)) {
        map.setFeatureState(
          { source: municipiosSourceId, id: geoid, ...(municipiosViaMartin ? { sourceLayer: "municipios" } : {}) },
          { density: count / maxCount },
        );
        densityGeoidsRef.current.add(geoid);
      }
      if (!map.getLayer(densityLayerId)) {
        const gazetteerCircleLayerId = "geo-gazetteer_pr_domestic_names-circle";
        const beforeLayerId = map.getLayer(gazetteerCircleLayerId) ? gazetteerCircleLayerId : undefined;
        map.addLayer(
          {
            id: densityLayerId,
            type: "fill",
            source: municipiosSourceId,
            ...(municipiosViaMartin ? { "source-layer": "municipios" } : {}),
            paint: {
              "fill-color": [
                "interpolate", ["linear"], ["coalesce", ["feature-state", "density"], 0],
                0, "rgba(94, 234, 212, 0.05)",
                1, "rgba(94, 234, 212, 0.75)",
              ],
              "fill-opacity": 1,
            },
          },
          beforeLayerId,
        );
      }
    }
    const onSourceData = (event: maplibregl.MapSourceDataEvent) => {
      if (event.sourceId === municipiosSourceId && event.isSourceLoaded) apply();
    };
    if (map.isStyleLoaded()) apply();
    else map.once("styledata", apply);
    map.on("sourcedata", onSourceData);
    return () => {
      map.off("sourcedata", onSourceData);
    };
  }, [densityOn, densityByGeoid, mapReady, mapRef, municipiosSourceId, municipiosViaMartin]);

  // Raster-DEM hillshade terrain, MapLibre-side only. Off by default; toggling
  // eases the camera to a pitch so the relief is visible, toggling off resets
  // pitch to 0. Uses the same single-idempotent-apply pattern as the density
  // effect above (mapReady fires before style.load in this runtime, so a
  // create-once-effect/toggle-effect split would race).
  const [showTerrain, setShowTerrain] = useState(false);
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    function apply() {
      if (!map) return;
      if (!map.getSource(TERRAIN_SOURCE_ID)) {
        map.addSource(TERRAIN_SOURCE_ID, {
          type: "raster-dem",
          tiles: [TERRAIN_DEM_URL],
          tileSize: 256,
          encoding: "terrarium",
          attribution: TERRAIN_ATTRIBUTION,
        });
      }
      if (!map.getLayer("hillshade")) {
        map.addLayer(
          {
            id: "hillshade",
            type: "hillshade",
            source: TERRAIN_SOURCE_ID,
            layout: { visibility: showTerrain ? "visible" : "none" },
            paint: { "hillshade-exaggeration": 0.6 },
          },
          "osm",
        );
      } else {
        map.setLayoutProperty("hillshade", "visibility", showTerrain ? "visible" : "none");
      }
      map.setTerrain(showTerrain ? { source: TERRAIN_SOURCE_ID, exaggeration: 1.3 } : null);
      map.easeTo({ pitch: showTerrain ? 55 : 0, duration: 600 });
    }
    if (map.isStyleLoaded()) apply();
    else map.once("styledata", apply);
  }, [showTerrain, mapReady, mapRef]);

  // Persist the requested 2D/3D mode. Note this is the *requested* mode
  // (spatialMode), not activeMode — if Cesium fails and useSpatialRuntime
  // falls back to MapLibre, we still remember "cesium" was requested so the
  // next visit retries it rather than silently sticking on the fallback.
  useEffect(() => {
    writeSpatialMode(spatialMode);
  }, [spatialMode]);

  // "L" toggles the Layers panel while the Spatial tools are on screen. Ignore
  // while typing in an input/textarea.
  const toggleLayersPanel = useEffectEvent(() => panels.toggle("layers"));
  useEffect(() => {
    if (mode !== "full") return;
    function onKey(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" || target.isContentEditable)) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === "l" || event.key === "L") {
        event.preventDefault();
        toggleLayersPanel();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mode]);

  // The map is the backdrop and never changes size when chrome or a panel
  // opens (federation GUI standard 4.1). What changes is how much of it is
  // covered: measure the launcher and the dock, add the workbench chrome, and
  // hand the total to the map controls (CSS variables) and to camera moves.
  // A 2D-only tool left open is not shown in the 3D scene, so it covers nothing.
  const anyPanelOpen = SPATIAL_PANELS.some(
    (panel) => panels.isOpen(panel.id) && !(panel.flatOnly && activeMode !== "maplibre"),
  );
  useLayoutEffect(() => {
    function measure() {
      const launcher = mode === "full" ? launcherRef.current : null;
      const dock = mode === "full" && anyPanelOpen ? dockRef.current : null;
      const next = {
        top: launcher?.offsetHeight ?? 0,
        right: dock && !compact ? dock.offsetWidth + OVERLAY_GAP_PX : 0,
        bottom: dock && compact ? dock.offsetHeight : 0,
      };
      setToolInsets((current) =>
        current.top === next.top && current.right === next.right && current.bottom === next.bottom ? current : next,
      );
    }
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    if (launcherRef.current) observer.observe(launcherRef.current);
    if (dockRef.current) observer.observe(dockRef.current);
    return () => observer.disconnect();
  }, [mode, compact, anyPanelOpen]);

  const insets = useMemo<ViewInsets>(
    () => ({
      top: chromeInsets.top + toolInsets.top,
      right: chromeInsets.right + toolInsets.right,
      bottom: chromeInsets.bottom + toolInsets.bottom,
      left: chromeInsets.left,
    }),
    [chromeInsets, toolInsets],
  );
  useEffect(() => {
    runtimeRef.current?.setInsets(insets);
  }, [insets, runtimeRef, mapReady, activeMode]);
  const insetStyle = {
    "--map-inset-top": `${insets.top}px`,
    "--map-inset-right": `${insets.right}px`,
    "--map-inset-bottom": `${insets.bottom}px`,
    "--map-inset-left": `${insets.left}px`,
  } as CSSProperties;

  const failedLayers = BACKEND_LAYER_KEYS.filter((k) => layers[k] && layerStatus[k] === "error");

  const flat = activeMode === "maplibre";
  const full = mode === "full";

  const panelBody: Record<SpatialPanelId, React.ReactNode> = {
    search: flat ? <GisViewerControls {...gisViewer} /> : null,
    layers: (
      <>
        <h2>Layer control</h2>
        {(Object.entries(layers) as [LayerKey, boolean][]).map(([key, value]) => {
          const status = isBackendKey(key) && value ? layerStatus[key] : undefined;
          return (
            <button
              key={key}
              className="navbtn"
              data-active={value}
              data-status={status}
              aria-pressed={value}
              onClick={() => setLayers((cur) => ({ ...cur, [key]: !cur[key] }))}
            >
              <span>{layerLabel(key)}</span>
              <span>{layerStatusText(value, status)}</span>
            </button>
          );
        })}
        {flat && layers.municipios && (
          <button
            className="navbtn"
            data-active={densityOn}
            aria-pressed={densityOn}
            onClick={toggleDensity}
            title="Shade municipios by natural-features (gazetteer) density"
          >
            <span>Gazetteer density</span>
            <span>{densityStatusText(densityOn, densityState)}</span>
          </button>
        )}
        {flat && layers.municipios && densityOn && densityState.status === "error" && (
          <div className="map-error" role="alert">
            <span>Density unavailable; no zero-feature inference was made. {densityState.message}</span>
            <button className="linklike" onClick={retryDensity}>retry</button>
          </div>
        )}
        {flat && layers.municipios && densityOn && densityState.status === "ready" && (
          <div className="map-note" role="status">
            <span>{densityState.data.matchedCount} matched · {densityState.data.unmatchedCount} unresolved · {densityState.data.totalFeatures} total · identity effect NONE · {densityState.data.scopeState}</span>
          </div>
        )}
        {flat && layers.municipios && densityOn && densityByGeoid && (
          <div className="density-legend">
            <div className="density-legend-bar" />
            <div className="density-legend-labels"><span>Low</span><span>High</span></div>
          </div>
        )}
      </>
    ),
    tools: flat ? <SpatialToolsPanel {...spatialTools} /> : null,
    imagery: flat ? <ImageryPanel {...imagery.panelProps} /> : null,
    access: flat ? (
      <AccessPointsPanel controller={accessPoints} />
    ) : (
      <p className="ap-note" role="note">
        Access-point layers are drawn in the 2D map only. Switch to 2D to see them.
      </p>
    ),
    section: flat ? (
      <>
        <ControlCrossSection />
        <VizPanel />
      </>
    ) : null,
    anomalies: (
      <>
        <h2>Top spatial anomalies</h2>
        <div className="col">
          {data.anomalies.map((anomaly) => (
            <AnomalyCard
              key={anomaly.id}
              anomaly={anomaly}
              heading={anomaly.id}
              body={byId(data.sites, anomaly.siteId)?.name}
              onClick={() => setSelection({ kind: "anomaly", id: anomaly.id })}
            />
          ))}
        </div>
      </>
    ),
  };

  return (
    <div className="spatial-root" data-mode={mode}>
      {/* The map is the backdrop: it fills the window under the workbench chrome
          and is never resized by it. Everything else here floats on top. */}
      <div
        className="map-col"
        role="region"
        aria-label="Spatial map"
        data-mode={mode}
        inert={mode === "hidden" || undefined}
        style={insetStyle}
      >
        <div ref={hostRef} className="map-host" />
        {flat && mapReady && imagery.dataset && imagery.compareDataset && (
          <CompareOverlay
            mapRef={mapRef}
            basemapStyle={DEFAULT_REGIONAL_SCENE_CONFIG.basemapStyle}
            basemapLayerId={BASEMAP_ID}
            basemapVisible={imagery.basemapVisible}
            dataset={imagery.compareDataset}
            attribution={imagery.attribution}
            opacity={imagery.opacity}
            leftLabel={imagery.dataset.label}
          />
        )}
        {flat && <CoordinateReadout mapRef={mapRef} ready={mapReady} />}
        {graphicsUnavailableReason && (
          <div className="map-error" role="alert">
            <span>Spatial graphics unavailable — {graphicsUnavailableReason}. Data and non-map analysis remain available.</span>
          </div>
        )}
        {flat && !graphicsUnavailableReason && failedLayers.length > 0 && (
          <div className="map-error" role="alert">
            <span>Layer data unavailable — backend offline: {failedLayers.map(layerLabel).join(", ")}</span>
          </div>
        )}
        {fallbackReason && (
          <div className="map-note" role="status">
            <span>3D scene unavailable ({fallbackReason}) — showing 2D instead.</span>
          </div>
        )}
        {!fallbackReason && tilesFailed && (
          <div className="map-note" role="status">
            <span>Base map tiles unavailable (offline?)</span>
            <button className="linklike" onClick={() => setTilesFailed(false)} aria-label="Dismiss base map note">dismiss</button>
          </div>
        )}
      </div>
      {full && (
        <>
          <div className="ov-launcher" ref={launcherRef}>
            <h1 className="ov-launcher-title">Spatial Intelligence</h1>
            <div className="ov-launcher-group" role="group" aria-label="Map tools">
              {SPATIAL_PANELS.map((panel) => (
                <OverlayToggle
                  key={panel.id}
                  id={panel.id}
                  label={panel.label}
                  open={panels.isOpen(panel.id)}
                  onToggle={() => panels.toggle(panel.id)}
                  disabled={panel.flatOnly && !flat}
                  title={panel.flatOnly && !flat ? `${panel.title} (2D map only)` : panel.id === "layers" ? "Layers (L)" : panel.title}
                />
              ))}
            </div>
            <div className="ov-launcher-group" role="group" aria-label="Map view">
              <button
                className="act"
                onClick={() => runtimeRef.current?.resetView({ animate: true })}
                title="Recenter on Puerto Rico"
                aria-label="Recenter PR: recenter the map on Puerto Rico"
              >
                Recenter PR
              </button>
              <button
                className="act"
                data-on={spatialMode === "cesium"}
                onClick={() => setSpatialMode((m) => (m === "cesium" ? "maplibre" : "cesium"))}
                title="Toggle 2D/3D scene"
              >
                {spatialMode === "cesium" ? "3D (regional preview)" : "2D"}
              </button>
              {flat && (
                <button
                  className="act"
                  data-on={showTerrain}
                  aria-pressed={showTerrain}
                  onClick={() => setShowTerrain((value) => !value)}
                  title="Toggle raster-DEM hillshade terrain"
                >
                  Terrain
                </button>
              )}
              <Pill tone="info">{activeMode === "cesium" ? "Cesium (regional)" : "MapLibre GL JS"}</Pill>
            </div>
          </div>
          <div
            className="ov-dock"
            ref={dockRef}
            data-open={anyPanelOpen}
            data-compact={compact}
            style={{ "--tools-top": `${toolInsets.top}px` } as CSSProperties}
          >
            {SPATIAL_PANELS.map((panel) => (
              <OverlayPanel
                key={panel.id}
                id={panel.id}
                title={panel.title}
                open={panels.isOpen(panel.id) && !(panel.flatOnly && !flat)}
                onClose={() => panels.close(panel.id)}
              >
                {panelBody[panel.id]}
              </OverlayPanel>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
