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
import { ReconstructionOverlay } from "../spatial/reconstruction/ReconstructionOverlay";
import { ReconstructionPanel } from "../spatial/reconstruction/ReconstructionPanel";
import { useReconstruction } from "../spatial/reconstruction/useReconstruction";
import { VizPanel } from "../spatial/viz/VizPanel";
import { VizSceneOverlay } from "../spatial/viz/VizSceneOverlay";
import type { VizScene } from "../spatial/viz/vizScene";
import { useVizDrawing } from "../spatial/viz/useVizDrawing";
import type { SpatialRuntimeMode } from "../spatial/runtime/RuntimeFactory";
import { useSpatialTools, SpatialToolsPanel } from "./SpatialToolsPanel";
import { GisViewerControls, useGisViewer } from "./GisViewerControls";
import { createGisClient } from "../spatial/gis/gisApi";
import { BUILTIN_LAYER_DEFS, addPaintLayers, groupLayers, layerDefs, removePaintLayers, sourceIdFor, type LayerDef } from "../spatial/layers/layerAdapter";
import { LayerTree, layerStatusText, type LayerStatus } from "../spatial/layers/LayerTree";

import { boundaryLines, type SceneLine, type SceneSite } from "../spatial/runtime/sceneOverlays";
import { PinInfoPanel } from "../components/pin-info";
import type { PinRecordOptions } from "../components/pin-info";
import { useMapPinPanel, type PinLayer } from "../spatial/pins/useMapPinPanel";

export { layerStatusText };
export type { LayerStatus };

type MarkerLayerKey = "contracts" | "infrastructure" | "sensitive" | "anomaly";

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

// AWS's free public Terrarium elevation tiles — no API key, same free-public-tile
// precedent as the OSM basemap and already proven in aguayluz-pr/ovnis-pr/skywatcher-pr.
// This is MapLibre-side raster-dem hillshade only; Cesium's real GEBCO-based terrain
// remains Phase 4 (see CesiumRegionalRuntime.ts) and is untouched by this.
const TERRAIN_DEM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png";
const TERRAIN_SOURCE_ID = "terrain-dem";
const TERRAIN_ATTRIBUTION = "Terrain: AWS Terrarium (Mapzen/Joerd)";

/** How the pin panel titles a site: its name, then its kind. */
const SITE_RECORD: PinRecordOptions = { titleKey: "name", subtitleKey: "kind" };

const MARKER_LABELS: Record<MarkerLayerKey, string> = {
  contracts: "Contracts",
  infrastructure: "Infrastructure",
  sensitive: "Sensitive sites",
  anomaly: "Anomalies",
};

const MARKER_LAYER_KEYS = Object.keys(MARKER_LABELS) as MarkerLayerKey[];
const MUNICIPIOS = BUILTIN_LAYER_DEFS[0];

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

/**
 * One catalog layer on the 2D map, mounted only while it is switched on. Any
 * number of these can be on at once, which a fixed list of hooks could not do.
 * Rendered as native GL layers, not DOM markers: a point layer of a few
 * thousand features would be a real rendering cost as one element each.
 */
function GeoJsonMapLayer({
  mapRef,
  ready,
  def,
  onStatus,
}: {
  mapRef: React.MutableRefObject<maplibregl.Map | null>;
  ready: boolean;
  def: LayerDef;
  onStatus: (layerId: string, status: LayerStatus) => void;
}) {
  const sourceId = sourceIdFor(def.id);
  useGeoJsonLayer({
    mapRef,
    ready,
    sourceId,
    url: `${API_BASE}${def.path}`,
    isOn: true,
    onStatus: (status) => onStatus(def.id, status),
    addLayers: (map, id) => addPaintLayers(map, def, id),
    removeLayers: (map) => removePaintLayers(map, sourceId),
  });
  return null;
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
  { id: "section", label: "Section", title: "Cross-section and visualization", flatOnly: false },
  { id: "reconstruction", label: "Reconstruction", title: "Site reconstruction over time", flatOnly: false },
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
  const [layerStatus, setLayerStatus] = useState<Record<string, LayerStatus | undefined>>({});
  const panels = useOverlayLayout("spiderweb_overlay_panels", SPATIAL_PANEL_IDS, {
    exclusive: compact,
    legacyCollapsedKeys: LEGACY_PANEL_KEYS,
  });
  // 3D only, and only while its panel is open: closing the panel, leaving the
  // tab or switching to 2D puts the normal scene back.
  const reconstructing = mode === "full" && mapReady && activeMode === "cesium" && panels.isOpen("reconstruction");
  const reconstruction = useReconstruction({ runtimeRef, active: reconstructing });
  // A 3D scene of the visualization engine, kept until it is closed. The
  // reconstruction comes first, because both replace the normal scene.
  const [vizScene, setVizScene] = useState<VizScene | null>(null);
  const [brokenVizScene, setBrokenVizScene] = useState<VizScene | null>(null);
  const shownVizScene = mode === "full" && mapReady && activeMode === "cesium" && !reconstructing ? vizScene : null;
  useEffect(() => {
    const runtime = runtimeRef.current;
    if (!shownVizScene) return;
    runtime?.setVizScene?.(shownVizScene, () => setBrokenVizScene(shownVizScene));
    return () => runtime?.setVizScene?.(null);
  }, [shownVizScene, runtimeRef]);
  const launcherRef = useRef<HTMLDivElement>(null);
  const dockRef = useRef<HTMLDivElement>(null);
  // What the launcher and the dock cover, on top of the workbench chrome.
  const [toolInsets, setToolInsets] = useState({ top: 0, right: 0, bottom: 0 });
  const [markerLayers, setMarkerLayers] = useState<Record<MarkerLayerKey, boolean>>({
    contracts: true,
    infrastructure: true,
    sensitive: true,
    anomaly: true,
  });
  // Catalog layers by id. Only the built-in ones have an entry until toggled;
  // a missing entry is off.
  const [layers, setLayers] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(BUILTIN_LAYER_DEFS.map((def) => [def.id, def.defaultOn])),
  );

  const setStatus = useCallback(
    (key: string, status: LayerStatus) =>
      setLayerStatus((prev) => (prev[key] === status ? prev : { ...prev, [key]: status })),
    [],
  );
  const setMunicipiosStatus = (status: LayerStatus) => setStatus("municipios", status);

  // Municipios is the one layer with two deliveries (Martin vector tiles or
  // GeoJSON) and a GEOID feature-state key for the density overlay, so it
  // keeps its own wiring; every other layer goes through GeoJsonMapLayer.
  const municipiosViaMartin = MUNICIPIOS_DELIVERY === "martin";
  const municipiosOn = layers.municipios ?? false;

  useVectorTileLayer({
    mapRef,
    ready: mapReady,
    sourceId: "mvt-municipios",
    martinSourceId: "municipios",
    sourceLayer: "municipios",
    isOn: municipiosOn && municipiosViaMartin,
    onStatus: setMunicipiosStatus,
    promoteId: "GEOID",
    addLayers: (map, sourceId, sourceLayer) => addPaintLayers(map, MUNICIPIOS, sourceId, sourceLayer),
    removeLayers: (map) => removePaintLayers(map, "mvt-municipios"),
  });
  useGeoJsonLayer({
    mapRef,
    ready: mapReady,
    sourceId: "geo-municipios",
    url: `${API_BASE}${MUNICIPIOS.path}`,
    isOn: municipiosOn && !municipiosViaMartin,
    onStatus: setMunicipiosStatus,
    promoteId: "GEOID",
    addLayers: (map, id) => addPaintLayers(map, MUNICIPIOS, id),
    removeLayers: (map) => removePaintLayers(map, "geo-municipios"),
  });
  const municipiosSourceId = municipiosViaMartin ? "mvt-municipios" : "geo-municipios";

  // 3D view: the Cesium runtime has no raw map to draw on, so it is handed the
  // same sites the 2D markers show (by the same marker toggles) and, while the
  // Municipios layer is on, the municipio outlines.
  const sceneSites = useMemo<SceneSite[]>(() => {
    const sites: SceneSite[] = [];
    for (const site of data.sites) {
      const hasContracts = data.contracts.some((c) => c.site === site.id && c.amount > 0);
      const anomaly = data.anomalies.some((a) => a.siteId === site.id);
      const visible =
        (markerLayers.sensitive && (site.sensitive ?? false)) ||
        (markerLayers.infrastructure && !!site.infrastructure_class) ||
        (markerLayers.contracts && hasContracts) ||
        (markerLayers.anomaly && anomaly);
      if (!visible) continue;
      sites.push({
        id: site.id,
        name: site.name,
        lng: site.lng,
        lat: site.lat,
        tone: anomaly ? "anomaly" : site.sensitive ? "sensitive" : "default",
      });
    }
    return sites;
  }, [data, markerLayers]);
  const wantSceneBoundaries = activeMode === "cesium" && mapReady && municipiosOn;
  const [sceneBoundaries, setSceneBoundaries] = useState<SceneLine[]>([]);
  useEffect(() => {
    if (!wantSceneBoundaries) return;
    const controller = new AbortController();
    fetch(`${API_BASE}${MUNICIPIOS.path}`, { signal: controller.signal })
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((geojson: unknown) => {
        setSceneBoundaries(boundaryLines(geojson));
        // Replaces whatever the 2D delivery last reported for this layer.
        setStatus("municipios", "loaded");
      })
      .catch((error: unknown) => {
        if (error instanceof DOMException && error.name === "AbortError") return;
        // No boundaries is a degraded 3D view, not a broken one: markers still draw.
        setSceneBoundaries([]);
        setStatus("municipios", "error");
      });
    return () => controller.abort();
  }, [wantSceneBoundaries, setStatus]);
  useEffect(() => {
    if (activeMode !== "cesium" || !mapReady) return;
    runtimeRef.current?.setOverlays?.({ sites: sceneSites, boundaries: wantSceneBoundaries ? sceneBoundaries : [] });
  }, [activeMode, mapReady, runtimeRef, sceneSites, sceneBoundaries, wantSceneBoundaries]);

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
  // Ids switched on, whether or not the catalog (which arrives through the
  // viewer below) lists them yet.
  const switchedOnLayers = useMemo(() => Object.keys(layers).filter((id) => layers[id]), [layers]);
  const gisSourceIdFor = useCallback(
    (layerId: string) => (layerId === "municipios" ? municipiosSourceId : sourceIdFor(layerId)),
    [municipiosSourceId],
  );
  // A saved view can name layers before the catalog has loaded, so ids are
  // kept as given; an id the catalog never lists is simply never drawn.
  const applyGisLayerVisibility = useCallback((visible: Record<string, boolean>) => {
    setLayers((current) => {
      const next = { ...current };
      for (const [layerId, on] of Object.entries(visible)) {
        if (/^[A-Za-z0-9_]+$/.test(layerId)) next[layerId] = on;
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
    activeLayers: switchedOnLayers,
    sourceIdFor: gisSourceIdFor,
    applyLayerVisibility: applyGisLayerVisibility,
  });
  const gisCatalog = gisViewer.catalog;
  // The catalog drives the layer list once it arrives; until then, or if the
  // backend cannot be reached, the built-in layers are all there is.
  const catalogDefs = useMemo(() => layerDefs(gisCatalog), [gisCatalog]);
  // Queries name only layers the catalog knows: a saved view may have switched
  // on an id this backend does not serve, and the API rejects unknown layers.
  const activeBackendLayers = useMemo(
    () => catalogDefs.filter((def) => layers[def.id]).map((def) => def.id),
    [catalogDefs, layers],
  );
  const layerGroups = useMemo(() => groupLayers(catalogDefs), [catalogDefs]);
  // Point layers that get the pin panel: every point or mixed catalog layer
  // switched on, by the circle layer addPaintLayers draws for it.
  const pinLayers = useMemo<PinLayer[]>(
    () =>
      catalogDefs
        .filter((def) => layers[def.id] && def.shape !== "polygon")
        .map((def) => ({ id: `${sourceIdFor(def.id)}-circle`, title: def.title })),
    [catalogDefs, layers],
  );
  const toggleLayer = useCallback(
    (layerId: string) => {
      setLayers((current) => ({ ...current, [layerId]: !current[layerId] }));
      setLayerStatus((current) => (current[layerId] === undefined ? current : { ...current, [layerId]: undefined }));
    },
    [],
  );
  const spatialToolsGis = useMemo(() => ({
    client: gisClient,
    activeLayers: () => activeBackendLayers,
    exportable: (layerId: string) => gisCatalog?.layers.find((layer) => layer.layer_id === layerId)?.exportable ?? false,
  }), [activeBackendLayers, gisCatalog, gisClient]);

  // Only attaches when the MapLibre (2D) runtime is active — mapRef stays
  // null in Cesium mode, so these tools simply don't render there yet.
  const spatialTools = useSpatialTools({ mapRef, mapReady, targets: spatialToolTargets, interactionLockRef: spatialToolActiveRef, gis: spatialToolsGis });
  // Drawing for the visualization panel and the tools above share one click lock,
  // so starting either one switches the other off in the same update.
  // Keep this after useSpatialTools: its effect must take the lock after that one lets go.
  const vizDrawing = useVizDrawing({
    mapRef,
    mapReady: mapReady && activeMode === "maplibre",
    interactionLockRef: spatialToolActiveRef,
    onStart: () => spatialTools.setMode("off"),
  });
  const setSpatialToolMode: typeof spatialTools.setMode = (next) => {
    if (next !== "off") vizDrawing.cancel();
    spatialTools.setMode(next);
  };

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
  const insetStyle = {
    "--map-inset-top": `${insets.top}px`,
    "--map-inset-right": `${insets.right}px`,
    "--map-inset-bottom": `${insets.bottom}px`,
    "--map-inset-left": `${insets.left}px`,
  } as CSSProperties;

  const failedLayers = catalogDefs.filter((def) => layers[def.id] && layerStatus[def.id] === "error");

  const flat = activeMode === "maplibre";
  const full = mode === "full";

  // Pin information panel: hover a site marker or a catalog point for the
  // preview, click it for the full panel. 2D map only, and not while hidden.
  const { frameRef: pinFrameRef, bindMarker, panelProps: pinPanelProps, cameraInsets } = useMapPinPanel({
    mapRef,
    ready: mapReady && flat,
    enabled: mapReady && flat && mode !== "hidden",
    view: `${mode}:${activeMode}`,
    insets,
    pinLayers,
    onSelect: setSelection,
    lockedRef: spatialToolActiveRef,
  });
  // The camera also keeps clear of the open full panel. A layout effect, so a
  // click that opens the panel and selects a site has its insets in place
  // before the selection's camera move (a passive effect) runs.
  useLayoutEffect(() => {
    runtimeRef.current?.setInsets(cameraInsets);
  }, [cameraInsets, runtimeRef, mapReady, activeMode]);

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
    const unbind: (() => void)[] = [];
    data.sites.forEach((site) => {
      const siteContracts = data.contracts.filter((c) => c.site === site.id);
      const contractTotal = siteContracts.reduce((sum, c) => sum + c.amount, 0);
      const anomaly = data.anomalies.find((a) => a.siteId === site.id);
      const visible =
        (markerLayers.sensitive && (site.sensitive ?? false)) ||
        (markerLayers.infrastructure && !!site.infrastructure_class) ||
        (markerLayers.contracts && contractTotal > 0) ||
        (markerLayers.anomaly && !!anomaly);
      if (!visible) return;
      const el = document.createElement("button");
      el.type = "button";
      el.className = "map-marker";
      const sizePx = Math.max(14, Math.sqrt(contractTotal / 1_000_000) * 5);
      const size = `${sizePx}px`;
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
      // Hover previews the site in the pin panel; click opens it in full and
      // selects it, so the inspector follows as it always has.
      unbind.push(bindMarker(el, {
        item: {
          id: `site:${site.id}`,
          title: site.name,
          layer: "Site",
          // The whole record: the site and everything the workbench ties to it.
          properties: {
            ...site,
            contract_total: contractTotal,
            contracts: siteContracts,
            events: data.events.filter((event) => event.siteId === site.id),
            anomalies: data.anomalies.filter((a) => a.siteId === site.id),
          },
          selection: anomaly && markerLayers.anomaly ? { kind: "anomaly", id: anomaly.id } : { kind: "site", id: site.id },
          recordOptions: SITE_RECORD,
        },
        lngLat: [site.lng, site.lat],
        radius: sizePx / 2,
      }));
      const marker = new maplibregl.Marker({ element: el })
        .setLngLat([site.lng, site.lat])
        .addTo(map);
      markersRef.current.push(marker);
    });

    return () => {
      unbind.forEach((release) => release());
      markersRef.current.forEach((m) => m.remove());
      markersRef.current = [];
    };
  }, [data, markerLayers, bindMarker, mapRef, mapReady]);

  const panelBody: Record<SpatialPanelId, React.ReactNode> = {
    search: flat ? <GisViewerControls {...gisViewer} /> : null,
    layers: (
      <>
        <h2>Layer control</h2>
        {MARKER_LAYER_KEYS.map((key) => (
          <button
            key={key}
            className="navbtn"
            data-active={markerLayers[key]}
            aria-pressed={markerLayers[key]}
            onClick={() => setMarkerLayers((cur) => ({ ...cur, [key]: !cur[key] }))}
          >
            <span>{MARKER_LABELS[key]}</span>
            <span>{layerStatusText(markerLayers[key])}</span>
          </button>
        ))}
        <LayerTree
          groups={layerGroups}
          layers={layers}
          status={layerStatus}
          drawable={flat}
          onToggle={toggleLayer}
        />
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
    tools: flat ? <SpatialToolsPanel {...spatialTools} setMode={setSpatialToolMode} /> : null,
    imagery: flat ? <ImageryPanel {...imagery.panelProps} /> : null,
    access: flat ? (
      <AccessPointsPanel controller={accessPoints} />
    ) : (
      <p className="ap-note" role="note">
        Access-point layers are drawn in the 2D map only. Switch to 2D to see them.
      </p>
    ),
    section: (
      <>
        <ControlCrossSection />
        <VizPanel
          drawing={vizDrawing}
          onShowScene={(scene) => {
            panels.close("reconstruction");
            setVizScene(scene);
            setSpatialMode("cesium");
          }}
        />
      </>
    ),
    reconstruction: flat ? (
      <div className="recon-panel" role="note">
        <span>Reconstructions are drawn in the 3D scene.</span>
        <button className="act" onClick={() => setSpatialMode("cesium")}>Switch to 3D</button>
      </div>
    ) : (
      <ReconstructionPanel controller={reconstruction} />
    ),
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
      {/* The map is the backdrop: it fills the whole window, beneath the
          classification banner and the workbench chrome, and is never resized
          by them. Everything else here floats on top. */}
      <div
        className="map-col"
        role="region"
        aria-label="Spatial map"
        data-mode={mode}
        inert={mode === "hidden" || undefined}
        style={insetStyle}
        ref={pinFrameRef}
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
        {/* Catalog layers draw on the map whether or not the Layers panel is open. */}
        {flat &&
          catalogDefs
            .filter((def) => def.id !== "municipios" && layers[def.id])
            .map((def) => (
              <GeoJsonMapLayer key={def.id} mapRef={mapRef} ready={mapReady} def={def} onStatus={setStatus} />
            ))}
        {reconstructing && <ReconstructionOverlay controller={reconstruction} />}
        {shownVizScene && (
          <VizSceneOverlay
            scene={shownVizScene}
            broken={brokenVizScene === shownVizScene}
            onClose={() => setVizScene(null)}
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
            <span>Layer data unavailable — backend offline: {failedLayers.map((def) => def.title).join(", ")}</span>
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
        {/* In the map's box, not MapLibre's canvas container, so it stacks
            above the map and below every piece of chrome. */}
        {pinPanelProps && <PinInfoPanel {...pinPanelProps} />}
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
