import * as Cesium from "cesium";
import { afterEach, expect, it, vi } from "vitest";

import { NO_INSETS } from "./SpatialRuntime";
import { VizSceneLayer } from "./cesiumVizScene";

// Real Cesium math; only the model and the viewer, which need WebGL, are stand-ins.
const TRANSFORM = Cesium.Matrix4.toArray(
  Cesium.Transforms.eastNorthUpToFixedFrame(Cesium.Cartesian3.fromDegrees(-66.6, 18)),
);
const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

function fakeViewer() {
  const light = { name: "sun" };
  return {
    entities: { show: true },
    canvas: { clientWidth: 1000, clientHeight: 800 },
    camera: {
      position: new Cesium.Cartesian3(1, 2, 3),
      direction: new Cesium.Cartesian3(0, 0, -1),
      up: new Cesium.Cartesian3(0, 1, 0),
      frustum: { fov: 1 },
      cancelFlight: vi.fn(),
      setView: vi.fn(),
      flyToBoundingSphere: vi.fn<(sphere: Cesium.BoundingSphere) => void>(),
    },
    scene: {
      light: light as unknown,
      skyAtmosphere: { show: true },
      skyBox: { show: true },
      screenSpaceCameraController: { minimumZoomDistance: 250 },
      primitives: { add: vi.fn(), remove: vi.fn() },
      requestRender: vi.fn(),
    },
    sun: light,
  };
}

function fakeModel() {
  const ready = new Cesium.Event();
  const error = new Cesium.Event();
  const center = Cesium.Cartesian3.fromDegrees(-66.6, 18, 100);
  return { readyEvent: ready, errorEvent: error, boundingSphere: new Cesium.BoundingSphere(center, 5000), destroy: vi.fn() };
}

function open(model: Promise<unknown>) {
  const load = vi.spyOn(Cesium.Model, "fromGltfAsync").mockReturnValue(model as Promise<Cesium.Model>);
  const viewer = fakeViewer();
  const onError = vi.fn();
  const gltf = { asset: {} };
  const layer = new VizSceneLayer(viewer as unknown as Cesium.Viewer, { gltf, transform: TRANSFORM }, () => NO_INSETS, onError);
  return { viewer, onError, layer, load, gltf };
}

afterEach(() => vi.restoreAllMocks());

it("places the glTF by its own matrix, keeps its axes, and looks at it", async () => {
  const model = fakeModel();
  const { viewer, load, gltf } = open(Promise.resolve(model));
  await settle();
  const options = load.mock.calls[0][0];
  expect(options.url).toBe(gltf);
  expect(Cesium.Matrix4.toArray(options.modelMatrix!)).toEqual(TRANSFORM);
  expect(options.forwardAxis).toBe(Cesium.Axis.X);
  expect(options.enableVerticalExaggeration).toBe(false);
  expect(viewer.scene.primitives.add).toHaveBeenCalledWith(model);
  model.readyEvent.raiseEvent();
  await settle();
  const target = viewer.camera.flyToBoundingSphere.mock.calls[0][0].center;
  expect(Cesium.Cartesian3.distance(target, model.boundingSphere.center)).toBeLessThan(0.01);
});

it("lights the relief from above and the north-west", () => {
  const { viewer } = open(new Promise(() => undefined));
  const { direction } = viewer.scene.light as Cesium.DirectionalLight;
  const along = (column: number) =>
    Cesium.Cartesian3.dot(direction, Cesium.Cartesian3.fromArray(TRANSFORM, column * 4));
  expect(along(0)).toBeGreaterThan(0);
  expect(along(1)).toBeLessThan(0);
  expect(along(2)).toBeLessThan(0);
});

it("puts everything back when it closes", async () => {
  const model = fakeModel();
  const { viewer, layer } = open(Promise.resolve(model));
  await settle();
  expect([viewer.entities.show, viewer.scene.skyAtmosphere.show, viewer.scene.skyBox.show]).toEqual([false, false, false]);
  layer.destroy();
  expect([viewer.entities.show, viewer.scene.skyAtmosphere.show, viewer.scene.skyBox.show]).toEqual([true, true, true]);
  expect(viewer.scene.light).toBe(viewer.sun);
  expect(viewer.scene.screenSpaceCameraController.minimumZoomDistance).toBe(250);
  expect(viewer.scene.primitives.remove).toHaveBeenCalledWith(model);
  expect(viewer.camera.setView).toHaveBeenCalledWith(expect.objectContaining({ destination: new Cesium.Cartesian3(1, 2, 3) }));
});

it("does not add a model that arrives after closing, nor report its failure", async () => {
  const model = fakeModel();
  const late = open(Promise.resolve(model));
  late.layer.destroy();
  await settle();
  expect(model.destroy).toHaveBeenCalled();
  expect(late.viewer.scene.primitives.add).not.toHaveBeenCalled();
  const failed = open(Promise.reject(new Error("bad")));
  failed.layer.destroy();
  await settle();
  expect(failed.onError).not.toHaveBeenCalled();
});

it("reports a scene that cannot be read or drawn", async () => {
  const unread = open(Promise.reject(new Error("bad")));
  await settle();
  expect(unread.onError).toHaveBeenCalledTimes(1);
  const model = fakeModel();
  const undrawn = open(Promise.resolve(model));
  await settle();
  model.errorEvent.raiseEvent(new Error("bad"));
  await settle();
  expect(undrawn.onError).toHaveBeenCalledTimes(1);
});
