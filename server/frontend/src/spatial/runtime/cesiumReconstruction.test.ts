import * as Cesium from "cesium";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { framingInUncoveredArea, ReconstructionLayer } from "./cesiumReconstruction";
import type { ReconstructionScene, SceneMesh, SceneVolume } from "./reconstructionScene";

// Real Cesium geometry and appearance classes; only the viewer (WebGL) is faked.
function fakeViewer() {
  const collections: Cesium.PrimitiveCollection[] = [];
  // Real, so Cesium itself decides which layer is the base layer. The normal
  // scene's grid is already there, hidden as the runtime hides it.
  const imageryLayers = new Cesium.ImageryLayerCollection();
  const grid = new Cesium.ImageryLayer(new Cesium.UrlTemplateImageryProvider({ url: "grid" }), { show: false });
  imageryLayers.add(grid);
  const position = new Cesium.Cartesian3(1, 2, 3);
  const canvas = Object.defineProperties(document.createElement("canvas"), {
    clientWidth: { value: 1000 },
    clientHeight: { value: 500 },
  });
  const viewer = {
    canvas,
    entities: { show: true },
    camera: {
      position,
      direction: new Cesium.Cartesian3(0, 0, -1),
      up: new Cesium.Cartesian3(0, 1, 0),
      setView: vi.fn(),
      cancelFlight: vi.fn(),
      flyToBoundingSphere: vi.fn(),
    },
    scene: {
      pick: vi.fn<() => unknown>(),
      preRender: new Cesium.Event(),
      splitPosition: 0,
      globe: { baseColor: "before" },
      screenSpaceCameraController: { minimumZoomDistance: 250 },
      primitives: {
        add: (item: Cesium.PrimitiveCollection) => { collections.push(item); return item; },
        remove: (item: Cesium.PrimitiveCollection) => collections.splice(collections.indexOf(item), 1).length > 0,
      },
    },
    imageryLayers,
  };
  const layers = () => Array.from({ length: imageryLayers.length }, (_, index) => imageryLayers.get(index));
  /** The aerial photos on the globe, lowest first. */
  const photos = () => layers().filter((layer) => layer !== grid && layer.imageryProvider instanceof Cesium.UrlTemplateImageryProvider);
  return { viewer, collections, grid, layers, photos };
}

const volume = (id: string, more: Partial<SceneVolume> = {}): SceneVolume => ({
  id, ring: [[0, 0], [0.001, 0], [0.001, 0.001]], baseM: 0, topM: 5, fill: "#ffffff", edge: "#000000", opacity: 1, side: "both", ...more,
});
const scene = (volumes: SceneVolume[], ground: ReconstructionScene["ground"] = []): ReconstructionScene =>
  ({ bounds: [0, 0, 0.01, 0.01], volumes, ground });

describe("ReconstructionLayer", () => {
  let fake: ReturnType<typeof fakeViewer>;
  let layer: ReconstructionLayer;
  const onGroundStatus = vi.fn();
  const insets = { top: 0, right: 400, bottom: 0, left: 200 };
  beforeEach(() => {
    fake = fakeViewer();
    layer = new ReconstructionLayer(fake.viewer as unknown as Cesium.Viewer, () => insets, onGroundStatus);
  });
  const primitive = (index: number) => fake.collections[0].get(index) as Cesium.Primitive;
  const fragment = (index: number) => primitive(index).appearance.fragmentShaderSource;

  it("draws a solid and its edges per volume, and rebuilds only what changed", () => {
    layer.update(scene([volume("a"), volume("b")]));
    expect(fake.collections[0].length).toBe(4);
    const kept = primitive(0);

    layer.update(scene([volume("a"), volume("b", { topM: 9 })]));
    expect(fake.collections[0].length).toBe(4);
    expect(primitive(0)).toBe(kept);
  });

  const mesh = (key: string): SceneMesh => ({
    id: "m", key, pickId: "lares", positions: [0, 0, 5, 0.001, 0, 5, 0.001, 0.001, 9], indices: [0, 1, 2],
    fill: "#ffffff", opacity: 1, side: "both",
  });

  it("draws meshes and lines, and rebuilds a mesh only when its key changes", () => {
    const line = { id: "l", points: [[0, 0, 1], [0.001, 0, 2]] as [number, number, number][], color: "#ffffff", widthPx: 2, side: "both" as const };
    layer.update({ ...scene([]), meshes: [mesh("one")], lines: [line] });
    expect(fake.collections[0].length).toBe(2);
    const kept = primitive(0);
    layer.update({ ...scene([]), meshes: [mesh("one")], lines: [] });
    expect(fake.collections[0].length).toBe(1);
    expect(primitive(0)).toBe(kept);
    layer.update({ ...scene([]), meshes: [mesh("two")], lines: [] });
    expect(primitive(0)).not.toBe(kept);
  });

  it("reports a click on a rock layer, and not one beside it", () => {
    const onPick = vi.fn();
    layer.destroy();
    layer = new ReconstructionLayer(fake.viewer as unknown as Cesium.Viewer, () => insets, onGroundStatus, onPick);
    // jsdom only captures a pointer for an element in the document.
    fake.viewer.canvas.setPointerCapture = vi.fn();
    const press = () => ["pointerdown", "pointerup"].forEach((type) => fake.viewer.canvas.dispatchEvent(
      Object.assign(new MouseEvent(type, { clientX: 5, clientY: 5, button: 0, bubbles: true }), { pointerType: "mouse", pointerId: 1 }),
    ));
    fake.viewer.scene.pick.mockReturnValue(undefined);
    press();
    expect(onPick).not.toHaveBeenCalled();
    fake.viewer.scene.pick.mockReturnValue({ id: "lares" });
    press();
    expect(onPick).toHaveBeenCalledWith("lares");
  });

  it("cuts each side at the divider in the shader, and nothing else", () => {
    layer.update(scene([volume("a"), volume("l", { side: "left" }), volume("r", { side: "right" })]));
    expect(fragment(0)).not.toContain("czm_splitPosition");
    expect(fragment(2)).toContain("gl_FragCoord.x > czm_splitPosition");
    expect(fragment(3)).toContain("gl_FragCoord.x > czm_splitPosition");
    expect(fragment(4)).toContain("gl_FragCoord.x < czm_splitPosition");
  });

  it("keeps the divider inside the uncovered area", () => {
    layer.setSplit(0.5);
    fake.viewer.scene.preRender.raiseEvent();
    expect(fake.viewer.scene.splitPosition).toBeCloseTo(0.4); // middle of 200-600 of 1000 px
  });

  it("draws a planned volume translucent", () => {
    layer.update(scene([volume("p", { opacity: 0.4 })]));
    expect(primitive(0).appearance.translucent).toBe(true);
  });

  it("drapes an aerial photo on its side and removes it again", () => {
    const photo = { datasetId: "f", urlTemplate: "http://x/{z}/{x}/{y}.png", minZoom: 14, maxZoom: 20, attribution: "NOAA", side: "left" as const };
    layer.update(scene([], [photo]));
    expect(fake.photos()).toHaveLength(1);
    expect(fake.photos()[0].splitDirection).toBe(Cesium.SplitDirection.LEFT);
    layer.update(scene([]));
    expect(fake.photos()).toHaveLength(0);
  });

  it("never lets a photo be the base layer, whose edges Cesium stretches over the globe", () => {
    const photo = { datasetId: "f", urlTemplate: "http://x/{z}/{x}/{y}.png", minZoom: 14, maxZoom: 20, attribution: "NOAA", side: "both" as const };
    const stretched = () => fake.photos().map((shown) => shown.isBaseLayer());
    layer.update(scene([], [photo]));
    expect(stretched()).toEqual([false]);
    layer.update(scene([], [{ ...photo, side: "left" }, { ...photo, datasetId: "g", side: "right" }]));
    expect(stretched()).toEqual([false, false]);
    layer.update(scene([], [{ ...photo, datasetId: "g" }]));
    expect(stretched()).toEqual([false]);

    layer.destroy();
    expect(fake.layers()).toEqual([fake.grid]);
  });

  it("puts the scene and camera back when destroyed", () => {
    const { viewer } = fake;
    expect(viewer.entities.show).toBe(false);
    expect(viewer.scene.screenSpaceCameraController.minimumZoomDistance).toBeLessThan(250);
    viewer.camera.position.x = 99;

    layer.destroy();
    expect(viewer.entities.show).toBe(true);
    expect(viewer.scene.splitPosition).toBe(0);
    expect(viewer.scene.globe.baseColor).toBe("before");
    expect(viewer.scene.screenSpaceCameraController.minimumZoomDistance).toBe(250);
    expect(viewer.camera.setView).toHaveBeenCalledWith(
      expect.objectContaining({ destination: new Cesium.Cartesian3(1, 2, 3) }),
    );
    expect(fake.collections).toHaveLength(0);
  });

  it("restores initially hidden entities and a non-default preexisting split", () => {
    const prior = fakeViewer();
    prior.viewer.entities.show = false;
    prior.viewer.scene.splitPosition = 0.27;
    const reconstruction = new ReconstructionLayer(prior.viewer as unknown as Cesium.Viewer, () => insets, onGroundStatus);
    reconstruction.setSplit(0.9);
    prior.viewer.scene.preRender.raiseEvent();
    expect(prior.viewer.scene.splitPosition).not.toBe(0.27);
    reconstruction.destroy();
    expect(prior.viewer.entities.show).toBe(false);
    expect(prior.viewer.scene.splitPosition).toBe(0.27);
  });

});

describe("ReconstructionLayer photo tiles", () => {
  const PHOTO = { datasetId: "f", urlTemplate: "http://x/{z}/{x}/{y}.png", minZoom: 14, maxZoom: 20, attribution: "NOAA", side: "both" as const };
  const image = {} as HTMLImageElement;
  const onGroundStatus = vi.fn();
  /** Replies per tile x, used in turn; the last one repeats. */
  let replies: Record<number, (() => Promise<HTMLImageElement> | undefined)[]>;
  let requests: number[];
  let fake: ReturnType<typeof fakeViewer>;
  let layer: ReconstructionLayer;
  const ok = () => Promise.resolve(image);
  const bad = () => Promise.reject(new Error("502"));

  beforeEach(() => {
    replies = {};
    requests = [];
    onGroundStatus.mockClear();
    vi.spyOn(Cesium.UrlTemplateImageryProvider.prototype, "requestImage").mockImplementation((x) => {
      requests.push(x);
      const queue = replies[x];
      return (queue.length > 1 ? queue.shift() : queue[0])?.();
    });
    fake = fakeViewer();
    layer = new ReconstructionLayer(fake.viewer as unknown as Cesium.Viewer, () => ({ top: 0, right: 0, bottom: 0, left: 0 }), onGroundStatus);
    layer.update(scene([], [PHOTO]));
  });
  afterEach(() => vi.restoreAllMocks());

  /** Ask for a tile the way the globe does, through Cesium's own retry loop. */
  function load(x: number, imagery = fake.photos()[0]) {
    (imagery as unknown as { _requestImagery: (tile: object) => void })._requestImagery({ x, y: 0, level: 14 });
  }
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));
  const statuses = () => onGroundStatus.mock.calls.map(([id, status]) => `${String(id)}:${String(status)}`);

  it("says nothing about a tile that loads on a retry", async () => {
    replies = { 1: [bad, bad, ok] };
    load(1);
    await settle();
    expect(requests).toEqual([1, 1, 1]);
    expect(statuses()).toEqual(["f:loading"]);
  });

  it("retries each tile twice, however many others fail", async () => {
    replies = { 1: [bad], 2: [bad], 3: [ok] };
    [1, 2, 3].forEach((x) => load(x));
    await settle();
    expect(requests.filter((x) => x === 1)).toHaveLength(3);
    expect(requests.filter((x) => x === 2)).toHaveLength(3);
    expect(statuses()).toEqual(["f:loading", "f:partial"]);
  });

  it("is partial, not failed, when the good tile arrives after the bad one", async () => {
    let arrive: (value: HTMLImageElement) => void = () => undefined;
    replies = { 1: [bad], 2: [() => new Promise((resolve) => { arrive = resolve; })] };
    load(2);
    load(1);
    await settle();
    expect(statuses()).toEqual(["f:loading"]);
    arrive(image);
    await settle();
    expect(statuses()).toEqual(["f:loading", "f:partial"]);
  });

  it("is failed once no tile loaded and none is left to wait for", async () => {
    replies = { 1: [bad], 2: [bad], 3: [() => undefined] };
    load(3); // postponed by Cesium: not a tile in flight
    load(1);
    load(2);
    await settle();
    expect(statuses()).toEqual(["f:loading", "f:failed"]);
  });

  it("is silent about a photo that is no longer shown", async () => {
    replies = { 1: [bad] };
    load(1);
    layer.update(scene([]));
    await settle();
    expect(statuses()).toEqual(["f:loading"]);
  });

  it("lays the same flight afresh under another site", () => {
    layer.update({ ...scene([], [PHOTO]), bounds: [1, 1, 1.01, 1.01] });
    expect(fake.photos()).toHaveLength(1);
    expect(Cesium.Math.toDegrees(fake.photos()[0].imageryProvider.rectangle.west)).toBeCloseTo(1);
  });
});

describe("framingInUncoveredArea", () => {
  const view = { target: [-66.35, 17.75] as [number, number], targetHeightM: 5, headingDegrees: 35, pitchDegrees: -25, rangeM: 300 };
  const canvas = { width: 1400, height: 700 };
  const fov = Cesium.Math.PI_OVER_THREE;
  const target = Cesium.Cartesian3.fromDegrees(-66.35, 17.75, 5);

  /** Where the target lands on the canvas, projected through a real Cesium camera. */
  function pixelOfTarget(insets: { top: number; right: number; bottom: number; left: number }) {
    const { center, rangeM } = framingInUncoveredArea(view, canvas, insets, fov);
    const camera = new Cesium.Camera({
      drawingBufferWidth: canvas.width,
      drawingBufferHeight: canvas.height,
      mapProjection: new Cesium.GeographicProjection(),
      mode: Cesium.SceneMode.SCENE3D,
    } as unknown as Cesium.Scene);
    camera.lookAt(center, new Cesium.HeadingPitchRange(Cesium.Math.toRadians(35), Cesium.Math.toRadians(-25), rangeM));
    const eye = Cesium.Matrix4.multiplyByPoint(camera.viewMatrix, target, new Cesium.Cartesian3());
    const scale = canvas.width / 2 / Math.tan(fov / 2) / -eye.z;
    return { x: canvas.width / 2 + eye.x * scale, y: canvas.height / 2 - eye.y * scale, rangeM };
  }

  it("changes nothing when nothing is covered", () => {
    const pixel = pixelOfTarget({ top: 0, right: 0, bottom: 0, left: 0 });
    expect(pixel.x).toBeCloseTo(700, 0);
    expect(pixel.y).toBeCloseTo(350, 0);
    expect(pixel.rangeM).toBe(300);
  });

  it("puts the target in the middle of the uncovered area, and backs off to fit", () => {
    const pixel = pixelOfTarget({ top: 100, right: 500, bottom: 0, left: 200 });
    expect(pixel.x).toBeCloseTo(550, 0);
    expect(pixel.y).toBeCloseTo(400, 0);
    expect(pixel.rangeM).toBeCloseTo(600);
  });
});
