import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { SpatialToolsPanel, type useSpatialTools } from "./SpatialToolsPanel";

type PanelState = ReturnType<typeof useSpatialTools>;

function baseState(overrides: Partial<PanelState>): PanelState {
  return {
    mode: "off",
    setMode: vi.fn(),
    gisEnabled: true,
    exportable: () => false,
    drawVertices: [],
    drawAreaM2: 0,
    identifyState: { status: "idle" },
    queryState: { status: "idle" },
    exportError: null,
    queryArea: "polygon",
    setQueryArea: vi.fn(),
    queryCenter: null,
    queryRadiusKm: 1,
    setQueryRadiusKm: vi.fn(),
    runAreaQuery: vi.fn(),
    exportAreaQuery: vi.fn(),
    targetKey: "",
    setTargetKey: vi.fn(),
    targetKeys: [],
    measurePoints: [],
    measureLengthKm: 0,
    bufferRadiusKm: 5,
    setBufferRadiusKm: vi.fn(),
    bufferResult: null,
    nearestResult: null,
    clearAll: vi.fn(),
    ...overrides,
  };
}

describe("SpatialToolsPanel backend GIS modes", () => {
  it("offers identify and area query only when a GIS client is wired", () => {
    const { rerender } = render(<SpatialToolsPanel {...baseState({})} />);
    expect(screen.getByRole("button", { name: "Identify" })).toBeTruthy();
    expect(screen.getByRole("button", { name: "Area query" })).toBeTruthy();
    rerender(<SpatialToolsPanel {...baseState({ gisEnabled: false })} />);
    expect(screen.queryByRole("button", { name: "Identify" })).toBeNull();
    expect(screen.getByRole("button", { name: "Area" })).toBeTruthy();
  });

  it("shows identify hits, location context and external links", () => {
    render(
      <SpatialToolsPanel
        {...baseState({
          mode: "identify",
          identifyState: {
            status: "ready",
            data: {
              point: { lon: -66.7156, lat: 18.4723 },
              tolerance_m: 25,
              evidence_state: "COMPUTED",
              location: {
                municipio: { name: "Arecibo", id: "72013" },
                grid_v2: { status: "OK", cell_ids: ["PRG2:L3:R1:C1"], binding: "CURSOR_LOOKUP_NOT_RECORD_BINDING" },
              },
              hits: [{ layer_id: "gazetteer_pr_domestic_names", feature_id: "x1", distance_m: 3.2, properties: { canonical_name: "Punta X" }, anchor: null, bbox: null }],
            },
          },
        })}
      />,
    );
    expect(screen.getByText(/Arecibo \(72013\)/)).toBeTruthy();
    expect(screen.getByText(/PRG2:L3:R1:C1 \(CURSOR_LOOKUP_NOT_RECORD_BINDING\)/)).toBeTruthy();
    expect(screen.getByText("Punta X")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Street View" }).getAttribute("href")).toContain("viewpoint=18.472300%2C-66.715600");
  });

  it("lets the query area be a polygon, the current view or a radius", () => {
    const setQueryArea = vi.fn();
    const runAreaQuery = vi.fn();
    const { rerender } = render(<SpatialToolsPanel {...baseState({ mode: "query", setQueryArea, runAreaQuery })} />);
    const run = () => screen.getByRole<HTMLButtonElement>("button", { name: "Run query" });
    // A polygon needs three points before it can be run.
    expect(run().disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Current view" }));
    expect(setQueryArea).toHaveBeenCalledWith("view");

    // The current view needs nothing drawn.
    rerender(<SpatialToolsPanel {...baseState({ mode: "query", queryArea: "view", setQueryArea, runAreaQuery })} />);
    expect(screen.getByRole("button", { name: "Current view" }).getAttribute("aria-pressed")).toBe("true");
    expect(run().disabled).toBe(false);
    fireEvent.click(run());
    expect(runAreaQuery).toHaveBeenCalledTimes(1);
  });

  it("needs a centre before a radius query and offers the radius steps", () => {
    const setQueryRadiusKm = vi.fn();
    const { rerender } = render(<SpatialToolsPanel {...baseState({ mode: "query", queryArea: "radius", setQueryRadiusKm })} />);
    const run = () => screen.getByRole<HTMLButtonElement>("button", { name: "Run query" });
    expect(run().disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "5 km" }));
    expect(setQueryRadiusKm).toHaveBeenCalledWith(5);
    rerender(
      <SpatialToolsPanel {...baseState({ mode: "query", queryArea: "radius", queryCenter: [-66.5, 18.2], queryRadiusKm: 5, setQueryRadiusKm })} />,
    );
    expect(run().disabled).toBe(false);
    expect(screen.getByText("Centre 18.20000, -66.50000")).toBeTruthy();
  });

  it("hides export for non-exportable layers and reports exclusions", () => {
    const queryState: PanelState["queryState"] = {
      status: "ready",
      data: {
        contract_version: "gis-query/1.0",
        total_matched: 4,
        summary: {},
        evidence_state: "COMPUTED",
        layers: [{ layer_id: "anomalies", matched_count: 4, returned_count: 4, excluded_count: 2, truncated: false, error: null, features: [] }],
      },
    };
    const { rerender } = render(<SpatialToolsPanel {...baseState({ mode: "query", drawVertices: [[0, 0], [1, 0], [1, 1]], queryState })} />);
    expect(screen.getByText(/anomalies: 4 · 2 without usable geometry · not exportable/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Export CSV" })).toBeNull();
    rerender(<SpatialToolsPanel {...baseState({ mode: "query", drawVertices: [[0, 0], [1, 0], [1, 1]], queryState, exportable: () => true })} />);
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeTruthy();
  });
  it("distinguishes unavailable public boundaries from a verified zero and hides export", () => {
    render(<SpatialToolsPanel {...baseState({
      mode: "query",
      exportable: () => true,
      queryState: {status:"ready", data:{
        contract_version:"gis-query/1.0", total_matched:0, summary:{}, evidence_state:"COMPUTED",
        layers:[{layer_id:"municipios", matched_count:0, returned_count:0, excluded_count:0, truncated:false, error:"no backing artifact on this deployment",features:[]}],
      }},
    })} />);
    expect(screen.getByText("No queried layer available; no count established.")).toBeTruthy();
    expect(screen.getByText(/municipios: unavailable/)).toBeTruthy();
    expect(screen.queryByRole("button", {name:"Export CSV"})).toBeNull();
  });
});

describe("validated drawn area", () => {
  it("disables query and suppresses numeric area for a crossing ring", () => {
    const drawVertices: PanelState["drawVertices"] = [[0, 0], [2, 2], [0, 2], [2, 0]];
    const { rerender } = render(<SpatialToolsPanel {...baseState({ mode: "query", drawVertices, drawAreaM2: 12345 })} />);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Run query" }).disabled).toBe(true);
    expect(screen.getByRole("alert").textContent).toContain("Clear and redraw");
    expect(screen.queryByText(/12,345/)).toBeNull();
    rerender(<SpatialToolsPanel {...baseState({ mode: "area", drawVertices, drawAreaM2: 12345 })} />);
    expect(screen.getByRole("alert")).toBeTruthy();
    expect(screen.queryByText(/12,345/)).toBeNull();
  });
  it("labels the sum of independent layer matches, not unique identities", () => {
    render(<SpatialToolsPanel {...baseState({
      mode: "query", queryArea: "view",
      queryState: {status:"ready", data:{
        contract_version:"gis-query/1.0", total_matched:2, summary:{}, evidence_state:"COMPUTED",
        layers:["a","b"].map(layer_id => ({layer_id, matched_count:1, returned_count:1,
          excluded_count:0, truncated:false, error:null, features:[]})),
      }},
    })} />);
    expect(screen.getByText(/layer matches in the area \(not unique identities\)/)).toBeTruthy();
    expect(screen.getByText(/a: 1/)).toBeTruthy();
    expect(screen.getByText(/b: 1/)).toBeTruthy();
  });
});
