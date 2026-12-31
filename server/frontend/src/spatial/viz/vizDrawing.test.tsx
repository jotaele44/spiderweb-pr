import { act, fireEvent, render, screen } from "@testing-library/react";
import axe from "axe-core";
import type { FeatureCollection } from "geojson";
import type * as maplibregl from "maplibre-gl";
import { useEffect, useRef } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useSpatialTools } from "../../modules/SpatialToolsPanel";
import { drawingCollection, extentFromCorners, extentText, transectText, useVizDrawing, VIZ_DRAW_SOURCE } from "./useVizDrawing";
import { VizPanel } from "./VizPanel";

type Handler = (event: unknown) => void;

class FakeMap {
  handlers = new Set<Handler>();
  sources = new Map<string, { data: FeatureCollection; setData: (d: FeatureCollection) => void }>();
  layers = new Set<string>();
  canvas = { style: { cursor: "" } };
  bounds = [-66.7, 17.9, -66.5, 18.1];
  on(type: string, handler: Handler) { if (type === "click") this.handlers.add(handler); }
  off(_type: string, handler: Handler) { this.handlers.delete(handler); }
  once = vi.fn();
  isStyleLoaded() { return true; }
  getCanvas() { return this.canvas; }
  getSource(id: string) { return this.sources.get(id); }
  addSource(id: string, spec: { data: FeatureCollection }) {
    const source = { data: spec.data, setData: (d: FeatureCollection) => { source.data = d; } };
    this.sources.set(id, source);
  }
  removeSource(id: string) { this.sources.delete(id); }
  getLayer(id: string) { return this.layers.has(id); }
  addLayer(layer: { id: string }) { this.layers.add(layer.id); }
  removeLayer(id: string) { this.layers.delete(id); }
  getBounds() {
    const [w, s, e, n] = this.bounds;
    return { getWest: () => w, getSouth: () => s, getEast: () => e, getNorth: () => n };
  }
  click(lng: number, lat: number) {
    act(() => { for (const h of [...this.handlers]) h({ lngLat: { lng, lat }, point: { x: 0, y: 0 } }); });
  }
}

const SNAPSHOT = {
  id: "pilot", snapshot_id: "pilot_fixture", version: "1.0.0", crs: "EPSG:4326", vertical_datum: "PRVD02",
  extent: [-66.7, 17.9, -66.5, 18.1], layers: [{ layer_id: "dem", kind: "raster_dem" }],
};

let map: FakeMap;
let lock: { current: boolean };
type Tools = Pick<ReturnType<typeof useSpatialTools>, "mode" | "setMode">;
const toolsRef: { current: Tools | null } = { current: null };
const setMode = (mode: Tools["mode"]) => act(() => toolsRef.current?.setMode(mode));

function Harness({ ready = true, panel = true }: { ready?: boolean; panel?: boolean }) {
  const mapRef = useRef(map as unknown as maplibregl.Map);
  const spatialTools = useSpatialTools({ mapRef, mapReady: ready, targets: {}, interactionLockRef: lock });
  const drawing = useVizDrawing({ mapRef, mapReady: ready, interactionLockRef: lock, onStart: () => spatialTools.setMode("off") });
  useEffect(() => {
    toolsRef.current = {
      mode: spatialTools.mode,
      setMode: (next) => { if (next !== "off") drawing.cancel(); spatialTools.setMode(next); },
    };
  });
  return panel ? <VizPanel drawing={drawing} /> : null;
}

async function open(view: "xy" | "section" = "section", props = {}) {
  const result = render(<Harness {...props} />);
  await screen.findByLabelText("View");
  fireEvent.change(screen.getByLabelText("View"), { target: { value: view } });
  return result;
}
const field = (name: RegExp) => screen.getByLabelText<HTMLInputElement>(name);
const drawn = () => map.sources.get(VIZ_DRAW_SOURCE)?.data.features ?? [];

beforeEach(() => {
  map = new FakeMap();
  lock = { current: false };
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ snapshots: [SNAPSHOT] }), { status: 200, headers: { "Content-Type": "application/json" } }))));
});
afterEach(() => { vi.unstubAllGlobals(); });

describe("drawing helpers", () => {
  it("writes the formats the fields read", () => {
    expect(transectText([[-66.6131721, 18.075], [-66.613172, 17.96]])).toBe("-66.61317,18.075; -66.61317,17.96");
    expect(extentText(extentFromCorners([-66.5, 17.9], [-66.7, 18.1]))).toBe("-66.7,17.9,-66.5,18.1");
  });

  it("closes the box of an extent", () => {
    const line = drawingCollection("extent", [[0, 0], [2, 1]]).features[2];
    expect(line.geometry).toEqual({ type: "LineString", coordinates: [[0, 0], [2, 0], [2, 1], [0, 1], [0, 0]] });
  });
});

describe("drawing on the map", () => {
  it("fills the transect from two clicks and releases the click lock", async () => {
    await open();
    fireEvent.click(screen.getByRole("button", { name: "Draw transect on map" }));
    expect(lock.current).toBe(true);
    expect(map.canvas.style.cursor).toBe("crosshair");
    expect(screen.getByRole("status").textContent).toContain("Click the start");
    map.click(-66.6, 18.05);
    expect(screen.getByRole("status").textContent).toContain("Click its end");
    map.click(-66.6, 18.05); // the same point again is ignored
    expect(field(/^Transect/).value).toBe("");
    map.click(-66.6, 17.95);
    expect(field(/^Transect/).value).toBe("-66.6,18.05; -66.6,17.95");
    expect(lock.current).toBe(false);
    expect(map.canvas.style.cursor).toBe("");
    expect(drawn()[2].geometry.type).toBe("LineString");
  });

  it("fills the extent whichever corner comes first, or from the current view", async () => {
    await open("xy");
    fireEvent.click(screen.getByRole("button", { name: "Draw extent on map" }));
    map.click(-66.55, 18.0);
    map.click(-66.65, 18.0); // no height yet
    expect(field(/^Extent/).value).toBe("");
    map.click(-66.65, 17.95);
    expect(field(/^Extent/).value).toBe("-66.65,17.95,-66.55,18");
    fireEvent.click(screen.getByRole("button", { name: "Use current view" }));
    expect(field(/^Extent/).value).toBe("-66.7,17.9,-66.5,18.1");
    map.bounds = [-190, 10, -170, 20];
    fireEvent.click(screen.getByRole("button", { name: "Use current view" }));
    expect(field(/^Extent/).value).toBe("-66.7,17.9,-66.5,18.1");
    expect(screen.getByText(/cannot be used as one box/)).toBeTruthy();
  });

  it("shows a typed transect too, and removes it when the text is not one", async () => {
    await open();
    fireEvent.change(field(/^Transect/), { target: { value: "-66.6,18; -66.6,17.9" } });
    expect(drawn()).toHaveLength(3);
    fireEvent.change(field(/^Transect/), { target: { value: "-66.6" } });
    expect(map.sources.has(VIZ_DRAW_SOURCE)).toBe(false);
  });

  it("cancels on Escape and keeps what the field held", async () => {
    await open();
    fireEvent.change(field(/^Transect/), { target: { value: "-66.6,18; -66.6,17.9" } });
    fireEvent.click(screen.getByRole("button", { name: "Draw transect on map" }));
    map.click(-66.5, 18.05);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(lock.current).toBe(false);
    map.click(-66.5, 18.0);
    expect(field(/^Transect/).value).toBe("-66.6,18; -66.6,17.9");
    expect(drawn()).toHaveLength(3);
  });

  it("cleans up the map and the lock when the panel closes mid-drawing", async () => {
    const { rerender } = await open();
    fireEvent.click(screen.getByRole("button", { name: "Draw transect on map" }));
    map.click(-66.5, 18.05);
    rerender(<Harness panel={false} />);
    expect(lock.current).toBe(false);
    expect(map.sources.has(VIZ_DRAW_SOURCE)).toBe(false);
    expect([...map.layers].some((id) => id.startsWith(VIZ_DRAW_SOURCE))).toBe(false);
  });

  it("offers no map buttons in 3D, where the fields still work", async () => {
    await open("section", { ready: false });
    expect(screen.queryByRole("button", { name: /Draw/ })).toBeNull();
    expect(field(/^Transect/)).toBeTruthy();
  });

  it("has no accessibility violations while drawing", async () => {
    const { container } = await open("xy");
    fireEvent.click(screen.getByRole("button", { name: "Draw extent on map" }));
    const result = await axe.run(container, { rules: { "color-contrast": { enabled: false } } });
    expect(result.violations).toEqual([]);
  });
});

describe("the click lock shared with the spatial tools", () => {
  it("passes from a tool to drawing and back without being dropped", async () => {
    await open();
    setMode("measure");
    expect(lock.current).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Draw transect on map" }));
    expect(toolsRef.current?.mode).toBe("off");
    expect(lock.current).toBe(true);
    setMode("measure");
    expect(screen.getByRole("button", { name: "Draw transect on map" })).toBeTruthy();
    expect(lock.current).toBe(true);
    map.click(-66.6, 18);
    expect(field(/^Transect/).value).toBe("");
    setMode("off");
    expect(lock.current).toBe(false);
  });
});
