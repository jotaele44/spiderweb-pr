import * as maplibregl from "maplibre-gl";
import maplibreWorkerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { addArchipelagoCoastline } from "../config/archipelago";
import { REGIONAL_CAMERA_CONSTRAINTS } from "../config/regionalScene";
import { NO_INSETS, insetOffset } from "./SpatialRuntime";
import type { CameraView, SpatialRuntime, SpatialSceneConfig, Unsubscribe, ViewInsets } from "./SpatialRuntime";

maplibregl.setWorkerUrl(maplibreWorkerUrl);

export class MapLibreRuntime implements SpatialRuntime {
  private map: maplibregl.Map | null = null;
  private finishInitialization: (() => void) | null = null;
  private initialized = false;
  private initialView: CameraView | null = null;
  private basemapSourceId = "";
  private insets: ViewInsets = NO_INSETS;
  private readonly basemapErrorListeners = new Set<() => void>();

  initialize(container: HTMLElement, config: SpatialSceneConfig): Promise<void> {
    this.initialized = false;
    this.basemapSourceId = config.basemapSourceId;
    this.initialView = config.initialView;
    const map = new maplibregl.Map({
      container,
      center: config.initialView.center,
      zoom: config.initialView.zoom,
      minZoom: REGIONAL_CAMERA_CONSTRAINTS.mapLibre.minimumZoom,
      maxZoom: REGIONAL_CAMERA_CONSTRAINTS.mapLibre.maximumZoom,
      maxBounds: REGIONAL_CAMERA_CONSTRAINTS.bounds,
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-left");
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 120, unit: "metric" }), "bottom-right");
    // Scoping to basemapSourceId keeps benign per-tile/abort noise for other
    // sources (backend GeoJSON layers report their own status separately) out
    // of the basemap-error signal.
    map.on("error", (e: maplibregl.ErrorEvent) => {
      if ("sourceId" in e && e.sourceId === this.basemapSourceId) {
        this.basemapErrorListeners.forEach((listener) => listener());
      }
    });
    this.map = map;
    return new Promise<void>((resolve) => {
      let finished = false;
      const finish = () => {
        if (finished) return;
        finished = true;
        map.off("style.load", finish);
        if (this.finishInitialization === finish) this.finishInitialization = null;
        this.initialized = true;
        resolve();
      };
      this.finishInitialization = finish;

      // Register readiness before style initialization begins. Passing the
      // style into the constructor races Firefox: style.load can occur before
      // our listener exists, while probing isStyleLoaded() that early can
      // itself warn that no style has been added. Explicit setStyle() makes
      // the event ordering deterministic across engines.
      // The shoreline goes in first, so it is there when initialize() resolves.
      // Its own listener, because destroy() also calls finish, before any style.
      map.once("style.load", () => addArchipelagoCoastline(map));
      map.on("style.load", finish);
      map.setStyle(config.basemapStyle);
    });
  }

  destroy(): void {
    this.finishInitialization?.();
    this.finishInitialization = null;
    this.initialized = false;

    const map = this.map;
    this.map = null;
    if (map) {
      try {
        map.remove();
      } catch (error) {
        // React StrictMode deliberately mounts and immediately tears down once in
        // development. Firefox can enter MapLibre's remove() before its WebGL
        // painter exists; MapLibre then throws while dereferencing painter.destroy.
        // That is a teardown-only race, not an initialized-runtime failure.
        const message = error instanceof Error ? error.message : String(error);
        const prePainterTeardown =
          error instanceof TypeError &&
          /painter/i.test(message) &&
          /(undefined|destroy)/i.test(message);
        if (!prePainterTeardown) throw error;
      }
    }
    this.initialView = null;
    this.basemapErrorListeners.clear();
  }

  resetView(options?: { animate?: boolean }): void {
    if (!this.initialView) return;
    this.setView(this.initialView, { animate: options?.animate });
  }

  setView(view: CameraView, options?: { animate?: boolean; speed?: number }): void {
    if (!this.map) return;
    // Overlays cover part of the map, so aim the target at the middle of the
    // uncovered area. `offset` applies to this move only; unlike `padding` it
    // leaves no state behind, so opening or closing a panel later never shifts
    // the camera.
    const offset = insetOffset(this.insets);
    if (options?.animate === false) {
      if (offset) this.map.easeTo({ center: view.center, zoom: view.zoom, offset, duration: 0 });
      else this.map.jumpTo({ center: view.center, zoom: view.zoom });
    } else {
      this.map.flyTo({
        center: view.center,
        zoom: view.zoom,
        speed: options?.speed ?? 1.2,
        ...(offset ? { offset } : {}),
      });
    }
  }

  setInsets(insets: ViewInsets): void {
    this.insets = insets;
  }

  getView(): CameraView {
    if (!this.map) return { center: [0, 0], zoom: 0 };
    const center = this.map.getCenter();
    return { center: [center.lng, center.lat], zoom: this.map.getZoom() };
  }

  resize(): void {
    if (!this.initialized) return;
    this.map?.resize();
  }

  onBasemapError(listener: () => void): Unsubscribe {
    this.basemapErrorListeners.add(listener);
    return () => this.basemapErrorListeners.delete(listener);
  }

  /**
   * MapLibreRuntime-specific escape hatch, not part of SpatialRuntime. Lets
   * the marker code in SpatialIntelligence.tsx and the layer adapter
   * (src/spatial/layers/layerAdapter.ts) operate on the raw maplibregl.Map.
   * The adapter draws catalog layers from GeoJSON; it is MapLibre-only, and
   * PMTiles delivery is not part of it.
   */
  getMapLibreInstance(): maplibregl.Map | null {
    return this.map;
  }
}
