import * as Cesium from "cesium";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ReconstructionLayer } from "./cesiumReconstruction";
import type { ReconstructionScene, SceneVolume } from "./reconstructionScene";

// Real Cesium geometry and appearance classes; only the viewer (WebGL) is faked.
function fakeViewer() {
  const collections: Cesium.PrimitiveCollection[] = [];
  const imagery: Cesium.ImageryLayer[] = [];
  const position = new Cesium.Cartesian3(1, 2, 3);
  const viewer = {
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
  beforeEach(() => {
    fake = fakeViewer();
    layer = new ReconstructionLayer(fake.viewer as unknown as Cesium.Viewer, onGroundError);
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
    expect(viewer.scene.globe.baseColor).toBe("before");
    expect(viewer.scene.screenSpaceCameraController.minimumZoomDistance).toBe(250);
    expect(viewer.camera.setView).toHaveBeenCalledWith(
      expect.objectContaining({ destination: new Cesium.Cartesian3(1, 2, 3) }),
    );
    expect(fake.collections).toHaveLength(0);
  });
});
