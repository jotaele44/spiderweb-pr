import { act, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type * as maplibregl from "maplibre-gl";
import type { GisClient } from "../spatial/gis/gisApi";
import { BOOKMARK_STORAGE_KEY, readBookmarks, saveBookmark } from "../spatial/gis/mapState";
import { GisViewerControls, useGisViewer, type GisViewerOptions } from "./GisViewerControls";

const view = { center: [-66.5, 18.2] as [number, number], zoom: 9, bearing: 0, pitch: 0, layers: {} };
function makeOptions(): GisViewerOptions {
  const map = {
    getCenter: () => ({ lng: view.center[0], lat: view.center[1] }),
    getZoom: () => view.zoom,
    getBearing: () => view.bearing,
    getPitch: () => view.pitch,
  } as unknown as maplibregl.Map;
  return {
    mapRef: { current: map },
    mapReady: false,
    client: { catalog: () => Promise.resolve({ layers: [] }) } as unknown as GisClient,
    producerRepo: "spiderweb-pr",
    homeView: { center: view.center, zoom: view.zoom },
    activeLayers: [],
    sourceIdFor: () => null,
    applyLayerVisibility: vi.fn(),
  };
}

function replaceGlobalStorage(descriptor: PropertyDescriptor | null, run: () => void) {
  const prior = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  try {
    if (descriptor) Object.defineProperty(globalThis, "localStorage", { configurable: true, ...descriptor });
    else Reflect.deleteProperty(globalThis, "localStorage");
    run();
  } finally {
    if (prior) Object.defineProperty(globalThis, "localStorage", prior);
    else Reflect.deleteProperty(globalThis, "localStorage");
  }
}

function Viewer({ options }: { options: GisViewerOptions }) {
  return <GisViewerControls {...useGisViewer(options)} />;
}

describe("canonical viewer bookmark capability", () => {
  it("renders the viewer even when the storage global is unavailable", async () => {
    const options = makeOptions();
    replaceGlobalStorage(null, () => {
      expect(globalThis.localStorage).toBeUndefined();
      const { result, unmount } = renderHook(() => useGisViewer(options));
      expect(result.current.bookmarks).toEqual([]);
      expect(result.current.bookmarksAvailable).toBe(false);
      expect(result.current.saveBookmark("New")).toBe(false);
      expect(() => result.current.deleteBookmark("New")).not.toThrow();
      unmount();
    });
    await act(() => Promise.resolve());
  });

  it("contains a throwing localStorage getter rather than crashing the viewer", async () => {
    const options = makeOptions();
    replaceGlobalStorage({ get() { throw new DOMException("unavailable", "SecurityError"); } }, () => {
      const { unmount } = render(<Viewer options={options} />);
      expect(screen.getByRole("status").textContent).toContain("Bookmark storage unavailable");
      expect(screen.getByRole<HTMLButtonElement>("button", { name: "Save bookmark" }).disabled).toBe(true);
      expect(screen.getByRole<HTMLButtonElement>("button", { name: "Save view to URL" }).disabled).toBe(false);
      unmount();
    });
    await act(() => Promise.resolve());
  });

  it("obeys explicit null without reading or writing ambient storage", async () => {
    const options = { ...makeOptions(), bookmarkStorage: null };
    const getter = vi.fn(() => { throw new Error("ambient storage accessed"); });
    replaceGlobalStorage({ get: getter }, () => {
      const { result, unmount } = renderHook(() => useGisViewer(options));
      expect(result.current.bookmarksAvailable).toBe(false);
      expect(result.current.saveBookmark("New")).toBe(false);
      result.current.deleteBookmark("Existing");
      expect(getter).not.toHaveBeenCalled();
      unmount();
    });
    await act(() => Promise.resolve());
  });

  it("retains readable bookmarks, the unsaved name, and disables mutation on write failure", async () => {
    const data = new Map<string, string>();
    const storage = { getItem: (key: string) => data.get(key) ?? null, setItem: (key: string, value: string) => void data.set(key, value) };
    saveBookmark(storage, "Existing", view);
    const blocked = { getItem: storage.getItem, setItem: vi.fn(() => { throw new Error("quota"); }) };
    const options = { ...makeOptions(), bookmarkStorage: blocked };
    render(<Viewer options={options} />);
    await act(() => Promise.resolve());
    const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Bookmark name" });
    fireEvent.change(input, { target: { value: "Unsaved" } });
    fireEvent.click(screen.getByRole("button", { name: "Save bookmark" }));
    expect(screen.getByRole("status").textContent).toContain("Bookmark storage unavailable");
    expect(input.value).toBe("Unsaved");
    expect(input.disabled).toBe(true);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Delete bookmark Existing" }).disabled).toBe(true);
    expect(readBookmarks(storage).map((b) => b.name)).toEqual(["Existing"]);
    expect(blocked.setItem).toHaveBeenCalledTimes(1);
    expect(data.get(BOOKMARK_STORAGE_KEY)).toContain("Existing");
  });

  it("keeps the unsaved name visible after a silent storage no-op", async () => {
    const value = JSON.stringify([{ name: "Existing", savedAt: "2026-10-31T00:00:00Z", state: view }]);
    const storage = { getItem: () => value, setItem: vi.fn() };
    render(<Viewer options={{ ...makeOptions(), bookmarkStorage: storage }} />);
    await act(() => Promise.resolve());
    const input = screen.getByRole<HTMLInputElement>("textbox", { name: "Bookmark name" });
    fireEvent.change(input, { target: { value: "Unsaved" } });
    fireEvent.click(screen.getByRole("button", { name: "Save bookmark" }));
    expect(screen.getByRole("status").textContent).toContain("Bookmark storage unavailable");
    expect(input.value).toBe("Unsaved");
    expect(input.disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Unsaved" })).toBeNull();
    expect(storage.setItem).toHaveBeenCalledTimes(1);
  });

  it("drops access to a prior store when the host revokes the capability", async () => {
    const data = new Map<string, string>();
    const storage = { getItem: (key: string) => data.get(key) ?? null, setItem: vi.fn((key: string, value: string) => void data.set(key, value)) };
    saveBookmark(storage, "Existing", view);
    const options = makeOptions();
    const { result, rerender } = renderHook<ReturnType<typeof useGisViewer>, Pick<GisViewerOptions, "bookmarkStorage">>(({ bookmarkStorage }) =>
      useGisViewer({ ...options, bookmarkStorage }), { initialProps: { bookmarkStorage: storage } });
    await act(() => Promise.resolve());
    expect(result.current.bookmarks.map((b) => b.name)).toEqual(["Existing"]);
    rerender({ bookmarkStorage: null });
    expect(result.current.bookmarksAvailable).toBe(false);
    expect(result.current.bookmarks).toEqual([]);
    expect(result.current.saveBookmark("New")).toBe(false);
    expect(storage.setItem).toHaveBeenCalledTimes(1);
  });
});

describe("whole catalog view restore", () => {
  function readyOptions(hash: string) {
    window.history.replaceState(null, "", hash || "/");
    const options = makeOptions();
    const map = options.mapRef.current!;
    Object.assign(map, {
      addControl: vi.fn(), removeControl: vi.fn(), on: vi.fn(), off: vi.fn(),
      jumpTo: vi.fn(), getSource: vi.fn(() => null), getStyle: vi.fn(() => ({ sources: {}, layers: [] })),
      isMoving: () => false,
    });
    return { ...options, mapReady: true, activeLayers: ["municipios"], bookmarkStorage: null };
  }

  it("restores an explicitly empty layer list, not the default currently active layer", async () => {
    const options = readyOptions("#map=9/18.2/-66.5/0/0&layers=");
    const { unmount } = renderHook(() => useGisViewer(options));
    await act(() => Promise.resolve());
    expect(options.applyLayerVisibility).toHaveBeenCalledWith({});
    expect(options.mapRef.current!.jumpTo).toHaveBeenCalledWith({center: [-66.5, 18.2], zoom: 9, bearing: 0, pitch: 0});
    unmount(); window.history.replaceState(null, "", "/");
  });

  it.each(["#map=9/18.2/-66.5/0/0", "#map=9/18.2/-66.5/0/0&layers=barrios:bad", "#map=9/18.2/-66.5/0/0&layers=barrios:0.3,barrios:0.8"])(
    "does not clear current catalog visibility for legacy or malformed links: %s", async (hash) => {
      const options = readyOptions(hash);
      const { unmount } = renderHook(() => useGisViewer(options));
      await act(() => Promise.resolve());
      expect(options.applyLayerVisibility).not.toHaveBeenCalled();
      unmount(); window.history.replaceState(null, "", "/");
    },
  );

  it("freezes the original link across a different controller's later hash write", async () => {
    const options = readyOptions("#map=11/18.2/-66.5/25/30&layers=barrios:0.35");
    const { rerender, unmount } = renderHook(({ready}) => useGisViewer({...options,mapReady:ready}), {initialProps:{ready:false}});
    window.history.replaceState(null, "", "#map=8/18/-66/0/0&layers=municipios:1");
    rerender({ready:true});
    await act(() => Promise.resolve());
    expect(options.applyLayerVisibility).toHaveBeenCalledWith({barrios:true});
    expect(options.mapRef.current!.jumpTo).toHaveBeenCalledWith({center:[-66.5,18.2],zoom:11,bearing:25,pitch:30});
    unmount(); window.history.replaceState(null, "", "/");
  });

  it("replaces old opacity and refuses a print without an actual rendered catalog source", async () => {
    const options = readyOptions("");
    const {result, unmount} = renderHook(() => useGisViewer(options));
    await act(() => Promise.resolve());
    act(() => result.current.setLayerOpacity("municipios", .2));
    act(() => result.current.restoreBookmark({name:"empty",savedAt:"2026-12-28T00:00:00Z",state:view}));
    expect(options.applyLayerVisibility).toHaveBeenCalledWith({});
    expect(result.current.layerOpacity.municipios).toBe(1);
    act(() => result.current.print());
    expect(result.current.printError).toContain("municipios");
    unmount(); window.history.replaceState(null, "", "/");
  });
});
