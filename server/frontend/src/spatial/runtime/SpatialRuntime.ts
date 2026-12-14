import type * as maplibregl from "maplibre-gl";

import type { SceneOverlays } from "./sceneOverlays";

export interface CameraView {
  center: [number, number];
  zoom: number;
}

export interface SpatialSceneConfig {
  basemapStyle: maplibregl.StyleSpecification;
  /** Source id within basemapStyle used to scope onBasemapError to base-map tile failures. */
  basemapSourceId: string;
  initialView: CameraView;
}

export type Unsubscribe = () => void;

/**
 * Minimal lifecycle contract shared by map runtimes (MapLibre today, a future
 * regional Cesium mode later). Deliberately narrow: only what
 * SpatialIntelligence.tsx actually uses today. Layer/selection APIs are
 * added once a second runtime implementation needs a shared contract for
 * them.
 *
 * `setOverlays` is optional: the MapLibre runtime leaves it out, because the
 * 2D module draws its own markers and layers on the raw map. The Cesium
 * runtime has no such escape hatch, so the module hands it what to draw.
 */
export interface SpatialRuntime {
  initialize(container: HTMLElement, config: SpatialSceneConfig): Promise<void>;
  destroy(): void;
  resetView(options?: { animate?: boolean }): void;
  setView(view: CameraView, options?: { animate?: boolean; speed?: number }): void;
  getView(): CameraView;
  resize(): void;
  onBasemapError(listener: () => void): Unsubscribe;
  /** Replace the site markers and boundary outlines drawn over the scene. */
  setOverlays?(overlays: SceneOverlays): void;
}
