/**
 * What the Reconstruction tool hands a 3D runtime to draw. Runtime-neutral
 * data: which dates, sources and certainty produced it is decided in
 * ../reconstruction, and only the drawn result crosses over.
 */

/** Which side of the swipe divider something is drawn on. */
export type SceneSide = "both" | "left" | "right";

/** A footprint raised from `baseM` to `topM`, in metres above the site's ground. */
export interface SceneVolume {
  id: string;
  /** Open ring of [lon, lat] corners. */
  ring: [number, number][];
  baseM: number;
  topM: number;
  /** CSS colours. */
  fill: string;
  edge: string;
  /** 1 is solid. */
  opacity: number;
  side: SceneSide;
}

/** A dated aerial photo draped on the ground of the site. */
export interface SceneGround {
  datasetId: string;
  urlTemplate: string;
  minZoom: number;
  maxZoom: number;
  attribution: string;
  side: SceneSide;
}

/**
 * How an aerial photo is loading. "partial": some of it could not be loaded.
 * "failed": none of it could.
 */
export type GroundStatus = "loading" | "partial" | "failed";

export interface ReconstructionScene {
  /** [west, south, east, north] of the site. */
  bounds: [number, number, number, number];
  volumes: SceneVolume[];
  ground: SceneGround[];
}

export interface ReconstructionCamera {
  target: [number, number];
  targetHeightM: number;
  headingDegrees: number;
  pitchDegrees: number;
  rangeM: number;
}
