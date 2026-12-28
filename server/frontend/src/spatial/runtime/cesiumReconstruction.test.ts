import * as Cesium from "cesium";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { framingInUncoveredArea, ReconstructionLayer } from "./cesiumReconstruction";
import type { ReconstructionScene, SceneVolume } from "./reconstructionScene";

// Real Cesium geometry and appearance classes; only the viewer (WebGL) is faked.
function fakeViewer() {
  const collections: Cesium.PrimitiveCollection[] = [];
  const imagery: Cesium.ImageryLayer[] = [];
  const position = new Cesium.Cartesian3(1, 2, 3);
  const viewer = {
    canvas: { clientWidth: 1000, clientHeight: 500 },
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
      preRender: new Cesium.Event(),
      splitPosition: 0,
      globe: { baseColor: "before" },
      screenSpaceCameraController: { minimumZoomDistance: 250 },
      primitives: {
        add: (item: Cesium.PrimitiveCollection) => { collections.push(item); return item; },
        remove: (item: Cesium.PrimitiveCollection) => collections.splice(collections.indexOf(item), 1).length > 0,
      },
    },
    imageryLayers: {
      addImageryProvider: (provider: Cesium.ImageryProvider) => {
        const layer = new Cesium.ImageryLayer(provider);
        imagery.push(layer);
        return layer;
      },
      remove: (layer: Cesium.ImageryLayer) => imagery.splice(imagery.indexOf(layer), 1).length > 0,
    },
  };
  return { viewer, collections, imagery };
}

const volume = (id: string, more: Partial<SceneVolume> = {}): SceneVolume => ({
  id, ring: [[0, 0], [0.001, 0], [0.001, 0.001]], baseM: 0, topM: 5, fill: "#ffffff", edge: "#000000", opacity: 1, side: "both", ...more,
});
const scene = (volumes: SceneVolume[], ground: ReconstructionScene["ground"] = []): ReconstructionScene =>
  ({ bounds: [0, 0, 0.01, 0.01], volumes, ground });

describe("ReconstructionLayer", () => {
  let fake: ReturnType<typeof fakeViewer>;
  let layer: ReconstructionLayer;
  const onGroundError = vi.fn();
  const insets = { top: 0, right: 400, bottom: 0, left: 200 };
  beforeEach(() => {
    fake = fakeViewer();
    layer = new ReconstructionLayer(fake.viewer as unknown as Cesium.Viewer, () => insets, onGroundError);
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
    expect(fake.imagery).toHaveLength(1);
    expect(fake.imagery[0].splitDirection).toBe(Cesium.SplitDirection.LEFT);
    layer.update(scene([]));
    expect(fake.imagery).toHaveLength(0);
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
    const reconstruction = new ReconstructionLayer(prior.viewer as unknown as Cesium.Viewer, () => insets, onGroundError);
    reconstruction.setSplit(0.9);
    prior.viewer.scene.preRender.raiseEvent();
    expect(prior.viewer.scene.splitPosition).not.toBe(0.27);
    reconstruction.destroy();
    expect(prior.viewer.entities.show).toBe(false);
    expect(prior.viewer.scene.splitPosition).toBe(0.27);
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
