import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { SpatialSceneConfig } from "./SpatialRuntime";

// Cesium needs WebGL, which jsdom does not have, so the runtime is exercised
// against a fake Cesium that models only what the provider lifecycle touches:
// the viewer's primitive collection and the tileset's tileLoad/tileFailed
// events. Real Cesium behaviour these tests rely on (checked against Cesium
// 1.144.0): tile content failures are raised only through tileset.tileFailed,
// tileLoad fires when a tile's content has loaded, and removing a primitive
// from a PrimitiveCollection destroys it.
const h = vi.hoisted(() => {
  class FakeEvent {
    readonly listeners = new Set<() => void>();
    addEventListener = (listener: () => void): void => {
      this.listeners.add(listener);
    };
    removeEventListener = (listener: () => void): void => {
      this.listeners.delete(listener);
    };
    raise(): void {
      [...this.listeners].forEach((listener) => listener());
    }
  }

  class FakeTileset {
    readonly tileLoad = new FakeEvent();
    readonly tileFailed = new FakeEvent();
    /** Mirrors Cesium3DTileset.tilesLoaded: true when nothing is left in flight. */
    tilesLoaded = false;
    destroyed = false;
    show = true;
    readonly destroy = vi.fn(() => {
      this.destroyed = true;
    });
    isDestroyed(): boolean {
      return this.destroyed;
    }
  }

  class FakeViewer {
    destroyed = false;
    readonly items: FakeTileset[] = [];
    readonly scene = {
      backgroundColor: null as unknown,
      globe: { baseColor: null as unknown, show: true },
      primitives: {
        add: (primitive: FakeTileset): FakeTileset => {
          this.items.push(primitive);
          return primitive;
        },
        remove: (primitive: FakeTileset): boolean => {
          const index = this.items.indexOf(primitive);
          if (index < 0) return false;
          this.items.splice(index, 1);
          primitive.destroy();
          return true;
        },
      },
      screenSpaceCameraController: {} as Record<string, unknown>,
      requestRender: vi.fn(),
      render: vi.fn(),
    };
    readonly imageryLayers = { addImageryProvider: vi.fn(() => ({ show: true })) };
    readonly creditDisplay = { addStaticCredit: vi.fn() };
    /** Entities currently in the scene, as the option objects they were added with. */
    readonly entityList: Record<string, unknown>[] = [];
    readonly entities = {
      add: vi.fn((options: Record<string, unknown>) => {
        this.entityList.push(options);
        return options;
      }),
      remove: vi.fn((entity: Record<string, unknown>) => {
        const index = this.entityList.indexOf(entity);
        if (index < 0) return false;
        this.entityList.splice(index, 1);
        return true;
      }),
    };
    readonly camera = { setView: vi.fn(), flyTo: vi.fn(), position: { fake: "camera-position" } };
    readonly canvas = { clientWidth: 390, clientHeight: 499 };
    readonly resize = vi.fn();
    constructor() {
      state.viewers.push(this);
    }
    isDestroyed(): boolean {
      return this.destroyed;
    }
    destroy(): void {
      this.destroyed = true;
    }
  }

  const state = {
    token: "test-token",
    viewers: [] as FakeViewer[],
  };
  const createGoogle = vi.fn();
  // The shoreline file and its checks are covered in archipelago.test.ts; here
  // the load is replaced so each test decides whether and when it arrives.
  const loadArchipelago = vi.fn<(signal: AbortSignal) => Promise<[number, number][][]>>();
  // cameraFraming.ts is covered against real Cesium math in its own test; here
  // it is replaced so these tests only check how the runtime uses it.
  const framedCameraDestination = vi.fn((..._args: unknown[]) => ({ fake: "framed-destination" }));
  const viewCenterOnGround = vi.fn((..._args: unknown[]): [number, number] => [-66.1, 18.3]);

  return { FakeEvent, FakeTileset, FakeViewer, state, createGoogle, loadArchipelago, framedCameraDestination, viewCenterOnGround };
});

// Partial mock: other modules (regionalScene) read tile settings from config, so
// keep the real module and override only the token, through a getter so each
// test can choose a token or none.
vi.mock("../../config", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../config")>();
  return Object.defineProperty({ ...actual }, "CESIUM_ION_TOKEN", {
    enumerable: true,
    get: (): string => h.state.token,
  });
});

vi.mock("../config/archipelago", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../config/archipelago")>()),
  loadArchipelago: h.loadArchipelago,
}));

vi.mock("cesium", () => {
  const color = (): { withAlpha: () => unknown } => ({ withAlpha: () => color() });
  return {
    Ion: { defaultAccessToken: "" },
    Viewer: h.FakeViewer,
    Color: { WHITE: color(), fromCssColorString: () => color() },
    GridImageryProvider: class {},
    Credit: class {
      constructor(readonly html: string, readonly showOnScreen: boolean) {}
    },
    Rectangle: { fromDegrees: () => ({}) },
    Cartesian2: class {},
    Cartesian3: {
      fromDegrees: (lng: number, lat: number) => ({ lng, lat }),
      fromDegreesArray: (values: number[]) => values,
      fromDegreesArrayHeights: (values: number[]) => values,
    },
    DistanceDisplayCondition: class {
      constructor(readonly near: number, readonly far: number) {}
    },
    HeightReference: { CLAMP_TO_GROUND: 1 },
    Cartographic: { fromCartesian: () => ({ longitude: 0, latitude: 0, height: 450_000 }) },
    LabelStyle: { FILL_AND_OUTLINE: 0 },
    Math: { toRadians: (degrees: number) => degrees, toDegrees: (radians: number) => radians },
    createGooglePhotorealistic3DTileset: h.createGoogle,
  };
});

vi.mock("./cameraFraming", () => ({
  framedCameraDestination: h.framedCameraDestination,
  viewCenterOnGround: h.viewCenterOnGround,
}));

// cesiumReconstruction.ts is covered against real Cesium in its own test; here
// only what the runtime does around it matters.
const layer = vi.hoisted(() => ({ update: vi.fn(), flyTo: vi.fn(), setSplit: vi.fn(), destroy: vi.fn() }));
const groundStatus = vi.hoisted(() => ({ report: (_id: string, _status: string): void => undefined }));
vi.mock("./cesiumReconstruction", () => ({
  ReconstructionLayer: class {
    constructor(_viewer: unknown, _insets: unknown, onGroundStatus: typeof groundStatus.report) {
      groundStatus.report = onGroundStatus;
    }
    update = layer.update;
    flyTo = layer.flyTo;
    setSplit = layer.setSplit;
    destroy = layer.destroy;
  },
}));

const CONFIG = {
  basemapStyle: { version: 8, sources: {}, layers: [] },
  basemapSourceId: "osm",
  initialView: { center: [-66.35, 18.22], zoom: 8.4 },
} as unknown as SpatialSceneConfig;

const TIMEOUT_MS = 15_000;
const GOOGLE_STALL_CHECK_MS = 300; // mirrors the runtime's pause before judging a stall

async function start() {
  // Imported per test after vi.resetModules(): the runtime module keeps the
  // Google tileset creation chain as module state, which must not leak between
  // tests (a creation that never settles would block every later one).
  const { CesiumRegionalRuntime } = await import("./CesiumRegionalRuntime");
  const runtime = new CesiumRegionalRuntime();
  const container = document.createElement("div");
  const onError = vi.fn();
  runtime.onBasemapError(onError);
  await runtime.initialize(container, CONFIG);
  const viewer = h.state.viewers[h.state.viewers.length - 1];
  return { runtime, container, onError, viewer };
}

/** Starts the runtime with a Google tileset whose root resolves immediately. */
async function startWithRoot() {
  const tileset = new h.FakeTileset();
  h.createGoogle.mockResolvedValue(tileset);
  const started = await start();
  await vi.advanceTimersByTimeAsync(0);
  return { ...started, tileset };
}

const marker = (container: HTMLElement): string | undefined => container.dataset.spatialBasemap;

beforeEach(() => {
  vi.resetModules();
  vi.useFakeTimers();
  vi.spyOn(window, "requestAnimationFrame").mockReturnValue(1);
  vi.spyOn(window, "cancelAnimationFrame").mockImplementation(() => undefined);
  h.state.token = "test-token";
  h.state.viewers.length = 0;
  h.createGoogle.mockReset();
  // Never arrives unless a test says otherwise, so the other suites see no shoreline.
  h.loadArchipelago.mockReset();
  h.loadArchipelago.mockReturnValue(new Promise(() => undefined));
  h.framedCameraDestination.mockClear();
  h.viewCenterOnGround.mockClear();
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("CesiumRegionalRuntime Google provider lifecycle", () => {
  it("stays google-loading after the root tileset resolves and falls back at the timeout if no content loads", async () => {
    const { container, onError, viewer, tileset } = await startWithRoot();

    // The root resolving alone must not count as success.
    expect(marker(container)).toBe("google-loading");
    expect(viewer.items).toContain(tileset);

    await vi.advanceTimersByTimeAsync(TIMEOUT_MS - 1);
    expect(marker(container)).toBe("google-loading");
    expect(onError).not.toHaveBeenCalled();

    await vi.advanceTimersByTimeAsync(1);
    expect(marker(container)).toBe("grid-fallback");
    expect(viewer.scene.globe.show).toBe(true);
    expect(viewer.imageryLayers.addImageryProvider).toHaveBeenCalledTimes(1);
    expect(viewer.items).toHaveLength(0);
    expect(tileset.destroyed).toBe(true);
    expect(tileset.tileLoad.listeners.size).toBe(0);
    expect(tileset.tileFailed.listeners.size).toBe(0);
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("marks google-photorealistic on the first tileLoad and stops the timeout", async () => {
    const { container, onError, viewer, tileset } = await startWithRoot();

    tileset.tileLoad.raise();
    expect(marker(container)).toBe("google-photorealistic");
    expect(tileset.tileLoad.listeners.size).toBe(0);
    expect(tileset.tileFailed.listeners.size).toBe(0);

    await vi.advanceTimersByTimeAsync(TIMEOUT_MS * 4);
    expect(marker(container)).toBe("google-photorealistic");
    expect(viewer.items).toContain(tileset);
    expect(viewer.scene.globe.show).toBe(false);
    expect(onError).not.toHaveBeenCalled();
  });

  it("keeps waiting after one tile fails while siblings are still in flight", async () => {
    const { container, onError, tileset } = await startWithRoot();

    tileset.tilesLoaded = false; // siblings still loading
    tileset.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(GOOGLE_STALL_CHECK_MS * 3);
    expect(marker(container)).toBe("google-loading");
    expect(h.createGoogle).toHaveBeenCalledTimes(1);
    expect(onError).not.toHaveBeenCalled();

    tileset.tileLoad.raise(); // a sibling's content arrives
    expect(marker(container)).toBe("google-photorealistic");
    expect(onError).not.toHaveBeenCalled();
  });

  it("retries once with a fresh tileset when a failure leaves nothing in flight", async () => {
    const { container, onError, viewer, tileset } = await startWithRoot();
    const second = new h.FakeTileset();
    h.createGoogle.mockResolvedValueOnce(second);

    tileset.tilesLoaded = true; // nothing else is loading
    tileset.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(GOOGLE_STALL_CHECK_MS);

    expect(h.createGoogle).toHaveBeenCalledTimes(2);
    expect(tileset.destroyed).toBe(true);
    expect(viewer.items).toEqual([second]);
    expect(marker(container)).toBe("google-loading");
    expect(onError).not.toHaveBeenCalled();

    second.tileLoad.raise();
    expect(marker(container)).toBe("google-photorealistic");
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS * 2);
    expect(marker(container)).toBe("google-photorealistic");
    expect(onError).not.toHaveBeenCalled();
  });

  it("falls back to the grid when the retry stalls too", async () => {
    const { container, onError, viewer, tileset } = await startWithRoot();
    const second = new h.FakeTileset();
    h.createGoogle.mockResolvedValueOnce(second);

    tileset.tilesLoaded = true;
    tileset.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(GOOGLE_STALL_CHECK_MS);
    expect(h.createGoogle).toHaveBeenCalledTimes(2);

    second.tilesLoaded = true;
    second.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(GOOGLE_STALL_CHECK_MS);

    expect(marker(container)).toBe("grid-fallback");
    expect(h.createGoogle).toHaveBeenCalledTimes(2); // no third attempt
    expect(second.destroyed).toBe(true);
    expect(viewer.items).toHaveLength(0);
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("judges several failures in one burst once, after the pause", async () => {
    const { tileset } = await startWithRoot();
    h.createGoogle.mockResolvedValueOnce(new h.FakeTileset());

    tileset.tilesLoaded = false;
    tileset.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(100);
    tileset.tileFailed.raise();
    tileset.tileFailed.raise();
    tileset.tilesLoaded = true; // the last request has now finished
    await vi.advanceTimersByTimeAsync(GOOGLE_STALL_CHECK_MS);

    expect(h.createGoogle).toHaveBeenCalledTimes(2); // exactly one retry
  });

  it("still bounds both attempts with the 15 s startup timeout", async () => {
    const { container, onError, tileset } = await startWithRoot();
    h.createGoogle.mockReturnValueOnce(new Promise(() => undefined)); // retry never answers

    tileset.tilesLoaded = true;
    tileset.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(GOOGLE_STALL_CHECK_MS);
    expect(h.createGoogle).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(TIMEOUT_MS - GOOGLE_STALL_CHECK_MS - 1);
    expect(marker(container)).toBe("google-loading");
    await vi.advanceTimersByTimeAsync(1);
    expect(marker(container)).toBe("grid-fallback");
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("discards a retry tileset that resolves after the timeout fallback", async () => {
    const { container, viewer, tileset } = await startWithRoot();
    const late = new h.FakeTileset();
    let resolveRetry: (value: unknown) => void = () => undefined;
    h.createGoogle.mockReturnValueOnce(new Promise((resolve) => { resolveRetry = resolve; }));

    tileset.tilesLoaded = true;
    tileset.tileFailed.raise();
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS);
    expect(marker(container)).toBe("grid-fallback");

    resolveRetry(late);
    await vi.advanceTimersByTimeAsync(0);
    expect(late.destroy).toHaveBeenCalled();
    expect(viewer.items).toHaveLength(0);
    expect(marker(container)).toBe("grid-fallback");
  });

  it("does not retry or fall back if destroyed between a failure and the pause", async () => {
    const { runtime, container, onError, tileset } = await startWithRoot();

    tileset.tilesLoaded = true;
    tileset.tileFailed.raise();
    runtime.destroy();
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS * 2);

    expect(h.createGoogle).toHaveBeenCalledTimes(1);
    expect(marker(container)).toBe("google-loading");
    expect(onError).not.toHaveBeenCalled();
  });

  it("ignores tile failures after content has loaded", async () => {
    const { container, onError, viewer, tileset } = await startWithRoot();

    tileset.tileLoad.raise();
    tileset.tileFailed.raise();

    expect(marker(container)).toBe("google-photorealistic");
    expect(viewer.items).toContain(tileset);
    expect(onError).not.toHaveBeenCalled();
  });

  it("does nothing after destroy() when the timeout or tile events arrive late", async () => {
    const { runtime, container, onError, tileset } = await startWithRoot();

    runtime.destroy();
    expect(tileset.tileLoad.listeners.size).toBe(0);
    expect(tileset.tileFailed.listeners.size).toBe(0);

    tileset.tileFailed.raise();
    tileset.tileLoad.raise();
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS * 2);

    expect(marker(container)).toBe("google-loading");
    expect(onError).not.toHaveBeenCalled();
  });

  it("destroys a tileset whose root resolves after destroy() and leaves the marker alone", async () => {
    const tileset = new h.FakeTileset();
    let resolveRoot: (value: unknown) => void = () => undefined;
    h.createGoogle.mockReturnValue(new Promise((resolve) => { resolveRoot = resolve; }));
    const { runtime, container, onError, viewer } = await start();

    runtime.destroy();
    resolveRoot(tileset);
    await vi.advanceTimersByTimeAsync(0);

    expect(tileset.destroy).toHaveBeenCalled();
    expect(viewer.items).toHaveLength(0);
    expect(marker(container)).toBe("google-loading");
    expect(onError).not.toHaveBeenCalled();
  });

  it("falls back when the tileset creation rejects", async () => {
    h.createGoogle.mockRejectedValue(new Error("401"));
    const { container, onError, viewer } = await start();
    await vi.advanceTimersByTimeAsync(0);

    expect(marker(container)).toBe("grid-fallback");
    expect(viewer.scene.globe.show).toBe(true);
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("falls back when the root request never answers", async () => {
    h.createGoogle.mockReturnValue(new Promise(() => undefined));
    const { container, onError } = await start();

    await vi.advanceTimersByTimeAsync(TIMEOUT_MS);
    expect(marker(container)).toBe("grid-fallback");
    expect(onError).toHaveBeenCalledTimes(1);
  });

  it("stays on the deterministic grid and never calls Google without a token", async () => {
    h.state.token = "";
    const { container, onError, viewer } = await start();
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS * 2);

    expect(marker(container)).toBe("grid");
    expect(h.createGoogle).not.toHaveBeenCalled();
    expect(viewer.scene.globe.show).toBe(true);
    expect(onError).not.toHaveBeenCalled();
  });
  it("never starts two Google tileset creations at once and serves the live runtime", async () => {
    // React StrictMode in dev (and a 2D/3D toggle mid-load) creates a runtime,
    // destroys it, and creates another while the first creation is in flight.
    // Cesium's shared cached ion resource rejects an overlapping call.
    const first = new h.FakeTileset();
    const second = new h.FakeTileset();
    let resolveFirst: (value: unknown) => void = () => undefined;
    h.createGoogle
      .mockReturnValueOnce(new Promise((resolve) => { resolveFirst = resolve; }))
      .mockResolvedValueOnce(second);

    const superseded = await start();
    superseded.runtime.destroy();
    const live = await start();
    await vi.advanceTimersByTimeAsync(0);
    expect(h.createGoogle).toHaveBeenCalledTimes(1);

    resolveFirst(first);
    await vi.advanceTimersByTimeAsync(0);
    expect(h.createGoogle).toHaveBeenCalledTimes(2);
    // The superseded runtime's tileset is discarded, the live one is used.
    expect(first.destroy).toHaveBeenCalled();
    expect(live.viewer.items).toContain(second);

    second.tileLoad.raise();
    expect(marker(live.container)).toBe("google-photorealistic");
    expect(live.onError).not.toHaveBeenCalled();
  });

  it("does not let a rejected earlier creation block the next one", async () => {
    const tileset = new h.FakeTileset();
    h.createGoogle
      .mockRejectedValueOnce(new Error("401"))
      .mockResolvedValueOnce(tileset);

    const failed = await start();
    const next = await start();
    await vi.advanceTimersByTimeAsync(0);

    expect(marker(failed.container)).toBe("grid-fallback");
    expect(h.createGoogle).toHaveBeenCalledTimes(2);
    expect(next.viewer.items).toContain(tileset);
    expect(marker(next.container)).toBe("google-loading");
  });
});

describe("CesiumRegionalRuntime camera framing", () => {
  const FRAMED = { fake: "framed-destination" };
  // The Cesium fake's toRadians is the identity, so radians equal the degree constants.
  const HEADING = 0;
  const PITCH = -55;

  it("frames the initial view on the configured centre at the unchanged height, heading and pitch", async () => {
    h.state.token = "";
    const { viewer } = await start();

    expect(h.framedCameraDestination).toHaveBeenCalledWith([-66.35, 18.22], 450_000, HEADING, PITCH);
    expect(viewer.camera.setView).toHaveBeenCalledWith({
      destination: FRAMED,
      orientation: { heading: HEADING, pitch: PITCH, roll: 0 },
    });
  });

  it("recenters on the configured centre, instantly or with the 1.2 s flight", async () => {
    h.state.token = "";
    const { runtime, viewer } = await start();
    h.framedCameraDestination.mockClear();
    viewer.camera.setView.mockClear();

    runtime.resetView({ animate: false });
    expect(h.framedCameraDestination).toHaveBeenLastCalledWith([-66.35, 18.22], 450_000, HEADING, PITCH);
    expect(viewer.camera.setView).toHaveBeenCalledWith({
      destination: FRAMED,
      orientation: { heading: HEADING, pitch: PITCH, roll: 0 },
    });

    runtime.resetView();
    expect(viewer.camera.flyTo).toHaveBeenCalledWith({
      destination: FRAMED,
      orientation: { heading: HEADING, pitch: PITCH, roll: 0 },
      duration: 1.2,
    });
  });

  it("flies to a site by framing the site itself, at the altitude for the requested zoom", async () => {
    h.state.token = "";
    const { runtime, viewer } = await start();
    h.framedCameraDestination.mockClear();

    runtime.setView({ center: [-66.15, 18.4], zoom: 11 });
    // zoom 11 maps to 40,000,000 / 2^11 m
    expect(h.framedCameraDestination).toHaveBeenLastCalledWith([-66.15, 18.4], 40_000_000 / 2 ** 11, HEADING, PITCH);
    expect(viewer.camera.flyTo).toHaveBeenLastCalledWith(expect.objectContaining({ destination: FRAMED, duration: 1.5 }));

    runtime.setView({ center: [-66.15, 18.4], zoom: 11 }, { animate: false });
    expect(viewer.camera.setView).toHaveBeenLastCalledWith({
      destination: FRAMED,
      orientation: { heading: HEADING, pitch: PITCH, roll: 0 },
    });
  });

  it("keeps the 250 m and 1,050 km height limits when framing a requested view", async () => {
    h.state.token = "";
    const { runtime } = await start();

    runtime.setView({ center: [-66.35, 18.22], zoom: 0 }); // would be 40,000 km
    expect(h.framedCameraDestination).toHaveBeenLastCalledWith([-66.35, 18.22], 1_050_000, HEADING, PITCH);

    runtime.setView({ center: [-66.35, 18.22], zoom: 30 }); // would be about 4 cm
    expect(h.framedCameraDestination).toHaveBeenLastCalledWith([-66.35, 18.22], 250, HEADING, PITCH);
  });

  it("reports the viewed ground point as the centre, and the zoom from the camera height", async () => {
    h.state.token = "";
    const { runtime } = await start();

    const view = runtime.getView();
    expect(h.viewCenterOnGround).toHaveBeenCalledWith(expect.anything(), 390, 499);
    expect(view.center).toEqual([-66.1, 18.3]);
    expect(view.zoom).toBeCloseTo(Math.log2(40_000_000 / 450_000), 5);
  });
});

describe("CesiumRegionalRuntime overlays", () => {
  const sites = [
    { id: "s1", name: "Site One", lng: -66.1, lat: 18.4, tone: "anomaly" as const },
    { id: "s2", name: "Site Two", lng: -66.6, lat: 18.0, tone: "default" as const },
  ];
  const boundaries: [number, number][][] = [[[-66, 18], [-65, 18], [-65, 19], [-66, 18]]];
  const overlayEntities = (viewer: InstanceType<typeof h.FakeViewer>) =>
    viewer.entityList.filter((entity) => "polyline" in entity || String(entity.id).startsWith("site:"));

  it("draws a clamped marker with a label per site and a ground line per boundary", async () => {
    const { runtime, viewer } = await start();
    const before = viewer.entityList.length;
    runtime.setOverlays({ sites, boundaries });
    expect(viewer.entityList.length).toBe(before + 3);
    const marker1 = viewer.entityList.find((entity) => entity.id === "site:s1");
    expect(marker1).toMatchObject({
      name: "Site One",
      position: { lng: -66.1, lat: 18.4 },
      point: { heightReference: 1, disableDepthTestDistance: Number.POSITIVE_INFINITY },
      label: { text: "Site One" },
    });
    // Google tiles are the ground here (the globe is hidden), so the line is draped on them.
    expect(viewer.scene.globe.show).toBe(false);
    const line = viewer.entityList.find((entity) => "polyline" in entity);
    expect(line).toMatchObject({ polyline: { positions: [-66, 18, -65, 18, -65, 19, -66, 18], clampToGround: true } });
    expect(viewer.scene.requestRender).toHaveBeenCalled();
  });

  it("draws boundaries as flat lines above the grid globe, and redraws them when Google falls back to it", async () => {
    h.state.token = "";
    const grid = await start();
    grid.runtime.setOverlays({ sites: [], boundaries });
    expect(grid.viewer.entityList.find((entity) => "polyline" in entity)).toMatchObject({
      polyline: { positions: [-66, 18, 60, -65, 18, 60, -65, 19, 60, -66, 18, 60], clampToGround: false },
    });

    h.state.token = "test-token";
    h.createGoogle.mockRejectedValue(new Error("no tiles"));
    const google = await start();
    google.runtime.setOverlays({ sites, boundaries });
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS);
    expect(marker(google.container)).toBe("grid-fallback");
    const lines = google.viewer.entityList.filter((entity) => "polyline" in entity);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toMatchObject({ polyline: { clampToGround: false } });
    expect(google.viewer.entityList.filter((entity) => String(entity.id).startsWith("site:"))).toHaveLength(2);
  });

  it("replaces the previous overlays instead of adding to them, and leaves the scene's own entities", async () => {
    const { runtime, viewer } = await start();
    const own = [...viewer.entityList];
    runtime.setOverlays({ sites, boundaries });
    runtime.setOverlays({ sites: [sites[1]], boundaries: [] });
    expect(overlayEntities(viewer).map((entity) => entity.id)).toEqual(["site:s2"]);
    runtime.setOverlays({ sites: [], boundaries: [] });
    expect(viewer.entityList).toEqual(own);
  });

  it("draws overlays handed over before the viewer exists, and again after a re-initialize", async () => {
    const { CesiumRegionalRuntime } = await import("./CesiumRegionalRuntime");
    const runtime = new CesiumRegionalRuntime();
    runtime.setOverlays({ sites, boundaries: [] });
    await runtime.initialize(document.createElement("div"), CONFIG);
    const first = h.state.viewers[h.state.viewers.length - 1];
    expect(overlayEntities(first)).toHaveLength(2);

    runtime.destroy();
    runtime.setOverlays({ sites: [sites[0]], boundaries: [] }); // no viewer: must not throw
    await runtime.initialize(document.createElement("div"), CONFIG);
    const second = h.state.viewers[h.state.viewers.length - 1];
    expect(second).not.toBe(first);
    expect(overlayEntities(second).map((entity) => entity.id)).toEqual(["site:s1"]);
    expect(second.entities.remove).not.toHaveBeenCalled(); // nothing stale carried over from the destroyed viewer
  });
});

describe("CesiumRegionalRuntime shoreline", () => {
  const coast: [number, number][][] = [
    [[-67.2, 18.1], [-67.1, 18.2], [-67.0, 18.1]],
    [[-65.5, 18.3], [-65.4, 18.35]],
  ];
  const shoreline = (viewer: InstanceType<typeof h.FakeViewer>) =>
    viewer.entityList.filter((entity) => entity.name === "U.S. Census Bureau TIGER/Line 2025 COASTLINE");

  it("draws no stand-in extent while the shoreline is loading", async () => {
    const { viewer } = await start();
    expect(viewer.entityList.some((entity) => "rectangle" in entity)).toBe(false);
    expect(viewer.entityList.some((entity) => "polyline" in entity || "label" in entity)).toBe(false);
  });

  it("drapes every shoreline line on Google's tiles and credits the source", async () => {
    h.loadArchipelago.mockResolvedValue(coast);
    const { viewer } = await startWithRoot();
    expect(viewer.scene.globe.show).toBe(false);
    expect(shoreline(viewer).map((entity) => entity.polyline)).toMatchObject([
      { positions: [-67.2, 18.1, -67.1, 18.2, -67.0, 18.1], clampToGround: true },
      { positions: [-65.5, 18.3, -65.4, 18.35], clampToGround: true },
    ]);
    expect(viewer.creditDisplay.addStaticCredit).toHaveBeenCalledExactlyOnceWith(
      expect.objectContaining({ html: "U.S. Census Bureau TIGER/Line 2025 COASTLINE", showOnScreen: true }),
    );
    expect(viewer.scene.requestRender).toHaveBeenCalled();
  });

  it("draws it flat above the grid globe, and redraws it there when Google falls back", async () => {
    h.loadArchipelago.mockResolvedValue(coast);
    h.state.token = "";
    const grid = await start();
    await vi.advanceTimersByTimeAsync(0);
    expect(shoreline(grid.viewer)[1]).toMatchObject({
      polyline: { positions: [-65.5, 18.3, 60, -65.4, 18.35, 60], clampToGround: false },
    });

    h.state.token = "test-token";
    h.createGoogle.mockRejectedValue(new Error("no tiles"));
    const google = await start();
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS);
    expect(marker(google.container)).toBe("grid-fallback");
    expect(shoreline(google.viewer)).toHaveLength(2);
    expect(shoreline(google.viewer).every((entity) => (entity.polyline as { clampToGround: boolean }).clampToGround === false)).toBe(true);
  });

  it("keeps the shoreline when overlays are replaced", async () => {
    h.loadArchipelago.mockResolvedValue(coast);
    const { runtime, viewer } = await start();
    await vi.advanceTimersByTimeAsync(0);
    runtime.setOverlays({ sites: [], boundaries: [[[-66, 18], [-65, 18]]] });
    runtime.setOverlays({ sites: [], boundaries: [] });
    expect(shoreline(viewer)).toHaveLength(2);
    expect(viewer.entityList.filter((entity) => "polyline" in entity)).toHaveLength(2);
  });

  it("says the shoreline is unavailable, and draws no line, when the pinned file is refused", async () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
    h.loadArchipelago.mockRejectedValue(new Error("Unexpected shoreline feature count"));
    const { viewer } = await start();
    await vi.advanceTimersByTimeAsync(0);
    expect(viewer.entityList.some((entity) => "polyline" in entity || "rectangle" in entity)).toBe(false);
    expect(viewer.entityList.filter((entity) => "label" in entity)).toMatchObject([
      { label: { text: "SHORELINE UNAVAILABLE" } },
    ]);
    expect(warn).toHaveBeenCalledOnce();
    expect(viewer.creditDisplay.addStaticCredit).not.toHaveBeenCalled();
  });

  it("stops the load on destroy and draws nothing if it arrives afterwards", async () => {
    let arrive: (lines: [number, number][][]) => void = () => undefined;
    h.loadArchipelago.mockReturnValue(new Promise((resolve) => (arrive = resolve)));
    const { runtime, viewer } = await start();
    const signal = h.loadArchipelago.mock.calls[0][0];
    expect(signal.aborted).toBe(false);
    runtime.destroy();
    expect(signal.aborted).toBe(true);
    arrive(coast);
    await vi.advanceTimersByTimeAsync(0);
    expect(viewer.entities.add).not.toHaveBeenCalled();
    expect(viewer.creditDisplay.addStaticCredit).not.toHaveBeenCalled();
  });
});

describe("CesiumRegionalRuntime reconstruction", () => {
  const SCENE = { bounds: [0, 0, 1, 1] as [number, number, number, number], volumes: [], ground: [] };
  beforeEach(() => {
    layer.update.mockClear();
    layer.destroy.mockClear();
  });

  it("hides Google's present-day mesh while open and restores it on close", async () => {
    const { runtime, viewer, tileset } = await startWithRoot();
    tileset.tileLoad.raise();

    runtime.setReconstruction(SCENE);
    expect(tileset.show).toBe(false);
    expect(viewer.scene.globe.show).toBe(true);

    runtime.setReconstruction(null);
    expect(layer.destroy).toHaveBeenCalledTimes(1);
    expect(tileset.show).toBe(true);
    expect(viewer.scene.globe.show).toBe(false);
  });

  it("lets Google finish loading while open, then hides it at once", async () => {
    const { runtime, container, tileset } = await startWithRoot();
    runtime.setReconstruction(SCENE);
    // Hidden now, it would never load and the startup timeout would drop it.
    expect(tileset.show).toBe(true);

    tileset.tileLoad.raise();
    expect(tileset.show).toBe(false);
    expect(marker(container)).toBe("google-photorealistic");
  });

  it("closes onto the grid when Google failed while open", async () => {
    const { runtime, viewer } = await startWithRoot();
    runtime.setReconstruction(SCENE);
    await vi.advanceTimersByTimeAsync(TIMEOUT_MS);
    const grid = viewer.imageryLayers.addImageryProvider.mock.results[0].value as { show: boolean };
    expect(grid.show).toBe(false);

    runtime.setReconstruction(null);
    expect(grid.show).toBe(true);
    expect(viewer.scene.globe.show).toBe(true);
  });

  it("passes a photo's status on until the listener unsubscribes", async () => {
    h.state.token = "";
    const { runtime } = await start();
    const listener = vi.fn();
    const unsubscribe = runtime.onReconstructionGroundStatus(listener);
    runtime.setReconstruction(SCENE);
    groundStatus.report("f", "partial");
    unsubscribe();
    groundStatus.report("f", "failed");
    expect(listener.mock.calls).toEqual([["f", "partial"]]);
  });

  it("reuses one layer for later dates", async () => {
    h.state.token = "";
    const { runtime } = await start();
    runtime.setReconstruction(SCENE);
    runtime.setReconstruction({ ...SCENE });
    expect(layer.update).toHaveBeenCalledTimes(2);
    expect(layer.destroy).not.toHaveBeenCalled();
  });
});
