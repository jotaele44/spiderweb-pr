import { z } from "zod";
import { fetchWithTimeout } from "../../api/client";
import type { VizGltfScene } from "../runtime/SpatialRuntime";
import { absoluteUrl, type VizRenderResponse } from "./vizApi";

/** What the engine records in the glTF about where and how it is drawn (viz_engine/render_3d.py). */
const gltfSchema = z.looseObject({
  asset: z.looseObject({
    extras: z.looseObject({
      render_id: z.string(),
      vertical_datum: z.string(),
      vertical_exaggeration: z.number().positive(),
      placement: z.looseObject({
        transform: z.array(z.number()).length(16),
        geoid_offset: z.literal("not_applied"),
      }),
    }),
  }),
});

export interface VizScene extends VizGltfScene {
  renderId: string;
  snapshotId: string;
  verticalDatum: string;
  verticalExaggeration: number;
  failed: boolean;
  /** Codes of the validation errors. */
  failedCodes: string[];
}

export function failedCodesOf({ receipt }: VizRenderResponse): string[] {
  return [...new Set(receipt.validation.issues.filter((issue) => issue.severity === "error").map((issue) => issue.code))];
}

/** Load a rendered 3D scene, and refuse one that is not the render its receipt describes. */
export async function fetchVizScene(render: VizRenderResponse): Promise<VizScene> {
  const response = await fetchWithTimeout(absoluteUrl(render.artifact_url), {}, 60000);
  if (!response.ok) throw new Error(`the scene could not be loaded (${response.status})`);
  const parsed = gltfSchema.safeParse(await response.json());
  if (!parsed.success) throw new Error("the scene does not say where it belongs on the globe");
  const { extras } = parsed.data.asset;
  if (extras.render_id !== render.receipt.render_id) throw new Error("the scene does not match its receipt");
  return {
    gltf: parsed.data,
    transform: extras.placement.transform,
    renderId: extras.render_id,
    snapshotId: render.receipt.inputs.snapshot_id,
    verticalDatum: extras.vertical_datum,
    verticalExaggeration: extras.vertical_exaggeration,
    failed: render.status === "FAIL",
    failedCodes: failedCodesOf(render),
  };
}
