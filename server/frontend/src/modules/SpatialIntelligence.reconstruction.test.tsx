import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { priisData } from "../data/mockData";

// The map library and the 3D runtime need WebGL; the Reconstruction tool only
// needs the runtime's own methods.
vi.mock("maplibre-gl", () => ({
  Marker: class {
    setLngLat() { return this; }
    addTo() { return this; }
    remove() { return this; }
  },
  Map: class {},
  NavigationControl: class {},
  ScaleControl: class {},
}));

const cesium = vi.hoisted(() => ({
  setReconstruction: vi.fn(),
  flyToReconstruction: vi.fn(),
  setInsets: vi.fn<(insets: { right: number }) => void>(),
}));
vi.mock("../spatial/runtime/RuntimeFactory", () => {
  const base = () => ({
    initialize: () => Promise.resolve(),
    destroy: () => undefined,
    resetView: () => undefined,
    setView: () => undefined,
    getView: () => ({ center: [-66.35, 18.22], zoom: 8.4 }),
    setInsets: () => undefined,
    resize: () => undefined,
    onBasemapError: () => () => undefined,
  });
  return {
    // No map yet, as before the 2D style has loaded.
    createSpatialRuntime: () => ({ ...base(), getMapLibreInstance: () => null }),
    createCesiumRuntime: () => Promise.resolve({ ...base(), ...cesium }),
  };
});

const { SpatialIntelligence } = await import("./SpatialIntelligence");

beforeEach(() => {
  localStorage.clear();
  Object.values(cesium).forEach((mock) => mock.mockClear());
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({} as unknown as RenderingContext);
  vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("offers the switch to 3D, shows the site there, and restores the scene when the panel closes", async () => {
  render(<SpatialIntelligence data={priisData} selection={null} setSelection={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Reconstruction" }));
  expect(screen.queryByTestId("reconstruction-overlay")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Switch to 3D" }));
  await screen.findByTestId("reconstruction-overlay");
  // The overlay can be on screen just before the effect that hands the runtime its scene.
  await waitFor(() => expect(cesium.setReconstruction).toHaveBeenLastCalledWith(expect.objectContaining({ ground: [] })));
  await waitFor(() => expect(cesium.flyToReconstruction).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: "Reconstruction" }));
  await waitFor(() => expect(cesium.setReconstruction).toHaveBeenLastCalledWith(null));
  expect(screen.queryByTestId("reconstruction-overlay")).toBeNull();
});

it("aims the first view with the opening panel's width already known", async () => {
  vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(320);
  let rightWhenAimed: number | undefined;
  cesium.flyToReconstruction.mockImplementationOnce(() => { rightWhenAimed = cesium.setInsets.mock.lastCall?.[0].right; });
  render(<SpatialIntelligence data={priisData} selection={null} setSelection={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "2D" }));
  await screen.findByRole("button", { name: /3D/ });
  await waitFor(() => expect(cesium.setInsets).toHaveBeenCalled());

  fireEvent.click(screen.getByRole("button", { name: "Reconstruction" }));
  await waitFor(() => expect(cesium.flyToReconstruction).toHaveBeenCalled());
  expect(rightWhenAimed).toBeGreaterThanOrEqual(320);
});
