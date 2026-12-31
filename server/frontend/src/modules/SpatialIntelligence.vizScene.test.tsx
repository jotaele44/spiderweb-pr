import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { priisData } from "../data/mockData";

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
  setVizScene: vi.fn<(scene: object | null, onError?: () => void) => void>(),
  setReconstruction: vi.fn(),
  flyToReconstruction: vi.fn(),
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
    createSpatialRuntime: () => ({ ...base(), getMapLibreInstance: () => null }),
    createCesiumRuntime: () => Promise.resolve({ ...base(), ...cesium }),
  };
});

const { SpatialIntelligence } = await import("./SpatialIntelligence");

const TRANSFORM = Array.from({ length: 16 }, (_, i) => i);
const issue = { code: "REVERSED_FLOW", severity: "error", message: "m", feature_ids: ["a"] };
const RECEIPT = {
  schema: "viz_receipt/v1",
  render_id: "r1",
  view: "3d",
  inputs: { snapshot_id: "pilot_snap", snapshot_version: "1", manifest_sha256: "x" },
  reference_frame: { crs: "EPSG:4326", vertical_datum: "PRVD02" },
  evidence_counts: { observed: 1, modeled: 0, inferred: 0, unknown: 0 },
  observation_dates: [],
  processing_steps: [],
  validation: { status: "FAIL", issues: [issue, issue] },
  publication_ready: false,
  output: { file: "pilot_3d.gltf", sha256: "x", bytes: 1 },
  receipt_sha256: "s",
};
const gltf = (renderId: string) => ({
  asset: {
    version: "2.0",
    extras: {
      render_id: renderId,
      vertical_datum: "PRVD02",
      vertical_exaggeration: 2,
      placement: { transform: TRANSFORM, geoid_offset: "not_applied" },
    },
  },
});

let sceneRenderId = "r1";
beforeEach(() => {
  localStorage.clear();
  sceneRenderId = "r1";
  Object.values(cesium).forEach((mock) => mock.mockReset());
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({} as unknown as RenderingContext);
  vi.stubGlobal("fetch", vi.fn((url: string) => {
    const body = url.endsWith("/viz/snapshots")
      ? { snapshots: [{ id: "pilot", snapshot_id: "pilot_snap", version: "1", crs: "EPSG:4326", vertical_datum: "PRVD02", extent: [0, 0, 1, 1], layers: [{ layer_id: "dem", kind: "raster_dem" }] }] }
      : url.endsWith("/viz/render")
        ? { render_id: "r1", status: "FAIL", publication_ready: false, receipt: RECEIPT, artifact_url: "/v1/viz/a", receipt_url: "/r", export_url: "/e" }
        : url.endsWith("/v1/viz/a") ? gltf(sceneRenderId) : null;
    return Promise.resolve({ ok: body !== null, status: body ? 200 : 503, json: () => Promise.resolve(body ?? {}) });
  }));
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

async function renderScene() {
  render(<SpatialIntelligence data={priisData} selection={null} setSelection={vi.fn()} />);
  fireEvent.click(await screen.findByRole("button", { name: "Section" }));
  fireEvent.change(await screen.findByLabelText("View"), { target: { value: "3d" } });
  fireEvent.click(screen.getByRole("button", { name: "Render" }));
  fireEvent.click(await screen.findByRole("button", { name: "Show in the 3D map" }));
}

it("switches to 3D, shows the scene with its warnings, and closes it", async () => {
  await renderScene();
  const overlay = await screen.findByTestId("viz-scene-overlay");
  await waitFor(() => expect(cesium.setVizScene).toHaveBeenLastCalledWith(expect.objectContaining({ transform: TRANSFORM }), expect.any(Function)));
  expect(overlay.textContent).toMatch(/VALIDATION FAILED - NOT FOR PUBLICATION: REVERSED_FLOW(?!,)/);
  expect(overlay.textContent).toContain("Vertical exaggeration 2×");
  expect(overlay.textContent).toContain("A drawn line is not evidence of a connection.");
  expect(overlay.textContent).toContain("no geoid offset applied");
  expect((await axe.run(overlay, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
  // The panel and its receipt are still there after the switch.
  expect(screen.getByText("Export blocked")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Close 3D scene" }));
  await waitFor(() => expect(cesium.setVizScene).toHaveBeenLastCalledWith(null));
  expect(screen.queryByTestId("viz-scene-overlay")).toBeNull();
});

it("gives way to a reconstruction, never both at once", async () => {
  await renderScene();
  await screen.findByTestId("viz-scene-overlay");
  fireEvent.click(screen.getByRole("button", { name: "Reconstruction" }));
  await screen.findByTestId("reconstruction-overlay");
  await waitFor(() => expect(cesium.setVizScene).toHaveBeenLastCalledWith(null));
  expect(screen.queryByTestId("viz-scene-overlay")).toBeNull();
});

it("says so when the scene cannot be drawn", async () => {
  cesium.setVizScene.mockImplementation((_scene, onError) => onError?.());
  await renderScene();
  expect(await screen.findByText("The 3D scene could not be drawn.")).toBeTruthy();
});

it("refuses a scene that is not the one in the receipt", async () => {
  sceneRenderId = "other";
  await renderScene();
  expect(await screen.findByText(/does not match its receipt/)).toBeTruthy();
  expect(cesium.setVizScene).not.toHaveBeenCalled();
});
