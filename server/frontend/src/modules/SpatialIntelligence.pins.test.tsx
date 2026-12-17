import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { priisData } from "../data/mockData";
import { makeFakeMap, fakeUnproject } from "../test/fakeMap";
import type { FakeMap } from "../test/fakeMap";
import type { PriisData, Site } from "../types/priis";

// The pin information panel as the Spatial module wires it: site markers are
// DOM elements on the map, previewed on hover and opened in full on click.
// jsdom has no WebGL; see SpatialIntelligence.markers.test.tsx for the stubs.
let getContextSpy: MockInstance<typeof HTMLCanvasElement.prototype.getContext>;
beforeAll(() => {
  getContextSpy = vi
    .spyOn(HTMLCanvasElement.prototype, "getContext")
    .mockReturnValue({} as unknown as RenderingContext);
});
afterAll(() => {
  getContextSpy.mockRestore();
});

// Every marker element the module puts on the map, by the site it shows.
const markerElements = new Map<string, HTMLElement>();

vi.mock("maplibre-gl", () => {
  class FakeMarker {
    private readonly element: HTMLElement | undefined;
    constructor(options?: { element?: HTMLElement }) {
      this.element = options?.element;
    }
    setLngLat() {
      return this;
    }
    addTo() {
      const label = this.element?.getAttribute("aria-label") ?? "";
      if (this.element) markerElements.set(label.split(" · ")[0], this.element);
      return this;
    }
    remove() {
      return this;
    }
  }
  return { Marker: FakeMarker, Map: class {}, NavigationControl: class {}, ScaleControl: class {} };
});

function fakeRuntime(map: FakeMap) {
  return {
    initialize: vi.fn(() => Promise.resolve()),
    destroy: vi.fn(),
    setView: vi.fn(),
    getView: vi.fn(() => ({ center: [0, 0] as [number, number], zoom: 0 })),
    setInsets: vi.fn(),
    resize: vi.fn(),
    onBasemapError: vi.fn(() => () => undefined),
    getMapLibreInstance: vi.fn(() => map.map),
  };
}

// The map and runtime the module booted last.
let fake: FakeMap;
let runtime: ReturnType<typeof fakeRuntime>;

function makeFakeRuntime() {
  fake = makeFakeMap({ width: 1000, height: 600 });
  runtime = fakeRuntime(fake);
  return runtime;
}

vi.mock("../spatial/runtime/RuntimeFactory", () => ({
  createSpatialRuntime: vi.fn(() => makeFakeRuntime()),
  createCesiumRuntime: vi.fn(() => Promise.resolve(makeFakeRuntime())),
}));

const { SpatialIntelligence } = await import("./SpatialIntelligence");

/** Where on the map (all on one row, y = 300) a site is drawn. */
const at = (x: number) => {
  const [lng, lat] = fakeUnproject(x, 300);
  return { lng, lat };
};
const site = (id: string, name: string, x: number): Site =>
  ({ id, name, kind: "substation", ...at(x), infrastructure_class: "power" });

// Roosevelt Roads (with its contracts, events and anomaly) and a twin on the
// same spot on the left; two more sites on the right.
const ROOSEVELT = priisData.sites[0];
const data: PriisData = {
  ...priisData,
  sites: [
    { ...ROOSEVELT, ...at(100) },
    site("S-TWIN", "Ceiba twin", 100),
    site("S-WEST", "West substation", 200),
    site("S-EAST", "East substation", 700),
    site("S-FAR", "Far east substation", 800),
  ],
};

const panel = () => document.querySelector<HTMLElement>(".pin-info");

function pointer(type: "mouseenter" | "click", name: string, x: number) {
  const element = markerElements.get(name);
  if (!element) throw new Error(`no marker for ${name}`);
  act(() => {
    element.dispatchEvent(new MouseEvent(type, { clientX: x, clientY: 300, bubbles: true }));
  });
}

async function renderModule(props: Partial<Parameters<typeof SpatialIntelligence>[0]> = {}) {
  const setSelection = vi.fn();
  const view = render(<SpatialIntelligence data={data} selection={null} setSelection={setSelection} {...props} />);
  await waitFor(() => expect(markerElements.size).toBe(data.sites.length));
  return { ...view, setSelection };
}

describe("SpatialIntelligence pin information panel", () => {
  beforeEach(() => {
    markerElements.clear();
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve({ ok: false, status: 503, json: () => Promise.resolve({}) })),
    );
  });

  it("previews a hovered site's whole record at once, on the side with fewer pins", async () => {
    await renderModule();
    pointer("mouseenter", ROOSEVELT.name, 100);

    const preview = screen.getByRole("complementary");
    // Three sites on the left half of the map, two on the right.
    expect(preview.getAttribute("data-side")).toBe("right");
    expect(preview.getAttribute("data-mode")).toBe("preview");
    expect(within(preview).getByRole("heading", { level: 3 }).textContent).toBe(ROOSEVELT.name);
    expect(preview.textContent).toContain(ROOSEVELT.kind);
    // Every field of the site, plus the contracts, events and anomalies tied to it.
    const keys = [...preview.querySelectorAll(".pin-info__key")].map((node) => node.textContent);
    expect(keys).toEqual(expect.arrayContaining([
      "id", "name", "kind", "lat", "lng", "sensitive", "infrastructure_class",
      "contract_total", "contracts", "events", "anomalies",
    ]));
    expect(preview.textContent).toContain("C-9301");
    expect(preview.textContent).toContain("A-014");
    // The twin on the same spot is listed too.
    expect(within(preview).getByText("1 / 2")).not.toBeNull();
  });

  it("opens the full panel on click and still selects the site", async () => {
    const { setSelection } = await renderModule();
    pointer("click", "West substation", 200);
    const dialog = screen.getByRole("dialog");
    expect(dialog.getAttribute("data-mode")).toBe("full");
    expect(within(dialog).getByRole("heading", { level: 3 }).textContent).toBe("West substation");
    expect(setSelection).toHaveBeenCalledWith({ kind: "site", id: "S-WEST" });

    // A site with an anomaly selects the anomaly, as the marker always has.
    pointer("click", ROOSEVELT.name, 100);
    expect(setSelection).toHaveBeenLastCalledWith({ kind: "anomaly", id: "A-014" });
  });

  it("opens the overlapping site the preview was stepped to", async () => {
    const { setSelection } = await renderModule();
    pointer("mouseenter", ROOSEVELT.name, 100);
    fireEvent.click(screen.getByRole("button", { name: "Next location" }));
    expect(within(panel()!).getByRole("heading", { level: 3 }).textContent).toBe("Ceiba twin");

    pointer("click", ROOSEVELT.name, 100);
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("heading", { level: 3 }).textContent).toBe("Ceiba twin");
    expect(setSelection).toHaveBeenLastCalledWith({ kind: "site", id: "S-TWIN" });
  });

  it("chooses the side within what the chrome leaves uncovered", async () => {
    // A rail and panel over the left 300 px: of what is visible (300-1000),
    // both remaining sites are right of the middle.
    await renderModule({ chromeInsets: { top: 0, right: 0, bottom: 0, left: 300 } });
    pointer("mouseenter", "East substation", 700);
    expect(screen.getByRole("complementary").getAttribute("data-side")).toBe("left");
  });

  it("is drawn in the map's box, outside MapLibre's own container", async () => {
    await renderModule();
    pointer("mouseenter", "West substation", 200);
    const preview = panel()!;
    expect(preview.parentElement?.classList.contains("map-col")).toBe(true);
    expect(preview.closest(".map-host")).toBeNull();
  });

  it("closes when the display mode changes and shows nothing while the map is hidden", async () => {
    const view = await renderModule();
    pointer("click", "West substation", 200);
    expect(screen.getByRole("dialog")).not.toBeNull();

    view.rerender(<SpatialIntelligence data={data} selection={null} setSelection={view.setSelection} mode="backdrop" />);
    expect(panel()).toBeNull();

    view.rerender(<SpatialIntelligence data={data} selection={null} setSelection={view.setSelection} mode="hidden" />);
    pointer("mouseenter", "West substation", 200);
    expect(panel()).toBeNull();
  });

  it("keeps the camera clear of the open full panel", async () => {
    // jsdom lays nothing out; give the map's box a desktop width.
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) {
      return this.classList.contains("map-col") ? 1440 : 0;
    });
    try {
      await renderModule();
      pointer("mouseenter", "West substation", 200);
      expect(runtime.setInsets).toHaveBeenLastCalledWith({ top: 0, right: 0, bottom: 0, left: 0 });

      pointer("click", "West substation", 200);
      // The full panel (420 px and a 12 px gap either side) is on the right.
      expect(screen.getByRole("dialog").getAttribute("data-side")).toBe("right");
      expect(runtime.setInsets).toHaveBeenLastCalledWith({ top: 0, right: 444, bottom: 0, left: 0 });

      fireEvent.click(screen.getByRole("button", { name: "Close location panel" }));
      expect(runtime.setInsets).toHaveBeenLastCalledWith({ top: 0, right: 0, bottom: 0, left: 0 });
    } finally {
      width.mockRestore();
    }
  });
});
