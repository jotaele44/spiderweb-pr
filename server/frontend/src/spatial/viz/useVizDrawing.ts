import { useCallback, useEffect, useEffectEvent, useState, type MutableRefObject } from "react";
import type { Feature, FeatureCollection } from "geojson";
import type * as maplibregl from "maplibre-gl";

export type DrawKind = "transect" | "extent";
type Position = [number, number];
type Extent = [number, number, number, number];

export const VIZ_DRAW_SOURCE = "spiderweb-viz-drawing";
const LAYERS = [`${VIZ_DRAW_SOURCE}-line`, `${VIZ_DRAW_SOURCE}-points`];
const COLOR = "#f97316";

/** 5 decimals is about 1 m, finer than a click can be. */
const text = (value: number) => String(Number(value.toFixed(5)));

export function transectText(points: Position[]): string {
  return points.map((p) => p.map(text).join(",")).join("; ");
}

export function extentText(extent: Extent): string {
  return extent.map(text).join(",");
}

/** The box between two opposite corners, whichever was clicked first. */
export function extentFromCorners(a: Position, b: Position): Extent {
  return [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
}

/** What the map shows for a transect or an extent: its vertices joined by a line. */
export function drawingCollection(kind: DrawKind, points: Position[]): FeatureCollection {
  let line = points;
  if (kind === "extent" && points.length === 2) {
    const [w, s, e, n] = extentFromCorners(points[0], points[1]);
    line = [[w, s], [e, s], [e, n], [w, n], [w, s]];
  }
  const features: Feature[] = points.map((coordinates) => ({
    type: "Feature",
    properties: {},
    geometry: { type: "Point", coordinates },
  }));
  if (line.length > 1) features.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: line } });
  return { type: "FeatureCollection", features };
}

function showOnMap(map: maplibregl.Map, data: FeatureCollection) {
  const source = map.getSource<maplibregl.GeoJSONSource>(VIZ_DRAW_SOURCE);
  if (source) {
    void source.setData(data);
    return;
  }
  map.addSource(VIZ_DRAW_SOURCE, { type: "geojson", data });
  map.addLayer({
    id: LAYERS[0],
    type: "line",
    source: VIZ_DRAW_SOURCE,
    paint: { "line-color": COLOR, "line-width": 2.5 },
  });
  map.addLayer({
    id: LAYERS[1],
    type: "circle",
    source: VIZ_DRAW_SOURCE,
    filter: ["==", ["geometry-type"], "Point"],
    paint: { "circle-radius": 5, "circle-color": COLOR, "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.5 },
  });
}

function removeFromMap(map: maplibregl.Map) {
  for (const id of LAYERS) if (map.getLayer(id)) map.removeLayer(id);
  if (map.getSource(VIZ_DRAW_SOURCE)) map.removeSource(VIZ_DRAW_SOURCE);
}

export interface VizDrawing {
  /** False in 3D mode, where there is no MapLibre map to draw on. */
  available: boolean;
  active: DrawKind | null;
  placed: number;
  start: (kind: DrawKind, onComplete: (points: [Position, Position]) => void) => void;
  cancel: () => void;
  /** Shows a finished transect or extent; null takes it off the map. */
  preview: (kind: DrawKind, points: Position[] | null) => void;
  currentView: () => Extent | null;
}

/**
 * Two clicks on the 2D map give a transect or an extent for the visualization panel.
 *
 * The click lock is shared with the other spatial tools. This hook sets it only while
 * drawing and releases it only then, so it never drops a lock another tool holds; the
 * caller switches the other tools off in `onStart`, and calls `cancel` when one starts.
 */
export function useVizDrawing(opts: {
  mapRef: MutableRefObject<maplibregl.Map | null>;
  mapReady: boolean;
  interactionLockRef: MutableRefObject<boolean>;
  onStart: () => void;
}): VizDrawing {
  const { mapRef, mapReady, interactionLockRef, onStart } = opts;
  const [session, setSession] = useState<{
    kind: DrawKind;
    points: Position[];
    onComplete: (points: [Position, Position]) => void;
  } | null>(null);
  const drawing = session !== null;

  const cancel = useCallback(() => setSession(null), []);

  const start: VizDrawing["start"] = (kind, onComplete) => {
    onStart();
    setSession({ kind, points: [], onComplete });
  };

  const preview = useCallback<VizDrawing["preview"]>((kind, points) => {
    const map = mapRef.current;
    if (!map || !mapReady) return;
    if (points) showOnMap(map, drawingCollection(kind, points));
    else removeFromMap(map);
  }, [mapRef, mapReady]);

  const onClick = useEffectEvent((event: maplibregl.MapMouseEvent) => {
    if (!session) return;
    const point: Position = [event.lngLat.lng, event.lngLat.lat];
    const [first] = session.points;
    if (!first) {
      setSession({ ...session, points: [point] });
      preview(session.kind, [point]);
      return;
    }
    // A repeated point has no length, and an extent needs both a width and a height.
    const flat = session.kind === "extent"
      ? text(first[0]) === text(point[0]) || text(first[1]) === text(point[1])
      : transectText([first]) === transectText([point]);
    if (flat) return;
    setSession(null);
    session.onComplete([first, point]);
  });

  useEffect(() => {
    const map = mapRef.current;
    if (!drawing || !map || !mapReady) return;
    interactionLockRef.current = true;
    const canvas = map.getCanvas();
    const cursor = canvas.style.cursor;
    canvas.style.cursor = "crosshair";
    const click = (event: maplibregl.MapMouseEvent) => onClick(event);
    const key = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSession(null);
    };
    map.on("click", click);
    window.addEventListener("keydown", key);
    return () => {
      interactionLockRef.current = false;
      canvas.style.cursor = cursor;
      map.off("click", click);
      window.removeEventListener("keydown", key);
    };
  }, [drawing, interactionLockRef, mapReady, mapRef]);

  const currentView = () => {
    const bounds = mapRef.current?.getBounds();
    if (!bounds) return null;
    const view: Extent = [bounds.getWest(), bounds.getSouth(), bounds.getEast(), bounds.getNorth()];
    return view[0] >= -180 && view[2] <= 180 && view[0] < view[2] && view[1] < view[3] ? view : null;
  };

  return {
    available: mapReady,
    active: session?.kind ?? null,
    placed: session?.points.length ?? 0,
    start,
    cancel,
    preview,
    currentView,
  };
}
