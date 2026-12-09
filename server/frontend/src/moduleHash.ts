import type { ModuleId } from "./types/priis";

/**
 * The selected module in the URL fragment, so a link can open a module.
 *
 *   #mod=spatial&map=16.00/18.46550/-66.11670&eri=pre_event_2022_cb2201a
 *
 * `mod` sits beside the Spatial map's own keys (spatial/imagery/viewHash.ts);
 * each side rewrites only its own keys and keeps the rest.
 */

export const MODULE_IDS: readonly ModuleId[] = [
  "command",
  "finance",
  "spatial",
  "anomaly",
  "graph",
  "query",
  "geo-sar",
];

// Map keys that only the Spatial module reads. A link copied from the map
// before `mod` existed carries these alone; it should still open the map.
const SPATIAL_KEYS = ["map", "eri"];

function isModuleId(value: string | null): value is ModuleId {
  return value !== null && (MODULE_IDS as readonly string[]).includes(value);
}

export function parseModuleHash(hash: string): ModuleId | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const mod = params.get("mod");
  if (isModuleId(mod)) return mod;
  if (mod === null && SPATIAL_KEYS.some((key) => params.has(key))) return "spatial";
  return null;
}

export function formatModuleHash(moduleId: ModuleId, currentHash = ""): string {
  // Other keys are kept byte for byte (not re-encoded through URLSearchParams),
  // so the map's "map=16.00/18.46550/-66.11670" stays readable in a shared link.
  const rest = currentHash
    .replace(/^#/, "")
    .split("&")
    .filter((part) => part !== "" && part.split("=")[0] !== "mod");
  return `#${[`mod=${moduleId}`, ...rest].join("&")}`;
}
