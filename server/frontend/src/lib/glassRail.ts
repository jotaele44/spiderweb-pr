import { useCallback, useEffect, useState } from "react";

/** Federation glass sidebar spec (thehub-pr docs/FEDERATION_GUI_STANDARD.md). */
export const RAIL_STORAGE_KEY = "fd-sidebar:spiderweb-pr";
export const OPACITY_DEFAULT = 0.72;
export const OPACITY_MIN = 0.35;
export const OPACITY_MAX = 1;
export const MOBILE_QUERY = "(max-width: 767.98px)";

const clamp = (value: number) => Math.min(OPACITY_MAX, Math.max(OPACITY_MIN, value));

function readOpacity(): number {
  try {
    const parsed = JSON.parse(localStorage.getItem(RAIL_STORAGE_KEY) ?? "{}") as { opacity?: unknown };
    return typeof parsed.opacity === "number" && Number.isFinite(parsed.opacity) ? clamp(parsed.opacity) : OPACITY_DEFAULT;
  } catch {
    return OPACITY_DEFAULT;
  }
}

/** Panel opacity, persisted as JSON under fd-sidebar:spiderweb-pr. The open or
 *  closed state keeps its existing key (priis_left_collapsed). */
export function useRailOpacity() {
  const [opacity, setOpacityState] = useState(readOpacity);
  const setOpacity = useCallback((value: number) => {
    const next = clamp(value);
    setOpacityState(next);
    try {
      localStorage.setItem(RAIL_STORAGE_KEY, JSON.stringify({ opacity: next }));
    } catch {
      /* storage unavailable: the choice lasts for this session only */
    }
  }, []);
  const reset = useCallback(() => setOpacity(OPACITY_DEFAULT), [setOpacity]);
  return { opacity, setOpacity, reset };
}

/** True below 768px. Without matchMedia (jsdom) the screen counts as wide. */
export function useIsMobile(): boolean {
  const query = () => (typeof window.matchMedia === "function" ? window.matchMedia(MOBILE_QUERY) : null);
  const [mobile, setMobile] = useState(() => query()?.matches ?? false);
  useEffect(() => {
    const list = query();
    if (!list) return;
    const onChange = () => setMobile(list.matches);
    list.addEventListener("change", onChange);
    return () => list.removeEventListener("change", onChange);
  }, []);
  return mobile;
}
