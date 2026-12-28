import * as Cesium from "cesium";

import type { GroundStatus, ReconstructionCamera, ReconstructionScene, SceneGround, SceneSide, SceneVolume } from "./reconstructionScene";
import type { ViewInsets } from "./SpatialRuntime";

/**
 * Draws a ReconstructionScene in a Cesium viewer: footprints raised into
 * volumes, their edges, and dated aerial photos on the ground.
 *
 * Volumes are primitives, not entities, because the swipe comparison needs a
 * per-side discard in the fragment shader (Cesium offers `splitDirection` for
 * imagery, tilesets and models, but not for plain geometry). The shader also
 * lights them from a fixed direction: Cesium's default follows the sun at the
 * current clock time, which leaves the scene black at night.
 */
const BASE_COLOR = "#1c2f38";
const MIN_ZOOM_DISTANCE_M = 15;
const TILE_RETRIES = 2;
const TRANSPARENT_PIXEL =
  "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR4nGNgAAIAAAUAAXpeqz8AAAAASUVORK5CYII=";

function shader(side: SceneSide, body: string): string {
  const discard = side === "both" ? "" : `if (gl_FragCoord.x ${side === "left" ? ">" : "<"} czm_splitPosition) discard;`;
  return `
in vec4 v_color;
${body.includes("v_normalEC") ? "in vec3 v_positionEC;\nin vec3 v_normalEC;" : ""}
void main()
{
    ${discard}
    ${body}
}
`;
}
const LIT = `vec3 light = normalize(vec3(-0.45, 0.8, 0.5));
    float shade = 0.5 + 0.5 * max(dot(normalize(v_normalEC), light), 0.0);
    out_FragColor = czm_gammaCorrect(vec4(v_color.rgb * shade, v_color.a));`;
const FLAT = "out_FragColor = czm_gammaCorrect(v_color);";

function volumePrimitives(volume: SceneVolume): Cesium.Primitive[] {
  const shape = {
    polygonHierarchy: new Cesium.PolygonHierarchy(Cesium.Cartesian3.fromDegreesArray(volume.ring.flat())),
    height: volume.topM,
    extrudedHeight: volume.baseM,
  };
  const translucent = volume.opacity < 1;
  const color = (css: string, alpha: number) => ({
    color: Cesium.ColorGeometryInstanceAttribute.fromColor(Cesium.Color.fromCssColorString(css).withAlpha(alpha)),
  });
  // Built synchronously: the shapes are small, and an asynchronous build would
  // blank a structure for a few frames each time the date changes it.
  return [
    new Cesium.Primitive({
      geometryInstances: new Cesium.GeometryInstance({
        geometry: new Cesium.PolygonGeometry({ ...shape, vertexFormat: Cesium.PerInstanceColorAppearance.VERTEX_FORMAT }),
        attributes: color(volume.fill, volume.opacity),
      }),
      appearance: new Cesium.PerInstanceColorAppearance({
        translucent,
        closed: true,
        fragmentShaderSource: shader(volume.side, LIT),
      }),
      asynchronous: false,
    }),
    new Cesium.Primitive({
      geometryInstances: new Cesium.GeometryInstance({
        geometry: new Cesium.PolygonOutlineGeometry(shape),
        attributes: color(volume.edge, translucent ? 0.9 : 0.55),
      }),
      appearance: new Cesium.PerInstanceColorAppearance({
        flat: true,
        translucent: true,
        fragmentShaderSource: shader(volume.side, FLAT),
      }),
      asynchronous: false,
    }),
  ];
}

/**
 * Where to look, and from how far, so that a view authored for a full window
 * is centred and as wide in the part of the canvas no panel covers. Cesium's
 * field of view spans the longer side of the canvas.
 */
export function framingInUncoveredArea(
  view: ReconstructionCamera,
  canvas: { width: number; height: number },
  insets: ViewInsets,
  fovRadians: number,
): { center: Cesium.Cartesian3; rangeM: number } {
  const target = Cesium.Cartesian3.fromDegrees(...view.target, view.targetHeightM);
  const longSide = Math.max(canvas.width, canvas.height);
  if (longSide <= 0) return { center: target, rangeM: view.rangeM };
  // Never zoom out more than fourfold, however little is uncovered.
  const freeWidth = Math.max(canvas.width - insets.left - insets.right, longSide / 4);
  const rangeM = view.rangeM * (longSide / freeWidth);
  const metresPerPixel = (2 * rangeM * Math.tan(fovRadians / 2)) / longSide;
  const rightM = -((insets.left - insets.right) / 2) * metresPerPixel;
  const upM = ((insets.top - insets.bottom) / 2) * metresPerPixel;

  const heading = Cesium.Math.toRadians(view.headingDegrees);
  const pitch = Cesium.Math.toRadians(view.pitchDegrees);
  // The view plane's right and up axes, in east-north-up at the target.
  const offset = new Cesium.Cartesian3(
    rightM * Math.cos(heading) - upM * Math.sin(pitch) * Math.sin(heading),
    -rightM * Math.sin(heading) - upM * Math.sin(pitch) * Math.cos(heading),
    upM * Math.cos(pitch),
  );
  const frame = Cesium.Transforms.eastNorthUpToFixedFrame(target);
  return { center: Cesium.Matrix4.multiplyByPoint(frame, offset, new Cesium.Cartesian3()), rangeM };
}

const SPLIT: Record<SceneSide, Cesium.SplitDirection> = {
  both: Cesium.SplitDirection.NONE,
  left: Cesium.SplitDirection.LEFT,
  right: Cesium.SplitDirection.RIGHT,
};

/**
 * Retries a photo's failed tiles and reports how the photo as a whole is doing.
 * Cesium reports failures only, so successes are seen by wrapping requestImage.
 */
function watchTiles(provider: Cesium.UrlTemplateImageryProvider, report: (status: GroundStatus) => void): void {
  // Per tile: the retry count in Cesium's own error is shared by the whole layer.
  const retries = new Map<string, number>();
  let pending = 0;
  let loaded = false;
  let gaveUp = false;
  let status: GroundStatus = "loading";
  const settle = () => {
    let next = status;
    if (gaveUp && loaded) next = "partial";
    else if (gaveUp && pending === 0) next = "failed";
    if (next === status) return;
    status = next;
    report(status);
  };

  const requestImage = provider.requestImage.bind(provider);
  provider.requestImage = (x, y, level, request) => {
    const image = requestImage(x, y, level, request);
    // Undefined: Cesium postponed the tile and will ask again.
    if (!image) return image;
    pending += 1;
    image.then(
      (result) => {
        // An empty answer counts as a failure, and arrives through errorEvent.
        if (!result) return;
        pending -= 1;
        loaded = true;
        settle();
      },
      () => {
        // A cancelled tile is asked for again later, without an errorEvent.
        if (request?.state === Cesium.RequestState.CANCELLED) pending -= 1;
      },
    );
    return image;
  };
  provider.errorEvent.addEventListener((error: Cesium.TileProviderError) => {
    pending -= 1;
    const tile = `${error.level}/${error.x}/${error.y}`;
    const tried = retries.get(tile) ?? 0;
    if (tried < TILE_RETRIES) {
      retries.set(tile, tried + 1);
      error.retry = true;
      return;
    }
    gaveUp = true;
    settle();
  });
}

export class ReconstructionLayer {
  private readonly primitives: Cesium.PrimitiveCollection;
  private readonly drawn = new Map<string, Cesium.Primitive[]>();
  private readonly photos = new Map<string, Cesium.ImageryLayer>();
  private readonly underlay: Cesium.ImageryLayer;
  private readonly restore: () => void;
  private split = 0.5;

  constructor(
    private readonly viewer: Cesium.Viewer,
    private readonly insets: () => ViewInsets,
    private readonly onGroundStatus: (datasetId: string, status: GroundStatus) => void,
  ) {
    this.primitives = new Cesium.PrimitiveCollection();
    viewer.scene.primitives.add(this.primitives);
    // Cesium stretches the edges of the lowest visible imagery layer over the
    // whole globe. With the normal grid hidden that would be a photo, smeared
    // into ground nobody photographed, so an invisible layer goes beneath.
    this.underlay = viewer.imageryLayers.addImageryProvider(
      new Cesium.SingleTileImageryProvider({ url: TRANSPARENT_PIXEL, tileWidth: 1, tileHeight: 1 }),
    );
    const { camera, entities, scene } = viewer;
    const controller = scene.screenSpaceCameraController;
    // Everything the scene normally shows is present-day context. Put it back,
    // with the camera where it was, when the tool closes.
    const before = {
      baseColor: scene.globe.baseColor,
      minimumZoomDistance: controller.minimumZoomDistance,
      destination: camera.position.clone(),
      orientation: { direction: camera.direction.clone(), up: camera.up.clone() },
    };
    entities.show = false;
    scene.globe.baseColor = Cesium.Color.fromCssColorString(BASE_COLOR);
    controller.minimumZoomDistance = MIN_ZOOM_DISTANCE_M;
    // Worked out per frame: panels and the window can change size at any time.
    const stopSplit = scene.preRender.addEventListener(() => {
      const width = viewer.canvas.clientWidth;
      const { left, right } = this.insets();
      if (width > 0) scene.splitPosition = (left + this.split * Math.max(0, width - left - right)) / width;
    });
    this.restore = () => {
      stopSplit();
      entities.show = true;
      scene.globe.baseColor = before.baseColor;
      controller.minimumZoomDistance = before.minimumZoomDistance;
      camera.cancelFlight();
      camera.setView({ destination: before.destination, orientation: before.orientation });
    };
  }

  update(next: ReconstructionScene): void {
    // Keyed by content, so only what changed between two dates is rebuilt.
    const volumes = new Map(next.volumes.map((volume) => [JSON.stringify(volume), volume]));
    for (const [key, primitives] of this.drawn) {
      if (volumes.has(key)) continue;
      primitives.forEach((primitive) => this.primitives.remove(primitive));
      this.drawn.delete(key);
    }
    for (const [key, volume] of volumes) {
      if (this.drawn.has(key)) continue;
      const primitives = volumePrimitives(volume);
      primitives.forEach((primitive) => this.primitives.add(primitive));
      this.drawn.set(key, primitives);
    }

    const ground = new Map(next.ground.map((photo) => [JSON.stringify([photo, next.bounds]), photo]));
    for (const [key, layer] of this.photos) {
      if (ground.has(key)) continue;
      this.viewer.imageryLayers.remove(layer);
      this.photos.delete(key);
    }
    for (const [key, photo] of ground) {
      if (!this.photos.has(key)) this.photos.set(key, this.addPhoto(photo, next.bounds));
    }
  }

  private addPhoto(photo: SceneGround, bounds: ReconstructionScene["bounds"]): Cesium.ImageryLayer {
    const provider = new Cesium.UrlTemplateImageryProvider({
      url: photo.urlTemplate,
      minimumLevel: photo.minZoom,
      maximumLevel: photo.maxZoom,
      // Also keeps Cesium from asking for many tiles at the minimum level.
      rectangle: Cesium.Rectangle.fromDegrees(...bounds),
      credit: photo.attribution,
    });
    const layer = this.viewer.imageryLayers.addImageryProvider(provider);
    layer.splitDirection = SPLIT[photo.side];
    this.onGroundStatus(photo.datasetId, "loading");
    watchTiles(provider, (status) => {
      // Tiles still in flight when a photo is removed have nothing left to say.
      if ([...this.photos.values()].includes(layer)) this.onGroundStatus(photo.datasetId, status);
    });
    return layer;
  }

  setSplit(split: number): void {
    this.split = split;
  }

  flyTo(view: ReconstructionCamera, animate: boolean): void {
    const { camera, canvas } = this.viewer;
    const { center, rangeM } = framingInUncoveredArea(
      view,
      { width: canvas.clientWidth, height: canvas.clientHeight },
      this.insets(),
      (camera.frustum as Cesium.PerspectiveFrustum).fov ?? Cesium.Math.PI_OVER_THREE,
    );
    camera.flyToBoundingSphere(
      new Cesium.BoundingSphere(center, 1),
      {
        duration: animate ? 2.5 : 0,
        offset: new Cesium.HeadingPitchRange(
          Cesium.Math.toRadians(view.headingDegrees),
          Cesium.Math.toRadians(view.pitchDegrees),
          rangeM,
        ),
      },
    );
  }

  destroy(): void {
    this.viewer.scene.primitives.remove(this.primitives);
    this.photos.forEach((layer) => this.viewer.imageryLayers.remove(layer));
    this.viewer.imageryLayers.remove(this.underlay);
    this.drawn.clear();
    this.photos.clear();
    this.restore();
  }
}
