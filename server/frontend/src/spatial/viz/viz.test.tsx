import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import axe from "axe-core";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ReceiptSummary } from "./ReceiptSummary";
import { VizPanel } from "./VizPanel";
import { buildRequest, layersForKinds, parseExtent, parseTransect, receiptSchema, type VizForm } from "./vizApi";

const RECEIPT = {
  schema: "viz_receipt/v1",
  render_id: "a".repeat(64),
  view: "xy",
  inputs: { snapshot_id: "pilot_fixture", snapshot_version: "1.0.0", manifest_sha256: "b".repeat(64) },
  reference_frame: { crs: "EPSG:4326", vertical_datum: "NAVD88" },
  evidence_counts: { observed: 9, modeled: 0, inferred: 1, unknown: 1 },
  observation_dates: ["2025-03-01"],
  processing_steps: ["load snapshot (layer hashes verified)"],
  validation: { status: "PASS", issues: [] },
  publication_ready: true,
  output: { file: "pilot_fixture_xy.svg", sha256: "c".repeat(64), bytes: 10 },
  receipt_sha256: "d".repeat(64),
};
const FAILED = {
  ...RECEIPT,
  validation: {
    status: "FAIL",
    issues: [{ code: "DATUM_MISMATCH", severity: "error", message: "layer dem vertical datum 'MSL' != 'NAVD88'", feature_ids: ["dem"] }],
  },
  publication_ready: false,
};
const SNAPSHOT = {
  id: "pilot",
  snapshot_id: "pilot_fixture",
  version: "1.0.0",
  crs: "EPSG:4326",
  vertical_datum: "NAVD88",
  extent: [-66.2, 18, -66, 18.2],
  layers: [
    { layer_id: "dem", kind: "raster_dem" },
    { layer_id: "wells", kind: "wells" },
    { layer_id: "connections", kind: "connections" },
  ],
};

function response(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function renderOk(receipt: unknown, ready: boolean) {
  return {
    render_id: "a".repeat(64),
    status: (receipt as { validation: { status: string } }).validation.status,
    publication_ready: ready,
    receipt,
    artifact_url: `/v1/viz/renders/${"a".repeat(64)}/artifact`,
    receipt_url: `/v1/viz/renders/${"a".repeat(64)}/receipt`,
    export_url: `/v1/viz/renders/${"a".repeat(64)}/export`,
  };
}

function stubFetch(handler: (url: string, init?: RequestInit) => Response) {
  const fn = vi.fn((input: string, init?: RequestInit) => Promise.resolve(handler(input, init)));
  vi.stubGlobal("fetch", fn);
  return fn;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

const FORM: VizForm = {
  snapshot: "pilot",
  view: "xy",
  layers: ["wells"],
  allLayers: ["wells"],
  date: "",
  verticalExaggeration: "5",
  extent: "",
  transect: "",
};

describe("request building", () => {
  it("parses transects and extents and says what is wrong", () => {
    expect(parseTransect("-66.1,18.19; -66.1,18.0")).toEqual({ ok: true, points: [[-66.1, 18.19], [-66.1, 18.0]] });
    expect(parseTransect("-66.1,18.19")).toMatchObject({ ok: false });
    expect(parseTransect("a,b; 1,2")).toMatchObject({ ok: false });
    expect(parseTransect("-66,18; 200,18")).toMatchObject({ ok: false });
    expect(parseExtent("")).toEqual({ ok: true, extent: null });
    expect(parseExtent("-66.2,18,-66,18.2")).toEqual({ ok: true, extent: [-66.2, 18, -66, 18.2] });
    expect(parseExtent("-66,18,-66.2,18.2")).toMatchObject({ ok: false });
  });

  it("sends only what the chosen view uses", () => {
    const xy = buildRequest({ ...FORM, date: "2025-03-01", extent: "-66.2,18,-66,18.2" });
    expect(xy).toEqual({
      ok: true,
      request: { snapshot: "pilot", view: "xy", config: { date: "2025-03-01", extent: [-66.2, 18, -66, 18.2] }, formats: ["png", "geotiff", "terrain_geotiff"] },
    });
    const section = buildRequest({ ...FORM, view: "section", transect: "-66.1,18.19; -66.1,18.0", verticalExaggeration: "8" });
    expect(section).toMatchObject({ ok: true, request: { config: { vertical_exaggeration: 8, transect: [[-66.1, 18.19], [-66.1, 18]] } } });
    expect(buildRequest({ ...FORM, view: "section", transect: "" })).toMatchObject({ ok: false });
    expect(buildRequest({ ...FORM, view: "3d", verticalExaggeration: "80" })).toMatchObject({ ok: false });
    expect(buildRequest({ ...FORM, view: "3d" })).toMatchObject({ ok: true, request: { config: { vertical_exaggeration: 5 } } });
  });

  it("lists layers only when some are unchecked, and maps raster kinds to terrain", () => {
    expect(buildRequest({ ...FORM, layers: ["wells"], allLayers: ["wells", "connections"] })).toMatchObject({
      request: { config: { layers: ["wells"] } },
    });
    expect(layersForKinds(["wells", "raster_dem", "connections"])).toEqual(["terrain", "wells", "connections"]);
  });

  it("accepts a receipt and rejects one without a validation status", () => {
    expect(receiptSchema.safeParse(RECEIPT).success).toBe(true);
    expect(receiptSchema.safeParse({ ...RECEIPT, validation: {} }).success).toBe(false);
  });
});

describe("VizPanel", () => {
  it("renders nothing when the engine routes are not there", async () => {
    stubFetch(() => response({ detail: "Not Found" }, 404));
    const { container } = render(<VizPanel />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    expect(container.textContent).toBe("");
  });

  it("renders nothing when no snapshot is registered", async () => {
    stubFetch(() => response({ snapshots: [] }));
    const { container } = render(<VizPanel />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    await Promise.resolve();
    expect(container.textContent).toBe("");
  });

  it("shows the image, the receipt and an export link for a passing render", async () => {
    const fetchMock = stubFetch((url) => (url.endsWith("/snapshots") ? response({ snapshots: [SNAPSHOT] }) : response(renderOk(RECEIPT, true))));
    render(<VizPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Render" }));
    const img = await screen.findByRole("img");
    expect(img.getAttribute("src")).toContain("/v1/viz/renders/");
    expect(screen.getByText("Export publication").getAttribute("href")).toContain("/export");
    expect(screen.getByText(/observed 9 · modeled 0 · inferred 1 · unknown 1/)).toBeTruthy();
    expect(screen.queryByRole("alert")).toBeNull();
    const post = fetchMock.mock.calls.find(([, init]) => init?.method === "POST")!;
    expect(JSON.parse(post[1]?.body as string)).toEqual({
      snapshot: "pilot",
      view: "xy",
      config: {},
      formats: ["png", "geotiff", "terrain_geotiff"],
    });
  });

  it("offers only the formats the receipt lists, and exports the chosen one", async () => {
    const receipt = { ...RECEIPT, outputs: [{ format: "png", file: "pilot_fixture_xy.png" }] };
    stubFetch((url) => (url.endsWith("/snapshots") ? response({ snapshots: [SNAPSHOT] }) : response(renderOk(receipt, true))));
    render(<VizPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Render" }));
    const picker = await screen.findByLabelText<HTMLSelectElement>("Export format");
    expect([...picker.options].map((o) => o.text)).toEqual(["SVG drawing", "PNG image"]);
    expect(screen.getByText("Export publication").getAttribute("href")).toMatch(/\/export$/);
    fireEvent.change(picker, { target: { value: "png" } });
    expect(screen.getByText("Export publication").getAttribute("href")).toMatch(/\/export\?format=png$/);
  });

  it("blocks export and says why when validation failed", async () => {
    stubFetch((url) => (url.endsWith("/snapshots") ? response({ snapshots: [SNAPSHOT] }) : response(renderOk(FAILED, false))));
    render(<VizPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Render" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/DATUM_MISMATCH.*cannot be exported/);
    expect(screen.queryByText("Export publication")).toBeNull();
    expect(screen.getByRole<HTMLButtonElement>("button", { name: "Export blocked" }).disabled).toBe(true);
  });

  it("shows the server's message when the request is refused, and checks the form before sending", async () => {
    const fetchMock = stubFetch((url) =>
      url.endsWith("/snapshots") ? response({ snapshots: [SNAPSHOT] }) : response({ detail: "section view needs a transect" }, 422),
    );
    render(<VizPanel />);
    fireEvent.change(await screen.findByLabelText("View"), { target: { value: "section" } });
    fireEvent.click(screen.getByRole("button", { name: "Render" }));
    expect((await screen.findByRole("alert")).textContent).toMatch(/at least two points/);
    expect(fetchMock.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
    fireEvent.change(screen.getByLabelText("Transect lon,lat; lon,lat"), { target: { value: "-66.1,18.19; -66.1,18.0" } });
    fireEvent.click(screen.getByRole("button", { name: "Render" }));
    await waitFor(() => expect(screen.getByRole("alert").textContent).toMatch(/section view needs a transect \(HTTP 422\)/));
  });

  it("offers a download instead of an image for the 3D scene", async () => {
    const gltf = { ...RECEIPT, view: "3d", output: { ...RECEIPT.output, file: "pilot_fixture_3d.gltf" } };
    stubFetch((url) => (url.endsWith("/snapshots") ? response({ snapshots: [SNAPSHOT] }) : response(renderOk(gltf, true))));
    render(<VizPanel />);
    fireEvent.change(await screen.findByLabelText("View"), { target: { value: "3d" } });
    fireEvent.click(screen.getByRole("button", { name: "Render" }));
    expect((await screen.findByText("Download the 3D scene (glTF)")).getAttribute("href")).toContain("/artifact");
    expect(screen.queryByRole("img")).toBeNull();
  });
});

describe("accessibility", () => {
  async function violations(container: HTMLElement) {
    const results = await axe.run(container, { resultTypes: ["violations"], rules: { "color-contrast": { enabled: false } } });
    return results.violations.filter((v) => v.impact !== "minor").map((v) => `${v.id}: ${v.nodes.map((n) => n.html).join(" | ")}`);
  }

  it("has no violations in the form and in a failed result", async () => {
    stubFetch((url) => (url.endsWith("/snapshots") ? response({ snapshots: [SNAPSHOT] }) : response(renderOk(FAILED, false))));
    const { container } = render(<VizPanel />);
    fireEvent.click(await screen.findByRole("button", { name: "Render" }));
    await screen.findByRole("alert");
    expect(await violations(container)).toEqual([]);
  });

  it("has no violations in the receipt summary", async () => {
    const { container } = render(<ReceiptSummary receipt={receiptSchema.parse(FAILED)} />);
    expect(await violations(container)).toEqual([]);
  });
});
