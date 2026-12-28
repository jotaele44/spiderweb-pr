import { describe, expect, it, vi } from "vitest";
import type * as maplibregl from "maplibre-gl";

import {
  BOOKMARK_STORAGE_KEY, decodeMapState, deleteBookmark, deleteBookmarkResult, encodeMapState,
  readBookmarkResult, readBookmarks, saveBookmark, saveBookmarkResult,
} from "./mapState";
import { ExtentHistory } from "./extentHistory";
import { googleMapsPointUrl, googleStreetViewUrl } from "./externalLinks";
import { drawPolygonCollection, formatArea, polygonFromVertices, polygonProblem, ringAreaM2 } from "./measure";
import { bboxGeometry, createGisClient, polygonQueryBody, queryBody } from "./gisApi";
import { buildPrintSidecar, metresPerPixel, plainTextAttribution, scaleBar, wrapPrintText } from "./printMap";
import { scaledOpacity, setSourceOpacity } from "./opacity";

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
  };
}

describe("map state (Salvar)", () => {
  const state = { center: [-66.5, 18.22] as [number, number], zoom: 8.5, bearing: 12, pitch: 30, layers: { municipios: 1, gazetteer_pr_domestic_names: 0.6 } };

  it("round-trips camera and layer opacities through the URL hash", () => {
    const hash = `#${encodeMapState(state)}`;
    expect(decodeMapState(hash)).toEqual(state);
  });

  it("rejects malformed or out-of-range hashes and drops bad layer entries", () => {
    expect(decodeMapState("#map=99/18/-66/0/0")).toBeNull();
    expect(decodeMapState("#map=8/18/-66")).toBeNull();
    expect(decodeMapState("")).toBeNull();
    expect(decodeMapState("#map=8/18/-66/0/0&layers=ok:0.5,Bad-Id:1,nope:7")?.layers).toEqual({ ok: 0.5 });
  });

  it("reports an absent capability without attempting persistence", () => {
    const unavailable = { bookmarks: [], available: false };
    expect(readBookmarkResult(null)).toEqual(unavailable);
    expect(saveBookmarkResult(null, "New", state)).toEqual(unavailable);
    expect(deleteBookmarkResult(null, "New")).toEqual(unavailable);
  });

  it("never overwrites unreadable or malformed bookmark data", () => {
    const store = memoryStorage();
    saveBookmark(store, "Existing", state);
    const prior = store.getItem(BOOKMARK_STORAGE_KEY);
    const blocked = {
      getItem: vi.fn(() => { throw new DOMException("denied", "SecurityError"); }),
      setItem: vi.fn(store.setItem),
    };
    expect(saveBookmarkResult(blocked, "New", state).available).toBe(false);
    expect(deleteBookmarkResult(blocked, "Existing").available).toBe(false);
    expect(blocked.setItem).not.toHaveBeenCalled();
    expect(store.getItem(BOOKMARK_STORAGE_KEY)).toBe(prior);

    const mixed = JSON.stringify([...readBookmarks(store), { name: "Malformed", state: null }]);
    store.setItem(BOOKMARK_STORAGE_KEY, mixed);
    expect(readBookmarkResult(store)).toMatchObject({ available: false, bookmarks: [{ name: "Existing" }] });
    expect(saveBookmarkResult(store, "New", state).available).toBe(false);
    expect(deleteBookmarkResult(store, "Existing").available).toBe(false);
    expect(store.getItem(BOOKMARK_STORAGE_KEY)).toBe(mixed);
  });

  it("returns actual existing bookmarks and marks failed writes unavailable", () => {
    const store = memoryStorage();
    saveBookmark(store, "Existing", state);
    const previous = readBookmarks(store);
    const blocked = {
      getItem: store.getItem,
      setItem: vi.fn(() => { throw new DOMException("quota", "QuotaExceededError"); }),
    };
    expect(saveBookmarkResult(blocked, "New", state)).toEqual({ bookmarks: previous, available: false });
    expect(deleteBookmarkResult(blocked, "Existing")).toEqual({ bookmarks: previous, available: false });
    expect(readBookmarks(store)).toEqual(previous);
    expect(saveBookmark(blocked, "New", state)).toEqual(previous);
    expect(deleteBookmark(blocked, "Existing")).toEqual(previous);
  });

  it("rejects coercible raw state fields and invalid bookmark metadata without cleanup", () => {
    const store = memoryStorage();
    const valid = { name: "Existing", savedAt: "2026-10-31T00:00:00Z", state };
    for (const invalid of [
      { ...valid, name: " " }, { ...valid, savedAt: "bad-date" },
      { ...valid, state: { ...state, bearing: null } },
      { ...valid, state: { ...state, layers: { municipios: "garbage" } } },
      { ...valid, state: { ...state, layers: { municipios: 2 } } },
      { ...valid, state: { ...state, layers: { "invalid-id": 1 } } },
      { ...valid, state: { ...state, center: [-66.5, 18.2, 4] } },
    ]) {
      const raw = JSON.stringify([valid, { ...invalid, name: invalid.name === " " ? " " : "Invalid" }]);
      store.setItem(BOOKMARK_STORAGE_KEY, raw);
      expect(readBookmarkResult(store)).toEqual({ available: false, bookmarks: [valid] });
      expect(saveBookmarkResult(store, "New", state).available).toBe(false);
      expect(deleteBookmarkResult(store, "Existing").available).toBe(false);
      expect(store.getItem(BOOKMARK_STORAGE_KEY)).toBe(raw);
    }
    const duplicate = JSON.stringify([valid, valid]);
    store.setItem(BOOKMARK_STORAGE_KEY, duplicate);
    expect(saveBookmarkResult(store, "New", state).available).toBe(false);
    expect(store.getItem(BOOKMARK_STORAGE_KEY)).toBe(duplicate);
  });

  it("refuses invalid incoming state without writing", () => {
    const store = memoryStorage();
    saveBookmark(store, "Existing", state);
    const prior = store.getItem(BOOKMARK_STORAGE_KEY);
    expect(saveBookmarkResult(store, "Invalid", { ...state, bearing: Number.NaN }).available).toBe(false);
    expect(store.getItem(BOOKMARK_STORAGE_KEY)).toBe(prior);
  });

  it("never reports a silent no-op write or delete as success", () => {
    const store = memoryStorage();
    saveBookmark(store, "Existing", state);
    const previous = readBookmarks(store);
    const silent = { getItem: store.getItem, setItem: vi.fn() };
    expect(saveBookmarkResult(silent, "New", state)).toEqual({ available: false, bookmarks: previous });
    expect(deleteBookmarkResult(silent, "Existing")).toEqual({ available: false, bookmarks: previous });
    expect(silent.setItem).toHaveBeenCalledTimes(2);
    expect(readBookmarks(store)).toEqual(previous);
  });

  it("does not attempt rollback on revoked readback or concurrent replacement", () => {
    const original = JSON.stringify([{ name: "Existing", savedAt: "2026-10-31T00:00:00Z", state }]);
    const concurrent = JSON.stringify([{ name: "Other", savedAt: "2026-10-31T00:00:00Z", state }]);
    let persisted = original;
    const raced = { getItem: () => persisted, setItem: vi.fn(() => { persisted = concurrent; }) };
    expect(saveBookmarkResult(raced, "New", state).available).toBe(false);
    expect(raced.setItem).toHaveBeenCalledTimes(1);
    expect(persisted).toBe(concurrent);
    const readbackRevoked = {
      getItem: vi.fn().mockReturnValueOnce(original).mockImplementation(() => { throw new Error("revoked"); }),
      setItem: vi.fn(),
    };
    expect(deleteBookmarkResult(readbackRevoked, "Existing").available).toBe(false);
    expect(readbackRevoked.setItem).toHaveBeenCalledTimes(1);
  });

  it("saves, replaces and deletes named bookmarks", () => {
    const storage = memoryStorage();
    saveBookmark(storage, "Arecibo", state, new Date("2026-10-31T00:00:00Z"));
    saveBookmark(storage, "Arecibo", { ...state, zoom: 10 });
    expect(readBookmarks(storage)).toHaveLength(1);
    expect(readBookmarks(storage)[0].state.zoom).toBe(10);
    expect(deleteBookmark(storage, "Arecibo")).toEqual([]);
    storage.setItem("spiderweb_gis_bookmarks", "{not json");
    expect(readBookmarks(storage)).toEqual([]);
  });
});

describe("extent history", () => {
  it("walks back and forward without re-recording the jumps", () => {
    const history = new ExtentHistory();
    const a = { center: [-66, 18] as [number, number], zoom: 8 };
    const b = { center: [-66.1, 18.1] as [number, number], zoom: 10 };
    const c = { center: [-66.2, 18.2] as [number, number], zoom: 12 };
    history.push(a);
    history.push(b);
    history.push(b);
    history.push(c);
    expect(history.back()).toEqual(b);
    history.push(b); // the moveend caused by back() is suppressed
    expect(history.back()).toEqual(a);
    expect(history.canBack).toBe(false);
    expect(history.forward()).toEqual(b);
    history.push(b);
    history.push({ center: [-65, 18] as [number, number], zoom: 9 }); // new branch drops c
    expect(history.canForward).toBe(false);
  });
});

describe("external hand-off", () => {
  it("builds lat,lon Google Maps URLs rounded to 6 decimals", () => {
    expect(googleMapsPointUrl(-66.71561234, 18.4723)).toBe("https://www.google.com/maps/search/?api=1&query=18.472300%2C-66.715612");
    expect(googleStreetViewUrl(-66.7156, 18.4723)).toContain("map_action=pano&viewpoint=18.472300%2C-66.715600");
    expect(() => googleMapsPointUrl(Number.NaN, 18)).toThrow();
  });
});

describe("area measurement", () => {
  it("matches a planar estimate for a small square near Puerto Rico", () => {
    const ring: [number, number][] = [[-66.1, 18.3], [-66.09, 18.3], [-66.09, 18.31], [-66.1, 18.31]];
    const k = (Math.PI / 180) * 6371008.8;
    const planar = 0.01 * k * (0.01 * k * Math.cos((18.305 * Math.PI) / 180));
    expect(ringAreaM2(ring)).toBeGreaterThan(planar * 0.995);
    expect(ringAreaM2(ring)).toBeLessThan(planar * 1.005);
    expect(ringAreaM2([...ring, ring[0]])).toBeCloseTo(ringAreaM2(ring), 6);
    expect(ringAreaM2(ring.slice(0, 2))).toBe(0);
  });

  it("closes drawn polygons and reports units", () => {
    expect(polygonFromVertices([[0, 0], [1, 0]])).toBeNull();
    const polygon = polygonFromVertices([[0, 0], [1, 0], [1, 1]]);
    expect(polygon?.geometry.coordinates[0]).toHaveLength(4);
    expect(drawPolygonCollection([[0, 0], [1, 0]]).features.map((f) => f.geometry.type)).toEqual(["Point", "Point", "LineString"]);
    expect(formatArea(2_500_000)).toMatch(/^2\.50 km²/);
    expect(formatArea(5000)).toMatch(/m² · 1\.24 acres$/);
  });
});

describe("gis api client", () => {
  const polygon = polygonFromVertices([[-66.2, 18.2], [-66.0, 18.2], [-66.0, 18.4]]);
  if (!polygon) throw new Error("fixture");

  it("sends gis-query/1.0 polygon bodies", () => {
    expect(polygonQueryBody(polygon, ["municipios"])).toEqual({
      contract_version: "gis-query/1.0",
      geometry: { type: "polygon", geojson: polygon.geometry },
      layers: ["municipios"],
    });
  });

  it("sends bbox and radius areas in the same contract", async () => {
    expect(queryBody({ type: "radius", lat: 18.2, lon: -66.5, radius_m: 1000 }, ["sites"])).toEqual({
      contract_version: "gis-query/1.0",
      geometry: { type: "radius", lat: 18.2, lon: -66.5, radius_m: 1000 },
      layers: ["sites"],
    });
    const fetchImpl = vi.fn((_url: RequestInfo | URL, _init?: RequestInit) =>
      Promise.resolve(new Response("a,b\n", { status: 200 })),
    );
    const client = createGisClient("http://api", fetchImpl);
    const bbox = bboxGeometry(-67, 18, -66, 18.5);
    expect(bbox).not.toBeNull();
    if (!bbox) return;
    await client.exportQuery(bbox, ["sites"], "csv");
    const [url, init] = fetchImpl.mock.calls[0];
    expect(url).toBe("http://api/gis/export");
    expect(JSON.parse(init?.body as string)).toEqual({
      contract_version: "gis-query/1.0",
      geometry: { type: "bbox", west: -67, south: 18, east: -66, north: 18.5 },
      layers: ["sites"],
      format: "csv",
    });
  });

  it("refuses views that are not one box in range", () => {
    expect(bboxGeometry(170, 10, 190, 20)).toBeNull(); // crosses the antimeridian
    expect(bboxGeometry(-200, 10, -170, 20)).toBeNull();
    expect(bboxGeometry(-66, 18, -67, 19)).toBeNull();
    expect(bboxGeometry(Number.NaN, 18, -66, 19)).toBeNull();
    expect(bboxGeometry(-67, -95, -66, 95)).toEqual({ type: "bbox", west: -67, south: -90, east: -66, north: 90 });
  });

  it("builds identify URLs and surfaces backend error details", async () => {
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(new Response(JSON.stringify({ hits: [], point: { lon: -66, lat: 18 } }), { status: 200 }))
      .mockResolvedValueOnce(new Response(JSON.stringify({ detail: "unknown layer(s): nope" }), { status: 400 }));
    const client = createGisClient("http://api", fetchImpl);
    await client.identify(-66, 18, ["municipios", "barrios"], 30);
    expect(fetchImpl.mock.calls[0][0]).toBe("http://api/gis/identify?lon=-66&lat=18&tol_m=30&layers=municipios%2Cbarrios");
    await expect(client.queryPolygon(polygon, ["nope"])).rejects.toThrow("HTTP 400: unknown layer(s): nope");
  });
});

describe("print sidecar and scale bar", () => {
  it("picks a round scale length that fits", () => {
    expect(metresPerPixel(0, 0)).toBeCloseTo(156543.03392, 3);
    const bar = scaleBar(18.2, 9, 120);
    expect(["10 km", "20 km", "5 km", "2 km"]).toContain(bar.label);
    expect(bar.px).toBeLessThanOrEqual(120);
  });

  it("reduces HTML attributions to plain text with no surviving markup", () => {
    expect(plainTextAttribution('<a href="https://www.openstreetmap.org/copyright">© OpenStreetMap</a> contributors')).toBe("© OpenStreetMap contributors");
    expect(plainTextAttribution("<scr<script>ipt>alert(1)</script>Terrain")).not.toMatch(/<|>/);
    expect(plainTextAttribution("<img src=x onerror=alert(1)>Tiles")).toBe("Tiles");
  });

  it("wraps extent, timestamp and long attribution tokens without text loss or overflow", () => {
    const measure = (s: string) => s.length;
    const text = "Extent W -67.0000 S 18.0000 E -65.0000 N 19.0000 https://example.test/very-long-attribution";
    const lines = wrapPrintText(text, 18, measure);
    expect(lines.every((line) => line.length <= 18)).toBe(true);
    expect(lines.join("").replace(/\s/g, "")).toBe(text.replace(/\s/g, ""));
    expect(wrapPrintText("", 18, measure)).toEqual([]);
  });

  it("records extent, layers and timestamp", () => {
    const sidecar = buildPrintSidecar({
      producerRepo: "spiderweb-pr", bbox: [-67, 17.9, -65.2, 18.6], center: [-66.1, 18.25], zoom: 8.456,
      bearing: 0, pitch: 0, layers: { municipios: 1 }, attribution: "© OpenStreetMap", now: new Date("2026-10-31T12:00:00Z"),
    });
    expect(sidecar).toMatchObject({ zoom: 8.46, generated_at: "2026-10-31T12:00:00.000Z", layers: [{ layer_id: "municipios", opacity: 1 }] });
  });
});

describe("layer opacity", () => {
  it("scales numeric and expression base opacities", () => {
    expect(scaledOpacity(0.08, 0.5)).toBeCloseTo(0.04);
    expect(scaledOpacity(undefined, 2)).toBe(1);
    expect(scaledOpacity(["get", "o"], 0.5)).toEqual(["*", ["get", "o"], 0.5]);
  });

  it("only touches style layers of the requested source and keeps the original base", () => {
    const paint = new Map<string, unknown>([["geo-municipios-fill", 0.08], ["geo-municipios-line", 0.9]]);
    const map = {
      getStyle: () => ({ layers: [
        { id: "geo-municipios-fill", type: "fill", source: "geo-municipios" },
        { id: "geo-municipios-line", type: "line", source: "geo-municipios" },
        { id: "osm", type: "raster", source: "osm" },
      ] }),
      getPaintProperty: (id: string) => paint.get(id),
      setPaintProperty: (id: string, _prop: string, value: unknown) => void paint.set(id, value),
    } as unknown as maplibregl.Map;
    expect(setSourceOpacity(map, "geo-municipios", 0.5)).toBe(2);
    expect(setSourceOpacity(map, "geo-municipios", 0.5)).toBe(2);
    expect(paint.get("geo-municipios-fill")).toBeCloseTo(0.04);
    expect(paint.get("geo-municipios-line")).toBeCloseTo(0.45);
  });
});

describe("drawn AOI admission", () => {
  const invalid: [number, number][][] = [
    [[0, 0], [1, 0], [1, 1], [1, 0]],
    [[0, 0], [1, 0], [2, 0]],
    [[0, 0], [2, 2], [0, 2], [2, 0]],
    [[0, 0], [3, 0], [1, 0], [1, 2]],
    [[0, 0], [3, 0], [3, 3], [1, 0], [0, 3]],
    [[-179, 0], [179, 0], [179, 1]],
  ];
  invalid.forEach((points, i) => it(`rejects invalid ring ${i}`, () => {
    expect(polygonProblem(points)).not.toBeNull();
    expect(polygonFromVertices(points)).toBeNull();
    expect(drawPolygonCollection(points).features.every(f => f.geometry.type !== "Polygon")).toBe(true);
  }));
  it("rejects the oversized ring and preserves valid concave rings", () => {
    const big: [number, number][] = Array.from({length: 1025}, (_, i) => [Math.cos(i), Math.sin(i)]);
    expect(polygonProblem(big)).toContain("1024");
    const concave: [number, number][] = [[0, 0], [2, 0], [2, 2], [1, 1], [0, 2]];
    expect(polygonProblem(concave)).toBeNull();
    const tiny: [number, number][] = [[-66,18],[-65.99999,18],[-65.99999,18.00001]];
    expect(polygonProblem(tiny)).toBeNull();
  });
});
