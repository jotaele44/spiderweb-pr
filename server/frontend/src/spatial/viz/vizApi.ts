import { z } from "zod";
import { operatorRequest } from "../../api/operatorAccess";
import { fetchWithTimeout } from "../../api/client";
import { API_BASE } from "../../config";
import { AccessPointsContractError, AccessPointsRequestError, getValidated } from "../accessPoints/accessPointsApi";

// Contract of the visualization engine API (server/backend/viz_api.py). The
// receipt schema lists only what this panel reads; the full receipt is
// schemas/viz_receipt_v1.schema.json.

export const VIEWS = ["xy", "section", "3d"] as const;
export type VizView = (typeof VIEWS)[number];
export const VIEW_TITLES: Record<VizView, string> = { xy: "Top-down map", section: "Cross-section", "3d": "3D scene" };

/** Formats asked for with every render, besides the SVG or glTF. The receipt lists those made. */
export const EXTRA_FORMATS: Record<VizView, string[]> = {
  xy: ["png", "geotiff", "terrain_geotiff"],
  section: ["png"],
  "3d": ["3dtiles"],
};
const FORMAT_TITLES: Record<string, string> = {
  png: "PNG image",
  geotiff: "GeoTIFF map",
  terrain_geotiff: "GeoTIFF terrain elevations",
  "3dtiles": "3D Tiles (zip)",
};
export const formatTitle = (format: string) => FORMAT_TITLES[format] ?? format;

export const EVIDENCE_CLASSES = ["observed", "modeled", "inferred", "unknown"] as const;

const snapshotSchema = z.looseObject({
  id: z.string(),
  snapshot_id: z.string(),
  version: z.string(),
  crs: z.string(),
  vertical_datum: z.string(),
  extent: z.tuple([z.number(), z.number(), z.number(), z.number()]),
  layers: z.array(z.object({ layer_id: z.string(), kind: z.string() })),
});

const snapshotsSchema = z.object({ snapshots: z.array(snapshotSchema) });

const issueSchema = z.looseObject({
  code: z.string(),
  severity: z.enum(["error", "warning"]),
  message: z.string(),
  feature_ids: z.array(z.string()),
});

export const receiptSchema = z.looseObject({
  schema: z.literal("viz_receipt/v1"),
  render_id: z.string(),
  view: z.enum(VIEWS),
  inputs: z.looseObject({ snapshot_id: z.string(), snapshot_version: z.string(), manifest_sha256: z.string() }),
  reference_frame: z.looseObject({ crs: z.string(), vertical_datum: z.string() }),
  evidence_counts: z.object({
    observed: z.number().int(),
    modeled: z.number().int(),
    inferred: z.number().int(),
    unknown: z.number().int(),
  }),
  observation_dates: z.array(z.string()),
  processing_steps: z.array(z.string()),
  validation: z.object({ status: z.enum(["PASS", "FAIL"]), issues: z.array(issueSchema) }),
  publication_ready: z.boolean(),
  output: z.looseObject({ file: z.string(), sha256: z.string(), bytes: z.number() }),
  outputs: z.array(z.looseObject({ format: z.string(), file: z.string() })).optional(),
  receipt_sha256: z.string(),
});

const renderResponseSchema = z.object({
  render_id: z.string(),
  status: z.enum(["PASS", "FAIL"]),
  publication_ready: z.boolean(),
  receipt: receiptSchema,
  artifact_url: z.string(),
  receipt_url: z.string(),
  export_url: z.string(),
});

export type VizSnapshot = z.infer<typeof snapshotSchema>;
export type VizReceipt = z.infer<typeof receiptSchema>;
export type VizIssue = z.infer<typeof issueSchema>;
export type VizRenderResponse = z.infer<typeof renderResponseSchema>;

export interface VizSceneConfig {
  layers?: string[];
  date?: string;
  vertical_exaggeration?: number;
  extent?: [number, number, number, number];
  transect?: [number, number][];
}

export interface VizRenderRequest {
  snapshot: string;
  view: VizView;
  config: VizSceneConfig;
  formats: string[];
}

export function vizBaseUrl(apiBase: string = API_BASE): string {
  return `${apiBase.replace(/\/$/, "")}/v1/viz`;
}

/** Server-relative URLs from the API are made absolute against the API base. */
export function absoluteUrl(path: string, apiBase: string = API_BASE): string {
  return `${apiBase.replace(/\/$/, "")}${path}`;
}

export function fetchVizSnapshots(): Promise<VizSnapshot[]> {
  return getValidated(`${vizBaseUrl()}/snapshots`, snapshotsSchema, "Visualization snapshots").then((r) => r.snapshots);
}

export async function postVizRender(request: VizRenderRequest): Promise<VizRenderResponse> {
  const url = `${vizBaseUrl()}/render`;
  const response = await fetchWithTimeout(
    url,
    operatorRequest(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(request) }),
    60000,
  );
  if (!response.ok) {
    let detail = "Visualization render request failed";
    try {
      const body: unknown = await response.json();
      const parsed = z.object({ detail: z.string() }).safeParse(body);
      if (parsed.success) detail = parsed.data.detail;
    } catch {
      // A non-JSON error body carries no detail; the status code still does.
    }
    throw new AccessPointsRequestError(response.status, detail);
  }
  const parsed = renderResponseSchema.safeParse(await response.json());
  if (!parsed.success) {
    const issues = parsed.error.issues
      .slice(0, 3)
      .map((issue) => `${issue.path.join(".") || "(root)"}: ${issue.message}`)
      .join("; ");
    throw new AccessPointsContractError("Visualization render", issues);
  }
  return parsed.data;
}

// ── Form → request ───────────────────────────────────────────────────────────

/** "lon,lat; lon,lat; …" → vertices, or a message saying what is wrong. */
export function parseTransect(text: string): { ok: true; points: [number, number][] } | { ok: false; message: string } {
  const parts = text
    .split(";")
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
  if (parts.length < 2) return { ok: false, message: "Enter at least two points as “lon,lat; lon,lat”." };
  const points: [number, number][] = [];
  for (const part of parts) {
    const pieces = part.split(",").map((piece) => Number(piece.trim()));
    if (pieces.length !== 2 || pieces.some((n) => !Number.isFinite(n))) {
      return { ok: false, message: `“${part}” is not a lon,lat pair.` };
    }
    const [lon, lat] = pieces as [number, number];
    if (Math.abs(lon) > 180 || Math.abs(lat) > 90) return { ok: false, message: `“${part}” is outside longitude/latitude range.` };
    points.push([lon, lat]);
  }
  return { ok: true, points };
}

/** "west,south,east,north" → extent, or a message. Empty text means "use the snapshot's". */
export function parseExtent(text: string): { ok: true; extent: [number, number, number, number] | null } | { ok: false; message: string } {
  if (text.trim() === "") return { ok: true, extent: null };
  const n = text.split(",").map((piece) => Number(piece.trim()));
  if (n.length !== 4 || n.some((v) => !Number.isFinite(v))) return { ok: false, message: "Extent is “west,south,east,north”." };
  const [w, s, e, nn] = n as [number, number, number, number];
  if (w >= e || s >= nn) return { ok: false, message: "Extent needs west < east and south < north." };
  return { ok: true, extent: [w, s, e, nn] };
}

export interface VizForm {
  snapshot: string;
  view: VizView;
  layers: string[];
  allLayers: string[];
  date: string;
  verticalExaggeration: string;
  extent: string;
  transect: string;
}

/** Builds the request; only fields the chosen view uses are sent. */
export function buildRequest(form: VizForm): { ok: true; request: VizRenderRequest } | { ok: false; message: string } {
  const config: VizSceneConfig = {};
  if (form.layers.length !== form.allLayers.length) config.layers = form.layers;
  if (form.date) config.date = form.date;
  if (form.view !== "xy") {
    const ve = Number(form.verticalExaggeration);
    if (!Number.isFinite(ve) || ve <= 0 || ve > 50) return { ok: false, message: "Vertical exaggeration must be between 1 and 50." };
    config.vertical_exaggeration = ve;
  }
  if (form.view === "xy") {
    const extent = parseExtent(form.extent);
    if (!extent.ok) return extent;
    if (extent.extent) config.extent = extent.extent;
  }
  if (form.view === "section") {
    const transect = parseTransect(form.transect);
    if (!transect.ok) return transect;
    config.transect = transect.points;
  }
  return { ok: true, request: { snapshot: form.snapshot, view: form.view, config, formats: EXTRA_FORMATS[form.view] } };
}

/** Layer names the engine understands, for the kinds a snapshot holds. */
export function layersForKinds(kinds: readonly string[]): string[] {
  const names = kinds.map((kind) => (kind === "raster_dem" ? "terrain" : kind));
  const order = ["terrain", "waterbody", "areas", "hydro_network", "wells", "connections"];
  return order.filter((name) => names.includes(name));
}
