import * as Cesium from "cesium";

import { framingInUncoveredArea } from "./cesiumReconstruction";
import type { ViewInsets, VizGltfScene } from "./SpatialRuntime";

const PITCH_DEGREES = -35;
/** Close enough to look at one well; the regional limit is far above that. */
const MIN_ZOOM_DISTANCE_M = 50;
/** Where the light goes, in metres east, north and up: from the north-west, as on the relief maps. */
const LIGHT_EAST_NORTH_UP = new Cesium.Cartesian3(1, -1, -1.2);

/**
 * One glTF of the visualization engine, at the position its own `placement`
 * gives. Nothing else is drawn with it: the runtime hides its ground, and the
 * regional markers are hidden here, so the picture holds only what the receipt
 * lists. Everything is put back by `destroy`.
 */
export class VizSceneLayer {
  private model: Cesium.Model | null = null;
  private closed = false;
  private readonly restore: () => void;

  constructor(
    private readonly viewer: Cesium.Viewer,
    scene: VizGltfScene,
    private readonly insets: () => ViewInsets,
    onError: () => void,
  ) {
    const { camera, entities, scene: view } = viewer;
    const controller = view.screenSpaceCameraController;
    const before = {
      minimumZoomDistance: controller.minimumZoomDistance,
      light: view.light,
      destination: camera.position.clone(),
      orientation: { direction: camera.direction.clone(), up: camera.up.clone() },
    };
    entities.show = false;
    // With no globe the atmosphere fills the background with white.
    if (view.skyAtmosphere) view.skyAtmosphere.show = false;
    if (view.skyBox) view.skyBox.show = false;
    // Fixed, so the relief looks the same at any hour.
    view.light = new Cesium.DirectionalLight({
      intensity: 4,
      direction: Cesium.Cartesian3.normalize(
        Cesium.Matrix4.multiplyByPointAsVector(Cesium.Matrix4.fromArray(scene.transform), LIGHT_EAST_NORTH_UP, new Cesium.Cartesian3()),
        new Cesium.Cartesian3(),
      ),
    });
    controller.minimumZoomDistance = MIN_ZOOM_DISTANCE_M;
    this.restore = () => {
      entities.show = true;
      if (view.skyAtmosphere) view.skyAtmosphere.show = true;
      if (view.skyBox) view.skyBox.show = true;
      view.light = before.light;
      controller.minimumZoomDistance = before.minimumZoomDistance;
      camera.cancelFlight();
      camera.setView({ destination: before.destination, orientation: before.orientation });
    };
    void this.load(scene).catch(() => {
      if (!this.closed) onError();
    });
  }

  private async load(scene: VizGltfScene): Promise<void> {
    const model = await Cesium.Model.fromGltfAsync({
      // Cesium also takes the parsed JSON here, though its types say URL only.
      url: scene.gltf as unknown as string,
      modelMatrix: Cesium.Matrix4.fromArray(scene.transform),
      // The default turns the model a quarter circle; X keeps x east and -z north, as in 3D Tiles.
      forwardAxis: Cesium.Axis.X,
      // Heights are already exaggerated by the engine, by the factor in the receipt.
      enableVerticalExaggeration: false,
    });
    if (this.closed) {
      model.destroy();
      return;
    }
    this.model = model;
    const loaded = new Promise<void>((resolve, reject) => {
      model.readyEvent.addEventListener(() => resolve());
      model.errorEvent.addEventListener((error: Error) => reject(error));
    });
    this.viewer.scene.primitives.add(model);
    this.viewer.scene.requestRender();
    await loaded;
    if (this.closed) return;
    const { camera, canvas } = this.viewer;
    const middle = Cesium.Cartographic.fromCartesian(model.boundingSphere.center);
    const { center, rangeM } = framingInUncoveredArea(
      {
        target: [Cesium.Math.toDegrees(middle.longitude), Cesium.Math.toDegrees(middle.latitude)],
        targetHeightM: middle.height,
        headingDegrees: 0,
        pitchDegrees: PITCH_DEGREES,
        rangeM: model.boundingSphere.radius * 2.4,
      },
      { width: canvas.clientWidth, height: canvas.clientHeight },
      this.insets(),
      (camera.frustum as Cesium.PerspectiveFrustum).fov ?? Cesium.Math.PI_OVER_THREE,
    );
    camera.flyToBoundingSphere(new Cesium.BoundingSphere(center, 1), {
      duration: 0,
      offset: new Cesium.HeadingPitchRange(0, Cesium.Math.toRadians(PITCH_DEGREES), rangeM),
    });
  }

  destroy(): void {
    this.closed = true;
    // Removing a primitive also destroys it.
    if (this.model) this.viewer.scene.primitives.remove(this.model);
    this.model = null;
    this.restore();
  }
}
