import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import type { PanelSide, PinProperties } from "./pinInfoModel";

/** One location the panel can show. Overlapping pins are several items. */
export interface PinItem {
  id: string;
  title?: string | null;
  layer?: string | null;
  properties: PinProperties;
}

/** `preview` on hover, `full` on click, null when closed. */
export type PinPanelMode = "preview" | "full" | null;

export interface PinPanelState<T extends PinItem = PinItem> {
  mode: PinPanelMode;
  items: readonly T[];
  index: number;
  side: PanelSide;
}

export interface PinPanel<T extends PinItem = PinItem> extends PinPanelState<T> {
  preview: (request: { items: readonly T[]; side?: PanelSide }) => void;
  release: () => void;
  hold: () => void;
  track: (x: number) => void;
  open: (request: { items: readonly T[]; side?: PanelSide; index?: number }) => void;
  expand: () => void;
  close: () => void;
  setIndex: (index: number) => void;
}

const CLOSED: PinPanelState<never> = { mode: null, items: [], index: 0, side: "right" };

/** True when both lists name the same pins in the same order. */
export function sameItems(a: readonly PinItem[], b: readonly PinItem[]): boolean {
  if (a.length !== b.length) return false;
  return a.every((item, i) => item.id === b[i].id);
}

/**
 * State of the pin information panel.
 *
 * - `preview(...)` on hover: opens at once (no delay), or swaps in the pins now
 *   under the pointer. Ignored while the full panel is open.
 * - `release()` when the pointer leaves the pin: the preview stays for
 *   `graceMs`, and that wait restarts while the pointer keeps moving towards
 *   the panel (`track(x)`), so the pointer can reach it and scroll it.
 * - `hold()` when the pointer is on the panel: it stays open.
 * - `open(...)` on click: the full panel, pinned until closed.
 *
 * Map events can arrive faster than React renders, so the current state is
 * kept in a ref that every action reads and writes, and rendered from there.
 */
export function usePinPanel<T extends PinItem = PinItem>({ graceMs = 450 }: { graceMs?: number } = {}): PinPanel<T> {
  const [state, setState] = useState<PinPanelState<T>>(CLOSED);
  const stateRef = useRef<PinPanelState<T>>(CLOSED);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastX = useRef<number | null>(null);

  const commit = useCallback((next: PinPanelState<T>) => {
    if (next === stateRef.current) return;
    stateRef.current = next;
    setState(next);
  }, []);

  const cancel = useCallback(() => {
    if (timer.current != null) clearTimeout(timer.current);
    timer.current = null;
  }, []);

  const arm = useCallback(() => {
    cancel();
    timer.current = setTimeout(() => {
      timer.current = null;
      if (stateRef.current.mode === "preview") commit(CLOSED);
    }, graceMs);
  }, [cancel, commit, graceMs]);

  const preview = useCallback(({ items, side = "right" }: { items: readonly T[]; side?: PanelSide }) => {
    const current = stateRef.current;
    if (current.mode === "full" || !items.length) return;
    cancel();
    if (current.mode === "preview" && sameItems(current.items, items)) return;
    commit({ mode: "preview", items, index: 0, side });
  }, [cancel, commit]);

  const release = useCallback(() => {
    if (stateRef.current.mode === "preview") arm();
  }, [arm]);

  const hold = cancel;

  const track = useCallback((x: number) => {
    const previous = lastX.current;
    lastX.current = x;
    const current = stateRef.current;
    if (current.mode !== "preview" || timer.current == null || previous == null) return;
    const towardsPanel = current.side === "left" ? x < previous : x > previous;
    if (towardsPanel) arm();
  }, [arm]);

  const open = useCallback(({ items, side = "right", index = 0 }: { items: readonly T[]; side?: PanelSide; index?: number }) => {
    if (!items.length) return;
    cancel();
    commit({ mode: "full", items, index: Math.min(Math.max(index, 0), items.length - 1), side });
  }, [cancel, commit]);

  const expand = useCallback(() => {
    cancel();
    const current = stateRef.current;
    if (current.mode) commit({ ...current, mode: "full" });
  }, [cancel, commit]);

  const close = useCallback(() => {
    cancel();
    commit(CLOSED);
  }, [cancel, commit]);

  const setIndex = useCallback((index: number) => {
    const current = stateRef.current;
    const count = current.items.length;
    if (!count) return;
    commit({ ...current, index: ((index % count) + count) % count });
  }, [commit]);

  useEffect(() => cancel, [cancel]);

  return useMemo(
    () => ({ ...state, preview, release, hold, track, open, expand, close, setIndex }),
    [state, preview, release, hold, track, open, expand, close, setIndex],
  );
}
