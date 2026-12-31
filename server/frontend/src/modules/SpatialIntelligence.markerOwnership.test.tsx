import { render, waitFor } from "@testing-library/react";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { priisData } from "../data/mockData";

// jsdom has no WebGL, so canvas.getContext("webgl2"/"webgl") always returns
// null. useSpatialRuntime probes it directly before reaching the mocked
// RuntimeFactory below, so without this stub the module would always take
// the "graphics unavailable" branch and never boot the fake runtime this
// suite exercises.
let getContextSpy: MockInstance<typeof HTMLCanvasElement.prototype.getContext>;
beforeAll(() => {
  getContextSpy = vi
    .spyOn(HTMLCanvasElement.prototype, "getContext")
    .mockReturnValue({} as unknown as RenderingContext);
});
afterAll(() => {
  getContextSpy.mockRestore();
});

// Every Marker the module builds, so a test can assert both that markers appear
// on a freshly-booted map and that the previous map's markers were removed.
const markers: { added: number; removed: boolean; map?: object }[] = [];

vi.mock("maplibre-gl", () => {
  class FakeMarker {
    private readonly record: (typeof markers)[number] = { added: 0, removed: false };
    constructor() {
      markers.push(this.record);
    }
    setLngLat() {
      return this;
    }
    addTo(map: object) {
      this.record.map = map;
      this.record.added += 1;
      return this;
    }
    remove() {
      this.record.removed = true;
      return this;
    }
  }
  // The module does `import * as maplibregl`, so these must be named exports.
  return { Marker: FakeMarker, Map: class {}, NavigationControl: class {}, ScaleControl: class {} };
});

// A distinct fake map per boot, mirroring how a 2D/3D switch swaps
// mapRef.current behind the same ref object.
function makeFakeRuntime() {
  // getStyle guards teardown in the module's tile-layer effects (they skip
  // cleanup once the underlying map has no style, e.g. after runtime.destroy());
  // returning undefined here keeps that guard false without having to fake the
  // rest of the layer-removal API this test doesn't otherwise exercise.
  const map = {
    isStyleLoaded: () => false,
    on: vi.fn(),
    off: vi.fn(),
    once: vi.fn(),
    getSource: () => undefined,
    getStyle: () => undefined,
    // GisViewerControls binds a scale bar; getCenter/getZoom below also
    // serve its starting-extent record.
    addControl: vi.fn(),
    removeControl: vi.fn(),
    // Read by the coordinate readout and the URL-fragment writer.
    getLayer: () => undefined,
    getZoom: () => 8.4,
    getBearing: () => 0,
    getPitch: () => 0,
    getCenter: () => ({ lng: -66.35, lat: 18.22 }),
    // A remount re-reads the fragment the previous mount wrote and restores it.
    jumpTo: vi.fn(),
  };
  return {
    initialize: vi.fn(() => Promise.resolve()),
    destroy: vi.fn(),
    setView: vi.fn(),
    getView: vi.fn(() => ({ center: [0, 0] as [number, number], zoom: 0 })),
    setInsets: vi.fn(),
    resize: vi.fn(),
    onBasemapError: vi.fn(() => () => undefined),
    getMapLibreInstance: vi.fn(() => map),
  };
}

const firstMap = makeFakeRuntime().getMapLibreInstance();
const refs = { mapRef: { current: firstMap as typeof firstMap | null }, runtimeRef: { current: makeFakeRuntime() }, hostRef: {current:null} };
let activeMap: typeof firstMap | null = firstMap;
let runtimeMode: "maplibre" | "cesium" = "maplibre";
vi.mock("../spatial/runtime/useSpatialRuntime", () => ({
 useSpatialRuntime: () => ({...refs, mapInstance:activeMap, ready:true, activeMode:runtimeMode, tilesFailed:false, setTilesFailed:vi.fn(), fallbackReason:null, graphicsUnavailableReason:null}),
}));

const { SpatialIntelligence } = await import("./SpatialIntelligence");

describe("SpatialIntelligence marker lifecycle across runtime swaps", () => {
  beforeEach(() => {
    markers.length = 0;
    activeMap=firstMap;refs.mapRef.current=firstMap;runtimeMode="maplibre";
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })),
    );
  });

  it("rebinds to new ready map object even when readiness and mode are batched unchanged", async () => {
    const props={data:priisData,selection:null,setSelection:vi.fn()};
    const view = render(<SpatialIntelligence {...props}/>);
    await waitFor(()=>expect(markers.length).toBeGreaterThan(0));
    const initial=[...markers], count=initial.length;
    expect(initial.every(m=>m.map===firstMap&&m.added===1&&!m.removed)).toBe(true);
    // React may coalesce not-ready to ready: old ref is retained; map object changes.
    activeMap=makeFakeRuntime().getMapLibreInstance();
    refs.mapRef.current=activeMap;
    view.rerender(<SpatialIntelligence {...props}/>);
    await waitFor(()=>expect(markers.filter(m=>m.map===activeMap&&!m.removed)).toHaveLength(count));
    expect(initial.every(m=>m.removed)).toBe(true);
    const current=markers.filter(m=>m.map===activeMap&&!m.removed);
    view.unmount();expect(current.every(m=>m.removed)).toBe(true);
  });

  it("rebuilds markers after two 3D roundtrips even while readiness remains true", async () => {
    const props={data:priisData,selection:null,setSelection:vi.fn()};
    const view=render(<SpatialIntelligence {...props}/>);
    await waitFor(()=>expect(markers.length).toBeGreaterThan(0));
    const count=markers.length;
    for(let round=0;round<2;round++){
      const previous=markers.filter(m=>!m.removed);
      runtimeMode="cesium";activeMap=null;refs.mapRef.current=null;
      view.rerender(<SpatialIntelligence {...props}/>);
      await waitFor(()=>expect(previous.every(m=>m.removed)).toBe(true));
      expect(markers.filter(m=>!m.removed)).toHaveLength(0);
      runtimeMode="maplibre";activeMap=makeFakeRuntime().getMapLibreInstance();refs.mapRef.current=activeMap;
      view.rerender(<SpatialIntelligence {...props}/>);
      await waitFor(()=>expect(markers.filter(m=>!m.removed&&m.map===activeMap)).toHaveLength(count));
      expect(markers.filter(m=>!m.removed)).toHaveLength(count);
    }
    view.unmount();expect(markers.every(m=>m.removed)).toBe(true);
  });
});
