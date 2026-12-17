// A stand-in for maplibregl.Map in jsdom, which has no WebGL. It records the
// handlers the code under test binds, so a test can fire map events at them,
// and answers the projection and feature queries the pin panel makes.
import { vi } from "vitest";
import type * as maplibregl from "maplibre-gl";

type Handler = (event: unknown) => void;

export interface FakeFeature {
  id?: string | number;
  layer: { id: string };
  geometry: { type: "Point"; coordinates: [number, number] };
  properties: Record<string, unknown>;
}

export interface FakeMap {
  map: maplibregl.Map;
  /** Rendered layer ids; getLayer answers only for these. */
  layers: Set<string>;
  /** Rendered features of those layers. */
  features: FakeFeature[];
  canvasStyle: { cursor: string };
  /** Call every handler bound for `event` (and `layer`, for delegated ones). */
  fire: (event: string, layer: string | null, payload?: Record<string, unknown>) => void;
}

/** Screen position of a coordinate: 100 px per degree, from 68°W and 19°N. */
export function fakeProject([lng, lat]: [number, number]): { x: number; y: number } {
  return { x: Math.round((lng + 68) * 100), y: Math.round((19 - lat) * 100) };
}

/** The coordinate `fakeProject` puts at (x, y). */
export function fakeUnproject(x: number, y: number): [number, number] {
  return [x / 100 - 68, 19 - y / 100];
}

export function makeFakeMap({ width = 1000, height = 600 }: { width?: number; height?: number } = {}): FakeMap {
  const bound: { event: string; layer: string | null; fn: Handler }[] = [];
  const layers = new Set<string>();
  const features: FakeFeature[] = [];
  const canvasStyle = { cursor: "" };
  const container = { clientWidth: width, clientHeight: height, getBoundingClientRect: () => ({ left: 0, top: 0 }) };

  const rendered = (ids: readonly string[] | undefined) =>
    features.filter((feature) => !ids || ids.includes(feature.layer.id));
  const queryRenderedFeatures = (
    first?: [number, number] | { layers?: string[] },
    second?: { layers?: string[] },
  ) => {
    if (Array.isArray(first)) {
      const [x, y] = first;
      return rendered(second?.layers).filter((feature) => {
        const at = fakeProject(feature.geometry.coordinates);
        return Math.hypot(at.x - x, at.y - y) <= 6;
      });
    }
    return rendered(first?.layers);
  };

  const fake = {
    on(event: string, layerOrFn: string | Handler, fn?: Handler) {
      if (typeof layerOrFn === "function") bound.push({ event, layer: null, fn: layerOrFn });
      else if (fn) bound.push({ event, layer: layerOrFn, fn });
      return fake;
    },
    off(event: string, layerOrFn: string | Handler, fn?: Handler) {
      const layer = typeof layerOrFn === "function" ? null : layerOrFn;
      const handler = typeof layerOrFn === "function" ? layerOrFn : fn;
      const index = bound.findIndex((entry) => entry.event === event && entry.layer === layer && entry.fn === handler);
      if (index >= 0) bound.splice(index, 1);
      return fake;
    },
    once: vi.fn(),
    // getStyle guards teardown in the module's tile-layer effects; an absent
    // style keeps them from faking the layer-removal API.
    isStyleLoaded: () => false,
    getSource: () => undefined,
    getStyle: () => undefined,
    addControl: vi.fn(),
    removeControl: vi.fn(),
    getLayer: (id: string) => (layers.has(id) ? { id } : undefined),
    getZoom: () => 8.4,
    getBearing: () => 0,
    getPitch: () => 0,
    getCenter: () => ({ lng: -66.35, lat: 18.22 }),
    jumpTo: vi.fn(),
    project: fakeProject,
    queryRenderedFeatures,
    getContainer: () => container,
    getCanvas: () => ({ style: canvasStyle }),
  };

  const fire = (event: string, layer: string | null, payload: Record<string, unknown> = {}) => {
    for (const entry of bound.filter((candidate) => candidate.event === event && candidate.layer === layer)) {
      entry.fn(payload);
    }
  };

  return { map: fake as unknown as maplibregl.Map, layers, features, canvasStyle, fire };
}
