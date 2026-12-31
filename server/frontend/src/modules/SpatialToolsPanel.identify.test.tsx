import { act, renderHook } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type * as maplibregl from "maplibre-gl";

import { backendQueryLayers, createGisClient, type GisCatalog, type GisCatalogLayer, type GisClient, type IdentifyResponse } from "../spatial/gis/gisApi";
import { useSpatialTools } from "./SpatialToolsPanel";

function response(layerId: string, featureId: string): IdentifyResponse {
  return {
    point: { lon: -66, lat: 18 },
    tolerance_m: 25,
    evidence_state: "COMPUTED",
    location: {},
    hits: [{ layer_id: layerId, feature_id: featureId, distance_m: 0, properties: {}, anchor: null, bbox: null }],
  };
}

/** A promise the test settles by hand, so two requests can answer out of order. */
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => {
    resolve = done;
  });
  return { promise, resolve };
}

/** Answers a pending request and lets the hook react to it. */
async function settle<T>(pending: { promise: Promise<T>; resolve: (value: T) => void }, value: T): Promise<void> {
  await act(async () => {
    pending.resolve(value);
    await pending.promise;
  });
}

/** The hook in identify mode on a map that only records its click handler. */
function harness(initialLayers: string[]) {
  let onClick: ((event: { lngLat: { lng: number; lat: number } }) => void) | undefined;
  const map = {
    isStyleLoaded: () => true,
    getSource: () => undefined,
    getLayer: () => undefined,
    addSource: vi.fn(),
    addLayer: vi.fn(),
    on: vi.fn((name: string, handler: typeof onClick) => {
      if (name === "click") onClick = handler;
    }),
    off: vi.fn(),
  } as unknown as maplibregl.Map;
  const identify = vi.fn<GisClient["identify"]>();
  let activeLayers = initialLayers;
  const options = {
    mapRef: { current: map },
    mapReady: true,
    targets: {},
    interactionLockRef: { current: false },
    gis: { client: { identify } as unknown as GisClient, activeLayers: () => activeLayers, exportable: () => false },
  };
  const hook = renderHook(() => useSpatialTools(options));
  act(() => hook.result.current.setMode("identify"));
  return {
    identify,
    state: () => hook.result.current.identifyState,
    clearAll: () => act(() => hook.result.current.clearAll()),
    click: () => act(() => onClick?.({ lngLat: { lng: -66, lat: 18 } })),
    switchLayers: (next: string[]) => {
      activeLayers = next;
      hook.rerender();
    },
  };
}

describe("identify scope and freshness", () => {
  it("asks nothing when no layer is switched on, in the tool and in the client", async () => {
    const tools = harness([]);
    tools.click();
    expect(tools.identify).not.toHaveBeenCalled();
    expect(tools.state()).toEqual({ status: "error", message: "Switch on at least one catalog layer to identify." });

    const fetchImpl = vi.fn();
    await expect(createGisClient("", fetchImpl).identify(-66, 18, [])).rejects.toThrow("at least one catalog layer");
    expect(fetchImpl).not.toHaveBeenCalled();
  });

  it("keeps the newest click's answer when an older one arrives late", async () => {
    const tools = harness(["barrios"]);
    const older = deferred<IdentifyResponse>();
    const newer = deferred<IdentifyResponse>();
    tools.identify.mockReturnValueOnce(older.promise).mockReturnValueOnce(newer.promise);
    tools.click();
    tools.click();
    await settle(newer, response("barrios", "new"));
    await settle(older, response("barrios", "old"));
    const state = tools.state();
    expect(state.status === "ready" && state.data.hits[0].feature_id).toBe("new");
  });

  it("drops an answer that arrives after the tools were cleared", async () => {
    const tools = harness(["barrios"]);
    const inFlight = deferred<IdentifyResponse>();
    tools.identify.mockReturnValueOnce(inFlight.promise);
    tools.click();
    tools.clearAll();
    await settle(inFlight, response("barrios", "stale"));
    expect(tools.state()).toEqual({ status: "idle" });
  });

  it("drops an answer for a layer set that has since changed", async () => {
    const tools = harness(["barrios"]);
    const inFlight = deferred<IdentifyResponse>();
    tools.identify.mockReturnValueOnce(inFlight.promise);
    tools.click();
    tools.switchLayers(["municipios"]);
    await settle(inFlight, response("barrios", "stale"));
    expect(tools.state()).toEqual({ status: "idle" });
  });

  it("rejects an answer that names a layer it did not ask about", async () => {
    const tools = harness(["barrios"]);
    tools.identify.mockResolvedValueOnce(response("municipios", "other-layer"));
    await act(async () => {
      tools.click();
      await Promise.resolve();
    });
    expect(tools.identify).toHaveBeenCalledWith(-66, 18, ["barrios"]);
    expect(tools.state()).toEqual({ status: "error", message: "Identify response includes an unrequested layer." });
  });
});

describe("layers a backend question may name", () => {
  const layer = (layerId: string, dataAvailable?: boolean): GisCatalogLayer =>
    ({ layer_id: layerId, data_available: dataAvailable }) as GisCatalogLayer;
  const catalog = (layers: GisCatalogLayer[]): GisCatalog =>
    ({ contract_version: "gis-layer-catalog/1.0", producer_repo: "spiderweb-pr", layers });

  it("keeps switched-on catalog layers and leaves out ones without data or not in the catalog", () => {
    const listed = catalog([layer("barrios", true), layer("empty", false), layer("unreported"), layer("off", true)]);
    const switchedOn = { barrios: true, empty: true, unreported: true, off: false, "saved-but-unknown": true };
    expect(backendQueryLayers(listed, switchedOn)).toEqual(["barrios", "unreported"]);
  });

  it("names nothing until the catalog has arrived", () => {
    expect(backendQueryLayers(null, { barrios: true })).toEqual([]);
  });
});
