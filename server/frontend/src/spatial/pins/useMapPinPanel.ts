// The pin information panel on the Spatial map: hover a site marker or a point
// of a catalog layer for the preview, click it for the full panel. The panel
// core (components/pin-info) is shared with the other federation apps; this
// file is the Spatial module's wiring to it.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type * as maplibregl from "maplibre-gl";

import {
  PIN_PANEL_WIDTHS,
  bindPinHover,
  choosePanelSide,
  featuresAt,
  featuresToItems,
  mapSize,
  pinPanelWidth,
  renderedPinPoints,
  sameItems,
  usePinPanel,
} from "../../components/pin-info";
import type {
  PanelSide,
  PinInfoPanelProps,
  PinItem,
  PinPanelMode,
  PinRecordOptions,
  ScreenPoint,
} from "../../components/pin-info";
import type { Selection } from "../../types/priis";
import type { ViewInsets } from "../runtime/SpatialRuntime";

/** Space between the panel and whatever it stays clear of (PinInfoPanel's `gap`). */
const PANEL_GAP_PX = 12;
/** At this width and below pinInfo.css makes the panel a bottom sheet... */
const SHEET_MAX_WIDTH_PX = 640;
/** ...up to this share of the map's height, this far above its bottom inset. */
const SHEET_SHARE = 0.6;
const SHEET_GAP_PX = 8;

export interface MapPinItem extends PinItem {
  /** What the workbench selects when this item is opened. */
  selection?: Selection;
  recordOptions?: PinRecordOptions;
}

/** A DOM marker (maplibregl.Marker element) the panel describes. */
export interface MarkerPin {
  item: MapPinItem;
  lngLat: [number, number];
  /** Half the marker's width: the pointer is on it within this distance. */
  radius: number;
}

/** A rendered point layer (MapLibre layer id) whose features get the panel. */
export interface PinLayer {
  id: string;
  title: string;
}

interface FrameSize {
  width: number;
  height: number;
}

interface Clearance {
  top: number;
  bottom: number;
}

interface Point {
  x: number;
  y: number;
}

/**
 * `insets` plus what the open full panel covers, so a camera move centres on
 * the part of the map still visible beside it. A preview is transient and
 * covers nothing.
 */
export function panelCoverage(insets: ViewInsets, frame: FrameSize, mode: PinPanelMode, side: PanelSide): ViewInsets {
  if (mode !== "full" || frame.width <= 0) return insets;
  if (frame.width <= SHEET_MAX_WIDTH_PX) {
    return { ...insets, bottom: insets.bottom + SHEET_GAP_PX + Math.round(frame.height * SHEET_SHARE) };
  }
  const width = Math.min(PIN_PANEL_WIDTHS.full, frame.width - insets.left - insets.right - PANEL_GAP_PX * 2);
  if (width <= 0) return insets;
  return { ...insets, [side]: insets[side] + width + PANEL_GAP_PX * 2 };
}

/**
 * Height of the map controls in the corners on `side`: zoom buttons and the
 * cursor readout above, scale bar and attribution below. The panel sits
 * between them rather than over them. Corners are positioned at the insets
 * (overlay-shell.css), so their own height is the clearance.
 */
function controlClearance(frame: HTMLElement | null, side: PanelSide, insetTop: number): Clearance {
  if (!frame) return { top: 0, bottom: 0 };
  const corner = (edge: "top" | "bottom") =>
    frame.querySelector<HTMLElement>(`.maplibregl-ctrl-${edge}-${side}`)?.offsetHeight ?? 0;
  let top = corner("top");
  const readout = side === "left" ? frame.querySelector<HTMLElement>(".map-readout") : null;
  if (readout) top = Math.max(top, readout.offsetTop + readout.offsetHeight - insetTop);
  return { top: Math.max(0, top), bottom: corner("bottom") };
}

function project(map: maplibregl.Map, lngLat: [number, number]): Point | null {
  try {
    const at = map.project(lngLat);
    return Number.isFinite(at.x) && Number.isFinite(at.y) ? at : null;
  } catch {
    return null;
  }
}

/** Pointer position in the map's own box, as MapLibre events report it. */
function pointerIn(map: maplibregl.Map, event: MouseEvent): Point {
  const box = map.getContainer().getBoundingClientRect();
  return { x: event.clientX - box.left, y: event.clientY - box.top };
}

const recordOptionsOf = (item: MapPinItem) => item.recordOptions;

export interface MapPinPanel {
  /** The map's own box; the panel is positioned in it. */
  frameRef: React.RefObject<HTMLDivElement | null>;
  /** Wire a DOM marker to the panel. Returns the unwiring. */
  bindMarker: (element: HTMLElement, pin: MarkerPin) => () => void;
  /** Props for <PinInfoPanel>, or null while the panel cannot show. */
  panelProps: PinInfoPanelProps<MapPinItem> | null;
  /** `insets` plus what the open full panel covers, for camera moves. */
  cameraInsets: ViewInsets;
}

/**
 * Hover a pin: the preview opens at once on the side of the map with fewer
 * pins, listing every pin under the pointer. Click: the full panel, and the
 * clicked item is selected in the workbench as before. Nothing is previewed
 * while a spatial tool holds the map (`lockedRef`).
 */
export function useMapPinPanel({
  mapRef,
  ready,
  enabled,
  view,
  insets,
  pinLayers,
  onSelect,
  lockedRef,
}: {
  mapRef: { readonly current: maplibregl.Map | null };
  /** The 2D map is up; its pins can be bound. */
  ready: boolean;
  /** The map is on screen. */
  enabled: boolean;
  /** How the map is shown; the panel closes when this changes. */
  view: string;
  /** Map edges covered by chrome. */
  insets: ViewInsets;
  /** Catalog point layers switched on. */
  pinLayers: readonly PinLayer[];
  onSelect: (selection: Selection) => void;
  lockedRef: { readonly current: boolean };
}): MapPinPanel {
  const panel = usePinPanel<MapPinItem>();
  const { preview, release, hold, track, open, expand, close, setIndex } = panel;
  const frameRef = useRef<HTMLDivElement>(null);
  const markers = useRef(new Map<HTMLElement, MarkerPin>());
  const hovered = useRef<MarkerPin | null>(null);
  const [frame, setFrame] = useState<FrameSize>({ width: 0, height: 0 });
  const [clearance, setClearance] = useState<Clearance>({ top: 0, bottom: 0 });

  // Map and marker handlers are bound once and read the latest render here.
  const latest = useRef({ panel, insets, pinLayers, enabled, onSelect });
  useLayoutEffect(() => {
    latest.current = { panel, insets, pinLayers, enabled, onSelect };
  });

  // Everything under the pointer: the hovered marker first, then any marker it
  // overlaps (topmost first: later markers draw above earlier ones), then the
  // catalog points underneath.
  const itemsAt = useCallback((map: maplibregl.Map, point: Point, first: MarkerPin | null): MapPinItem[] => {
    const pins: MarkerPin[] = first ? [first] : [];
    for (const pin of [...markers.current.values()].reverse()) {
      if (pin === first) continue;
      const at = project(map, pin.lngLat);
      if (at && Math.hypot(at.x - point.x, at.y - point.y) <= pin.radius + 1) pins.push(pin);
    }
    const layers = latest.current.pinLayers;
    const features = featuresAt(map, point, layers.map((layer) => layer.id));
    const layerLabels = Object.fromEntries(layers.map((layer) => [layer.id, layer.title]));
    return [...pins.map((pin) => pin.item), ...featuresToItems(features, { layerLabels })];
  }, []);

  // The quieter side for a panel in `mode`, or the other one where the panel
  // would cover the pin under the pointer. Unless it had to move aside like
  // that, a click keeps the preview's side (`keep`), so the panel does not
  // jump between hover and click.
  const sideAt = useCallback(
    (map: maplibregl.Map, pointerX: number, mode: "preview" | "full", keep: PanelSide | null = null): PanelSide => {
      const points: ScreenPoint[] = [];
      for (const pin of markers.current.values()) {
        const at = project(map, pin.lngLat);
        if (at) points.push(at);
      }
      points.push(...renderedPinPoints(map, latest.current.pinLayers.map((layer) => layer.id)));
      const { insets } = latest.current;
      const frame = { points, ...mapSize(map), insets, pointerX };
      const quieter = choosePanelSide(frame);
      const panelWidth = pinPanelWidth({ width: frame.width, insets, gap: PANEL_GAP_PX, mode });
      const clear = choosePanelSide({ ...frame, panelWidth, gap: PANEL_GAP_PX });
      return clear !== quieter ? clear : (keep ?? clear);
    },
    [],
  );

  const previewAt = useCallback((map: maplibregl.Map, point: Point, first: MarkerPin | null) => {
    if (!latest.current.enabled || lockedRef.current) return;
    const items = itemsAt(map, point, first);
    if (items.length) preview({ items, side: sideAt(map, point.x, "preview") });
  }, [itemsAt, lockedRef, preview, sideAt]);

  // A click opens what the preview shows, at the item it was stepped to.
  const openAt = useCallback((map: maplibregl.Map, point: Point, first: MarkerPin | null) => {
    const { panel: current, enabled: showing, onSelect: select } = latest.current;
    let selection = first?.item.selection;
    if (showing) {
      const items = itemsAt(map, point, first);
      if (items.length) {
        const same = current.mode != null && sameItems(current.items, items);
        const index = same ? Math.min(current.index, items.length - 1) : 0;
        open({ items, index, side: sideAt(map, point.x, "full", same ? current.side : null) });
        selection = items[index].selection ?? selection;
      }
    }
    if (selection) select(selection);
  }, [itemsAt, open, sideAt]);

  const bindMarker = useCallback((element: HTMLElement, pin: MarkerPin) => {
    markers.current.set(element, pin);
    const enter = (event: MouseEvent) => {
      hovered.current = pin;
      const map = mapRef.current;
      if (map) previewAt(map, pointerIn(map, event), pin);
    };
    const leave = () => {
      if (hovered.current === pin) hovered.current = null;
      release();
    };
    const click = (event: MouseEvent) => {
      const map = mapRef.current;
      if (!map || lockedRef.current) return;
      // A key press on the focused marker has no pointer position; use the marker's.
      const point = (event.detail === 0 ? project(map, pin.lngLat) : null) ?? pointerIn(map, event);
      openAt(map, point, pin);
    };
    element.addEventListener("mouseenter", enter);
    element.addEventListener("mouseleave", leave);
    element.addEventListener("click", click);
    return () => {
      element.removeEventListener("mouseenter", enter);
      element.removeEventListener("mouseleave", leave);
      element.removeEventListener("click", click);
      markers.current.delete(element);
      // A removed marker never reports the pointer leaving it.
      if (hovered.current === pin) {
        hovered.current = null;
        release();
      }
    };
  }, [lockedRef, mapRef, openAt, previewAt, release]);

  // Catalog point layers, plus the pointer tracking every preview relies on.
  // Over a marker the marker speaks for the point (its preview already lists
  // the catalog points underneath), so the layer stays quiet.
  const layerKey = pinLayers.map((layer) => layer.id).join("\n");
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !ready) return;
    const ids = layerKey ? layerKey.split("\n") : [];
    let pointer = false;
    const showPointer = (on: boolean) => {
      if (on === pointer) return;
      pointer = on;
      try {
        map.getCanvas().style.cursor = on ? "pointer" : "";
      } catch { /* no canvas yet */ }
    };
    const unbind = bindPinHover(map, {
      layers: ids,
      isLocked: () => lockedRef.current || hovered.current != null || !latest.current.enabled,
      onHover: ({ point }) => {
        showPointer(true);
        previewAt(map, point, null);
      },
      onLeave: () => {
        showPointer(false);
        release();
      },
      onMove: (event) => track(event.point.x),
    });
    const click = (event: maplibregl.MapMouseEvent) => {
      if (!ids.length || lockedRef.current || hovered.current) return;
      if (featuresAt(map, event.point, ids).length) openAt(map, event.point, null);
    };
    map.on("click", click);
    return () => {
      unbind();
      map.off("click", click);
      showPointer(false);
    };
  }, [layerKey, lockedRef, mapRef, openAt, previewAt, ready, release, track]);

  // Hidden map, 3D scene, or another module over the map: start closed.
  useEffect(() => {
    close();
  }, [enabled, view, close]);

  useLayoutEffect(() => {
    const element = frameRef.current;
    if (!element) return;
    const box = element;
    function measure() {
      const next = { width: box.clientWidth, height: box.clientHeight };
      setFrame((current) => (current.width === next.width && current.height === next.height ? current : next));
    }
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    return () => observer.disconnect();
  }, []);

  const showing = panel.mode != null;
  useLayoutEffect(() => {
    if (!showing) return;
    function measure() {
      const next = controlClearance(frameRef.current, panel.side, insets.top);
      setClearance((current) => (current.top === next.top && current.bottom === next.bottom ? current : next));
    }
    measure();
  }, [showing, panel.side, insets.top, insets.bottom]);

  const cameraInsets = useMemo(
    () => panelCoverage(insets, frame, panel.mode, panel.side),
    [insets, frame, panel.mode, panel.side],
  );

  const onIndexChange = useCallback((index: number) => {
    const { panel: current, onSelect: select } = latest.current;
    setIndex(index);
    const count = current.items.length;
    if (current.mode !== "full" || !count) return;
    const selection = current.items[((index % count) + count) % count].selection;
    if (selection) select(selection);
  }, [setIndex]);

  const onExpand = useCallback(() => {
    const { panel: current, onSelect: select } = latest.current;
    const selection = current.mode ? current.items[current.index].selection : undefined;
    expand();
    if (selection) select(selection);
  }, [expand]);

  const panelProps = useMemo<PinInfoPanelProps<MapPinItem> | null>(() => {
    if (!enabled) return null;
    return {
      mode: panel.mode,
      items: panel.items,
      index: panel.index,
      side: panel.side,
      insets: { ...insets, top: insets.top + clearance.top, bottom: insets.bottom + clearance.bottom },
      gap: PANEL_GAP_PX,
      recordOptions: recordOptionsOf,
      onIndexChange,
      onClose: close,
      onExpand,
      onPointerEnter: hold,
      onPointerLeave: release,
    };
  }, [enabled, panel.mode, panel.items, panel.index, panel.side, insets, clearance, onIndexChange, close, onExpand, hold, release]);

  return { frameRef, bindMarker, panelProps, cameraInsets };
}
