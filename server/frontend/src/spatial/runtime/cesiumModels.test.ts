import * as Cesium from "cesium";
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from "vitest";

import { clippingPlanes, ModelLayer, pickedModelPart, placement } from "./cesiumModels";
import type { SceneModel } from "./reconstructionScene";

const want = (more: Partial<SceneModel> = {}): SceneModel => ({
  id: "church/both", pickId: "church", url: "church.glb", position: [-67, 18], heightM: 5, headingDegrees: 90,
  parts: ["walls", "roof"], allParts: ["walls", "roof"], side: "both", clip: null, ...more,
});

function fakeModel() {
  const nodes = new Map(["walls", "roof"].map((name) => [name, { show: true }]));
  return {
    nodes, getNode: (name: string) => nodes.get(name), clippingPlanes: undefined as unknown,
    readyEvent: new Cesium.Event(), errorEvent: new Cesium.Event(), destroy: vi.fn(),
  };
}

describe("placement", () => {
  it("points the model's own +y along its heading", () => {
    const at = (x: number, y: number, z: number) => Cesium.Cartographic.fromCartesian(
      Cesium.Matrix4.multiplyByPoint(placement(want()), new Cesium.Cartesian3(x, y, z), new Cesium.Cartesian3()));
    const origin = at(0, 0, 0);
    expect(origin.height).toBeCloseTo(5, 3);
    const ahead = at(0, 100, 0);
    expect(ahead.longitude).toBeGreaterThan(origin.longitude);
    expect(ahead.latitude).toBeCloseTo(origin.latitude, 8);
    expect(at(100, 0, 0).latitude).toBeLessThan(origin.latitude);
  });
});

describe("clippingPlanes", () => {
  it("keeps what is inside the area, whatever the heading", () => {
    const model = want({ clip: [-67.001, 17.999, -67, 18.001] });
    const planes = clippingPlanes(model)!;
    const back = Cesium.Matrix4.inverse(planes.modelMatrix, new Cesium.Matrix4());
    const kept = (x: number, y: number) => {
      const p = Cesium.Matrix4.multiplyByPoint(back, new Cesium.Cartesian3(x, y, 0), new Cesium.Cartesian3());
      return [0, 1, 2, 3].every((i) => Cesium.Cartesian3.dot(planes.get(i).normal, p) + planes.get(i).distance >= 0);
    };
    // Heading 90: the model's +y is east and its +x south. East of -67 is cut away.
    expect(kept(0, -20)).toBe(true);
    expect(kept(0, 20)).toBe(false);
    expect(kept(200, -20)).toBe(false);
    expect(clippingPlanes(want())).toBeUndefined();
  });
});

describe("ModelLayer", () => {
  const collection = { add: vi.fn(), remove: vi.fn() };
  const light = { before: true };
  const onError = vi.fn();
  let scene: { light: unknown; shadowMap: { enabled: boolean } };
  let layer: ModelLayer;
  let model: ReturnType<typeof fakeModel>;
  let load: MockInstance;
  beforeEach(() => {
    vi.clearAllMocks();
    model = fakeModel();
    load = vi.spyOn(Cesium.Model, "fromGltfAsync").mockImplementation(() => Promise.resolve(model as unknown as Cesium.Model));
    scene = { light, shadowMap: { enabled: false } };
    layer = new ModelLayer(scene as unknown as Cesium.Scene, collection as unknown as Cesium.PrimitiveCollection, onError);
  });
  afterEach(() => vi.restoreAllMocks());
  const settle = () => new Promise((done) => { setTimeout(done); });

  it("loads a model once and only shows and hides its parts after that", async () => {
    layer.update([want({ parts: ["walls"] })], false);
    await settle();
    model.readyEvent.raiseEvent(model);
    expect([...model.nodes.values()].map(({ show }) => show)).toEqual([true, false]);
    layer.update([want()], true);
    expect(model.nodes.get("roof")!.show).toBe(true);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("lights the scene while a model is shown, and puts everything back", async () => {
    layer.update([want()], false);
    await settle();
    expect(scene.light).toBeInstanceOf(Cesium.DirectionalLight);
    expect(scene.shadowMap.enabled).toBe(true);
    layer.update([], false);
    expect(collection.remove).toHaveBeenCalledWith(model);
    expect(scene.light).toBe(light);
    expect(scene.shadowMap.enabled).toBe(false);
  });

  it("drops a model that arrives after it is no longer wanted", async () => {
    layer.update([want()], false);
    layer.update([], false);
    await settle();
    expect(collection.add).not.toHaveBeenCalled();
    expect(model.destroy).toHaveBeenCalled();
  });

  it("applies a cut made while the file was loading", async () => {
    layer.update([want()], false);
    layer.update([want({ clip: [-67.001, 17.999, -67, 18.001] })], false);
    await settle();
    expect(model.clippingPlanes).toBeInstanceOf(Cesium.ClippingPlaneCollection);
  });

  it("reports a file that cannot be loaded", async () => {
    load.mockRejectedValueOnce(new Error("404"));
    layer.update([want()], false);
    await settle();
    expect(onError).toHaveBeenCalledWith("church");
  });
});

it("names the part that was clicked", () => {
  expect(pickedModelPart({ id: "model/church", detail: { node: { _name: "roof" } } })).toBe("model/church/roof");
  expect(pickedModelPart({ id: "limestone" })).toBeUndefined();
  expect(pickedModelPart(undefined)).toBeUndefined();
});
