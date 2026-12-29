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

/** A surface of triangles. */
export interface SceneMesh {
  id: string;
  /** Changes whenever anything drawn changes; a mesh with the same key is left alone. */
  key: string;
  /** What a click on it reports to onReconstructionPick. */
  pickId?: string;
  /** Lon, lat, height in metres, three numbers per corner. */
  positions: number[];
  /** Three corners per triangle, anticlockwise from the lit side. */
  indices: number[];
  fill: string;
  opacity: number;
  side: SceneSide;
}

export interface SceneLine {
  id: string;
  /** [lon, lat, height in metres]. */
  points: [number, number, number][];
  color: string;
  widthPx: number;
  side: SceneSide;
}

/** A detailed 3D model from a file, of which some or all named parts are shown. */
export interface SceneModel {
  /** A model with the same id is kept, and only changed where it differs. */
  id: string;
  /** What a click reports, as `model/<pickId>/<part>`. */
  pickId: string;
  url: string;
  position: [number, number];
  heightM: number;
  /** Bearing of the model's own +y. */
  headingDegrees: number;
  /** Names of the parts to show, and of all there are. */
  parts: string[];
  allParts: string[];
  /** Left out: its own colours. */
  fill?: string;
  opacity?: number;
  side: SceneSide;
  /** Only what lies inside [west, south, east, north] is drawn. */
  clip: [number, number, number, number] | null;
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
  meshes?: SceneMesh[];
  lines?: SceneLine[];
  models?: SceneModel[];
  /** Colour models by how each part is known, in place of their own colours. */
  showCertainty?: boolean;
  ground: SceneGround[];
}

export interface ReconstructionCamera {
  target: [number, number];
  targetHeightM: number;
  headingDegrees: number;
  pitchDegrees: number;
  rangeM: number;
}
