/**
 * Saved map state ("Salvar"): camera + active layers + per-layer opacity,
 * serialised into the URL hash so a view can be shared or restored, plus named
 * bookmarks in localStorage. Pure apart from the Storage argument.
 *
 * Hash format: `#map=<zoom>/<lat>/<lon>/<bearing>/<pitch>&layers=<id>:<opacity>,...`
 */

export interface MapViewState {
  center: [number, number];
  zoom: number;
  bearing: number;
  pitch: number;
  /** Visible layer ids mapped to opacity factor in [0, 1]. */
  layers: Record<string, number>;
}

export interface MapBookmark {
  name: string;
  savedAt: string;
  state: MapViewState;
}

export const BOOKMARK_STORAGE_KEY = "spiderweb_gis_bookmarks";
const LAYER_ID = /^[a-z0-9_]+$/;

function finite(value: number, min: number, max: number): number | null {
  return Number.isFinite(value) && value >= min && value <= max ? value : null;
}

export function encodeMapState(state: MapViewState): string {
  const [lon, lat] = state.center;
  const camera = [
    state.zoom.toFixed(2),
    lat.toFixed(5),
    lon.toFixed(5),
    Math.round(state.bearing).toString(),
    Math.round(state.pitch).toString(),
  ].join("/");
  const layers = Object.entries(state.layers)
    .filter(([id]) => LAYER_ID.test(id))
    .map(([id, opacity]) => `${id}:${Math.round(Math.min(1, Math.max(0, opacity)) * 100) / 100}`)
    .join(",");
  return `map=${camera}&layers=${layers}`;
}

export function decodeMapState(hash: string): MapViewState | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const camera = params.get("map");
  if (!camera) return null;
  const parts = camera.split("/").map(Number);
  if (parts.length !== 5) return null;
  const zoom = finite(parts[0], 0, 24);
  const lat = finite(parts[1], -90, 90);
  const lon = finite(parts[2], -180, 180);
  const bearing = finite(parts[3], -360, 360);
  const pitch = finite(parts[4], 0, 85);
  if (zoom === null || lat === null || lon === null || bearing === null || pitch === null) return null;
  const layers: Record<string, number> = {};
  for (const entry of (params.get("layers") ?? "").split(",")) {
    if (!entry) continue;
    const [id, rawOpacity] = entry.split(":");
    const opacity = finite(Number(rawOpacity ?? "1"), 0, 1);
    if (LAYER_ID.test(id) && opacity !== null) layers[id] = opacity;
  }
  return { center: [lon, lat], zoom, bearing, pitch, layers };
}

export type BookmarkStorage = Pick<Storage, "getItem" | "setItem">;
export interface BookmarkResult {
  bookmarks: MapBookmark[];
  /** False means persistence is disabled, not that the store was empty. */
  available: boolean;
}

/** Accessing the property itself can throw or be absent in native/private views. */
export function resolveBookmarkStorage(): BookmarkStorage | null {
  try {
    return globalThis.localStorage ?? null;
  } catch {
    return null;
  }
}

function isBookmark(item: unknown): item is MapBookmark {
  try {
    return typeof item === "object" && item !== null &&
      typeof (item as MapBookmark).name === "string" &&
      decodeMapState(`#${encodeMapState((item as MapBookmark).state)}`) !== null;
  } catch {
    return false;
  }
}

/** Read failures are distinct from a successfully read empty store. */
export function readBookmarkResult(storage: Pick<Storage, "getItem"> | null | undefined): BookmarkResult {
  if (!storage) return { bookmarks: [], available: false };
  try {
    const raw: unknown = JSON.parse(storage.getItem(BOOKMARK_STORAGE_KEY) ?? "[]");
    if (!Array.isArray(raw)) return { bookmarks: [], available: false };
    const bookmarks = raw.filter(isBookmark);
    // Preserve readable entries, but never overwrite a partially malformed store.
    return { bookmarks, available: bookmarks.length === raw.length };
  } catch {
    return { bookmarks: [], available: false };
  }
}

export function readBookmarks(storage: Pick<Storage, "getItem"> | null | undefined): MapBookmark[] {
  return readBookmarkResult(storage).bookmarks;
}

function writeBookmarkResult(storage: BookmarkStorage, previous: BookmarkResult, next: MapBookmark[]): BookmarkResult {
  try {
    storage.setItem(BOOKMARK_STORAGE_KEY, JSON.stringify(next));
    return { bookmarks: next, available: true };
  } catch {
    // Do not present an unsuccessful write as a saved/deleted bookmark.
    return { bookmarks: previous.bookmarks, available: false };
  }
}

export function saveBookmarkResult(
  storage: BookmarkStorage | null | undefined,
  name: string,
  state: MapViewState,
  now: Date = new Date(),
): BookmarkResult {
  const previous = readBookmarkResult(storage);
  const trimmed = name.trim();
  if (!storage || !previous.available || !trimmed) return previous;
  const next = [
    ...previous.bookmarks.filter((bookmark) => bookmark.name !== trimmed),
    { name: trimmed, savedAt: now.toISOString(), state },
  ];
  return writeBookmarkResult(storage, previous, next);
}

/** Compatibility API for callers that only need the resulting bookmark list. */
export function saveBookmark(
  storage: BookmarkStorage | null | undefined,
  name: string,
  state: MapViewState,
  now: Date = new Date(),
): MapBookmark[] {
  return saveBookmarkResult(storage, name, state, now).bookmarks;
}

export function deleteBookmarkResult(storage: BookmarkStorage | null | undefined, name: string): BookmarkResult {
  const previous = readBookmarkResult(storage);
  if (!storage || !previous.available) return previous;
  const next = previous.bookmarks.filter((bookmark) => bookmark.name !== name);
  return writeBookmarkResult(storage, previous, next);
}

export function deleteBookmark(storage: BookmarkStorage | null | undefined, name: string): MapBookmark[] {
  return deleteBookmarkResult(storage, name).bookmarks;
}
