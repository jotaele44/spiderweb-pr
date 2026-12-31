import type * as maplibregl from "maplibre-gl";

import type { GroundStatus, ReconstructionCamera, ReconstructionScene } from "./reconstructionScene";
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

/** A parsed glTF and the column-major matrix that puts its z-up local metres on the globe. */
export interface VizGltfScene {
  gltf: object;
  transform: number[];
}

export type Unsubscribe = () => void;

/**
 * How much of each edge of the map is covered by overlay chrome, in CSS pixels.
 * The map itself always fills the viewport (spatial-first profile, federation
 * GUI standard 4.1); insets only tell camera moves where the uncovered area is.
 */
export interface ViewInsets {
  top: number;
  right: number;
  bottom: number;
  left: number;
}

export const NO_INSETS: ViewInsets = { top: 0, right: 0, bottom: 0, left: 0 };

/**
 * Pixel offset from the middle of the map container to the middle of the area
 * the insets leave uncovered, as [x, y]; null when the two coincide.
 */
export function insetOffset(insets: ViewInsets): [number, number] | null {
  const x = (insets.left - insets.right) / 2;
  const y = (insets.top - insets.bottom) / 2;
  return x === 0 && y === 0 ? null : [x, y];
}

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
  /**
   * Record the area covered by overlays. Must not move the camera: it only
   * changes where the next resetView/setView centres its target.
   */
  setInsets(insets: ViewInsets): void;
  resize(): void;
  onBasemapError(listener: () => void): Unsubscribe;
  /** Replace the site markers and boundary outlines drawn over the scene. */
  setOverlays?(overlays: SceneOverlays): void;
  /**
   * 3D only. Show a site reconstruction in place of the normal scene, or put
   * the normal scene and its camera back with null.
   */
  setReconstruction?(scene: ReconstructionScene | null): void;
  /** Swipe divider position across the uncovered area, 0 (left) to 1 (right). */
  setReconstructionSplit?(position: number): void;
  /** Aim the camera so the view fits, centred, in the uncovered area. */
  flyToReconstruction?(view: ReconstructionCamera, options?: { animate?: boolean }): void;
  /** Called when an aerial photo is added, or some or all of it cannot be loaded. */
  onReconstructionGroundStatus?(listener: (datasetId: string, status: GroundStatus) => void): Unsubscribe;
  /** Called with a model's `pickId` when its file cannot be loaded. */
  onReconstructionModelError?(listener: (pickId: string) => void): Unsubscribe;
  /** 3D only. Follow clicks on parts of a reconstruction that have a `pickId`. */
  onReconstructionPick?(listener: (id: string) => void): Unsubscribe;
  /**
   * 3D only. Show one scene of the visualization engine alone, or put the
   * normal scene and its camera back with null. Not together with a reconstruction.
   */
  setVizScene?(scene: VizGltfScene | null, onError?: () => void): void;
}
