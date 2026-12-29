import * as Cesium from "cesium";

import type { SceneModel, SceneSide } from "./reconstructionScene";

export const SPLIT: Record<SceneSide, Cesium.SplitDirection> = {
  both: Cesium.SplitDirection.NONE,
  left: Cesium.SplitDirection.LEFT,
  right: Cesium.SplitDirection.RIGHT,
};

/** From the south-west and 45 degrees up, whatever the clock says. */
const SUN = { east: 0.5, north: 0.5, up: -0.72 };

/**
 * Colours by the number the model file has at every corner: 0 measured,
 * 1 sourced, 2 guessed. The colours are those of PART_CERTAINTY, in linear light.
 */
function certaintyShader(): Cesium.CustomShader {
  return new Cesium.CustomShader({
    uniforms: { u_known: { type: Cesium.UniformType.BOOL, value: false } },
    fragmentShaderText: `
void fragmentMain(FragmentInput fsInput, inout czm_modelMaterial material)
{
    if (!u_known) return;
    float known = fsInput.attributes.certainty;
    vec3 tint = known < 0.5 ? vec3(0.051, 0.381, 0.694) : known < 1.5 ? vec3(0.100, 0.521, 0.171) : vec3(0.888, 0.381, 0.019);
    material.diffuse = tint;
}`,
  });
}

/** The model's own axes on the ground: x to the right of its heading, y along it, z up. */
export function placement({ position, heightM, headingDegrees }: SceneModel): Cesium.Matrix4 {
  const ground = Cesium.Transforms.eastNorthUpToFixedFrame(Cesium.Cartesian3.fromDegrees(...position, heightM));
  const turn = Cesium.Matrix3.fromRotationZ(-Cesium.Math.toRadians(headingDegrees));
  return Cesium.Matrix4.multiplyByMatrix3(ground, turn, new Cesium.Matrix4());
}

/** Hides what lies outside `clip`. Planes are in the model's own axes, turned back to east and north. */
export function clippingPlanes({ clip, position, headingDegrees }: SceneModel): Cesium.ClippingPlaneCollection | undefined {
  if (!clip) return undefined;
  const [west, south, east, north] = clip;
  const inverse = Cesium.Matrix4.inverseTransformation(
    Cesium.Transforms.eastNorthUpToFixedFrame(Cesium.Cartesian3.fromDegrees(...position)), new Cesium.Matrix4());
  const at = (lng: number, lat: number) =>
    Cesium.Matrix4.multiplyByPoint(inverse, Cesium.Cartesian3.fromDegrees(lng, lat), new Cesium.Cartesian3());
  const low = { x: at(west, position[1]).x, y: at(position[0], south).y };
  const high = { x: at(east, position[1]).x, y: at(position[0], north).y };
  const plane = (x: number, y: number, distance: number) => new Cesium.ClippingPlane(new Cesium.Cartesian3(x, y, 0), distance);
  return new Cesium.ClippingPlaneCollection({
    planes: [plane(1, 0, -low.x), plane(-1, 0, high.x), plane(0, 1, -low.y), plane(0, -1, high.y)],
    unionClippingRegions: true,
    modelMatrix: Cesium.Matrix4.fromRotation(Cesium.Matrix3.fromRotationZ(Cesium.Math.toRadians(headingDegrees))),
  });
}

interface Entry { want: SceneModel; model?: Cesium.Model; ready: boolean }

/** The detailed models of a reconstruction, with a fixed sun and shadows while any is shown. */
export class ModelLayer {
  private readonly entries = new Map<string, Entry>();
  private readonly shader = certaintyShader();
  private restoreLight: (() => void) | null = null;

  constructor(
    private readonly scene: Cesium.Scene,
    private readonly primitives: Cesium.PrimitiveCollection,
    private readonly onError: (pickId: string) => void,
  ) {}

  update(models: SceneModel[], showCertainty: boolean): void {
    this.shader.setUniform("u_known", showCertainty);
    const ids = new Set(models.map(({ id }) => id));
    for (const [id, entry] of this.entries) {
      if (ids.has(id)) continue;
      if (entry.model) this.primitives.remove(entry.model);
      this.entries.delete(id);
    }
    for (const want of models) {
      const entry = this.entries.get(want.id);
      if (!entry) {
        void this.load(want);
        continue;
      }
      const before = entry.want;
      entry.want = want;
      this.show(entry);
      if (entry.model && before.clip?.join() !== want.clip?.join()) this.clip(entry.model, want);
    }
    if (models.length > 0) this.light(models[0].position);
    else this.restore();
  }

  private async load(want: SceneModel): Promise<void> {
    const entry: Entry = { want, ready: false };
    this.entries.set(want.id, entry);
    const current = () => this.entries.get(want.id) === entry;
    try {
      const model = await Cesium.Model.fromGltfAsync({
        url: want.url,
        id: `model/${want.pickId}`,
        modelMatrix: placement(want),
        // The files are written with x to the right, so Cesium need not turn them.
        forwardAxis: Cesium.Axis.X,
        customShader: this.shader,
        clippingPlanes: clippingPlanes(want),
        splitDirection: SPLIT[want.side],
        shadows: Cesium.ShadowMode.ENABLED,
        ...(want.fill && {
          color: Cesium.Color.fromCssColorString(want.fill).withAlpha(want.opacity ?? 1),
          colorBlendMode: Cesium.ColorBlendMode.MIX,
          colorBlendAmount: 0.8,
        }),
      });
      if (!current()) {
        model.destroy();
        return;
      }
      entry.model = model;
      if (entry.want.clip?.join() !== want.clip?.join()) this.clip(model, entry.want);
      model.readyEvent.addEventListener(() => {
        entry.ready = true;
        this.show(entry);
      });
      model.errorEvent.addEventListener(() => {
        if (current()) this.onError(want.pickId);
      });
      this.primitives.add(model);
    } catch {
      if (current()) this.onError(want.pickId);
    }
  }

  /** Every named part has a node of its own in the file. */
  private show({ model, ready, want }: Entry): void {
    if (!model || !ready) return;
    const shown = new Set(want.parts);
    for (const id of want.allParts) {
      const node = model.getNode(id);
      if (node) node.show = shown.has(id);
    }
  }

  private clip(model: Cesium.Model, want: SceneModel): void {
    model.clippingPlanes = clippingPlanes(want)!;
  }

  private light(position: [number, number]): void {
    if (this.restoreLight) return;
    const { scene } = this;
    const { shadowMap } = scene;
    const before = {
      light: scene.light,
      enabled: shadowMap.enabled,
      soft: shadowMap.softShadows,
      darkness: shadowMap.darkness,
      distance: shadowMap.maximumDistance,
    };
    const frame = Cesium.Transforms.eastNorthUpToFixedFrame(Cesium.Cartesian3.fromDegrees(...position));
    const direction = Cesium.Matrix4.multiplyByPointAsVector(
      frame, new Cesium.Cartesian3(SUN.east, SUN.north, SUN.up), new Cesium.Cartesian3());
    scene.light = new Cesium.DirectionalLight({ direction, intensity: 2.4 });
    shadowMap.enabled = true;
    shadowMap.softShadows = true;
    shadowMap.darkness = 0.5;
    shadowMap.maximumDistance = 3_000;
    this.restoreLight = () => {
      scene.light = before.light;
      shadowMap.enabled = before.enabled;
      shadowMap.softShadows = before.soft;
      shadowMap.darkness = before.darkness;
      shadowMap.maximumDistance = before.distance;
    };
  }

  private restore(): void {
    this.restoreLight?.();
    this.restoreLight = null;
  }

  /** The models themselves go with the collection they were added to. */
  destroy(): void {
    this.entries.clear();
    this.shader.destroy();
    this.restore();
  }
}

/** `model/<model>/<part>` for a click on a model, if that is what was clicked. */
export function pickedModelPart(picked: unknown): string | undefined {
  const { id, detail } = (picked ?? {}) as { id?: unknown; detail?: { node?: { _name?: unknown; name?: unknown } } };
  const part = detail?.node?.name ?? detail?.node?._name;
  return typeof id === "string" && typeof part === "string" ? `${id}/${part}` : undefined;
}
