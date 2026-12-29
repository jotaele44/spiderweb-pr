/**
 * The 3D models bundled with the app. `python -m model_builder build` writes two
 * files for each into ./models: the .glb itself, and a summary that says where it
 * stands and how each of its parts is known. See docs/MODEL_BUILDER.md.
 */
export type PartCertainty = "measured" | "sourced" | "guessed";

export interface ModelPartInfo {
  id: string;
  name: string;
  certainty: PartCertainty;
  sources: string[];
  note?: string;
}

export interface ModelInfo {
  id: string;
  name: string;
  /** What the model depicts, and when. */
  shows: string;
  place: { lon: number; lat: number; heading: number; ground: number };
  /** [west, south, east, north]. */
  bounds: [number, number, number, number];
  /** Its lowest point, in metres from the model's own zero. */
  lowestM: number;
  sources: { id: string; title: string; url?: string }[];
  parts: ModelPartInfo[];
}

const summaries = import.meta.glob<ModelInfo>("./models/*.json", { eager: true, import: "default" });
const files = import.meta.glob<string>("./models/*.glb", { eager: true, query: "?url", import: "default" });

export const MODELS: ReadonlyMap<string, ModelInfo & { url: string }> = new Map(
  Object.entries(summaries).flatMap(([path, info]) => {
    const url = files[path.replace(/\.json$/, ".glb")];
    return url ? [[info.id, { ...info, url }] as const] : [];
  }),
);

/** Same order and colours as in the scene. */
export const PART_CERTAINTY: Record<PartCertainty, { label: string; color: string }> = {
  measured: { label: "measured by lidar", color: "#40a6d9" },
  sourced: { label: "from drawings, photos or publications", color: "#59bf73" },
  guessed: { label: "guessed", color: "#f2a626" },
};
