import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { ReconstructionScene } from "../runtime/reconstructionScene";
import type { SpatialRuntime } from "../runtime/SpatialRuntime";
import { ReconstructionOverlay } from "./ReconstructionOverlay";
import { ReconstructionPanel } from "./ReconstructionPanel";
import { parseSite, type SiteCatalog } from "./site";
import demo from "./sites/demo-plaza.json";
import { STEP_PLAY_MS, useReconstruction } from "./useReconstruction";

const calls = {
  setReconstruction: vi.fn<(scene: ReconstructionScene | null) => void>(),
  setReconstructionSplit: vi.fn(),
  flyToReconstruction: vi.fn(),
  onReconstructionGroundError: vi.fn<(listener: () => void) => () => void>(() => () => undefined),
};
const runtimeRef = { current: calls as unknown as SpatialRuntime };
const DEMO: SiteCatalog = { sites: [parseSite(demo)], refused: [] };

function Tool({ active = true, catalog = DEMO }: { active?: boolean; catalog?: SiteCatalog }) {
  const controller = useReconstruction({ runtimeRef, active, catalog });
  return (
    <>
      {active && <ReconstructionOverlay controller={controller} />}
      <ReconstructionPanel controller={controller} />
    </>
  );
}

const lastScene = () => calls.setReconstruction.mock.lastCall?.[0];
const drawnIds = () => new Set(lastScene()?.volumes.map((volume) => volume.id.split("/").slice(0, 2).join("/")));
const overlay = () => within(screen.getByTestId("reconstruction-overlay"));
const step = (name: RegExp) => fireEvent.click(within(screen.getByRole("list", { name: "Steps" })).getByRole("button", { name }));

beforeEach(() => {
  vi.useFakeTimers();
  Object.values(calls).forEach((mock) => mock.mockClear());
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("reconstruction tool", () => {
  it("opens on the first step with its date, labels and sources on the picture", () => {
    render(<Tool />);
    expect(overlay().getByText("January 15, 2023")).toBeTruthy();
    expect(overlay().getByText("Digital reconstruction, geometry approximate")).toBeTruthy();
    expect(overlay().getByText("Made-up demo, not a real place")).toBeTruthy();
    expect(overlay().getByText(/site survey/)).toBeTruthy();
    expect(drawnIds()).toContain("east-wing/0");
    expect(calls.flyToReconstruction).toHaveBeenCalledTimes(1);
  });

  it("plays step by step, flying each time, and stops at the end", () => {
    render(<Tool />);
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    act(() => { vi.advanceTimersByTime(STEP_PLAY_MS); });
    expect(overlay().getByText("September 18, 2024")).toBeTruthy();
    expect(drawnIds()).toContain("east-wing/1");
    expect(calls.flyToReconstruction).toHaveBeenCalledTimes(2);

    for (let i = 0; i < 8; i += 1) act(() => { vi.advanceTimersByTime(STEP_PLAY_MS); });
    expect(overlay().getByText("July 1, 2026")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
    expect(calls.flyToReconstruction).toHaveBeenCalledTimes(8);
  });

  it("keeps a vague date vague, and says when timing or evidence is weak", () => {
    render(<Tool />);
    step(/Foundation poured/);
    expect(overlay().getByText("March to late April 2025")).toBeTruthy();
    const office = screen.getByText("Site office").closest("li");
    expect(office?.dataset.certainty).toBe("inferred");
    expect(office?.textContent).toContain("timing uncertain (March to late April 2025)");
  });

  it("shows the plain day when the date is dragged between steps", () => {
    render(<Tool />);
    fireEvent.change(screen.getByRole("slider"), { target: { value: String(Date.UTC(2025, 9, 5)) } });
    expect(overlay().getByText("October 5, 2025")).toBeTruthy();
    expect(overlay().getByText("Frame reaches the first floor")).toBeTruthy();
  });

  it("marks planned structures as not built", () => {
    render(<Tool />);
    expect(overlay().queryByText("Blue: planned, not built")).toBeNull();
    step(/still only planned/);
    expect(overlay().getByText("Blue: planned, not built")).toBeTruthy();
    expect(screen.getByText("planned, not built")).toBeTruthy();
  });

  it("compares any two dates and moves the divider", () => {
    render(<Tool />);
    step(/New hall finished/);
    fireEvent.click(screen.getByLabelText(/Compare with/));
    fireEvent.change(screen.getByLabelText(/Left of the divider/), { target: { value: "2024-10-01" } });
    const side = (id: string) => lastScene()?.volumes.find((volume) => volume.id.startsWith(id))?.side;
    expect(side("east-wing/1")).toBe("left");
    expect(side("new-hall/3")).toBe("right");
    expect(side("market-hall")).toBe("both");

    fireEvent.keyDown(screen.getByRole("slider", { name: /comparison divider/ }), { key: "ArrowLeft", shiftKey: true });
    expect(calls.setReconstructionSplit).toHaveBeenLastCalledWith(0.4);
    expect(overlay().getByRole("list", { name: "Left step sources" }).textContent).toContain("newspaper photos");
    expect(overlay().getByRole("list", { name: "Right step sources" }).textContent).toContain("site visit photos");
    expect(screen.getByRole("region", { name: "Left date evidence" }).textContent).toContain("Standing on the left date");
  });

  it("holds the camera still when asked", () => {
    render(<Tool />);
    fireEvent.click(screen.getByLabelText(/Move the camera/));
    step(/Frame complete/);
    expect(calls.flyToReconstruction).toHaveBeenCalledTimes(1);
  });

  it("jumps instead of flying when reduced motion is preferred", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    render(<Tool />);
    expect(calls.flyToReconstruction).toHaveBeenLastCalledWith(expect.anything(), { animate: false });
  });

  it("puts the normal scene back when it closes", () => {
    const { rerender } = render(<Tool />);
    rerender(<Tool active={false} />);
    expect(calls.setReconstruction).toHaveBeenLastCalledWith(null);
  });

  it("cancels active playback on exit and does not resume on reopening", () => {
    const { rerender } = render(<Tool />);
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    rerender(<Tool active={false} />);
    rerender(<Tool active />);
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
    act(() => { vi.advanceTimersByTime(STEP_PLAY_MS * 2); });
    expect(overlay().getByText("January 15, 2023")).toBeTruthy();
  });

  it("switches between admitted synthetic site files without carrying a stale comparison or timer", () => {
    const second = parseSite({ ...demo, id: "second-synthetic", name: "Second made-up site" });
    render(<Tool catalog={{ sites: [...DEMO.sites, second], refused: [] }} />);
    step(/New hall finished/);
    fireEvent.click(screen.getByLabelText(/Compare with/));
    fireEvent.click(screen.getByRole("button", { name: "Play" }));
    fireEvent.change(screen.getByRole("combobox", { name: "Reconstruction site" }), { target: { value: second.id } });
    expect(overlay().getByText("January 15, 2023")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Play" })).toBeTruthy();
    expect(screen.queryByRole("slider", { name: /comparison divider/ })).toBeNull();
  });

  it("repeats current evidence in the panel as well as the image", () => {
    render(<Tool />);
    const evidence = within(screen.getByRole("region", { name: "Current date evidence" }));
    expect(evidence.getByText(/The site before any change/)).toBeTruthy();
    expect(evidence.getByRole("list", { name: "Current step sources" }).textContent).toContain("site survey");
    expect(screen.getByRole("slider", { name: "Reconstruction date" })).toBeTruthy();
  });

  it("shows why a site file was refused", () => {
    render(<Tool catalog={{ sites: [], refused: [{ file: "bad.json", reason: "needs at least one source" }] }} />);
    expect(screen.getByRole("alert").textContent).toContain("bad.json was refused: needs at least one source");
  });

  it("drapes the site's aerial photo, dated, and falls back to the plain base when it fails", async () => {
    const dataset = {
      id: "f1", label: "2024 Pre-Event", event: "e", flight: "f", kind: "pre_event", acquired: "2024-03-19",
      bbox: [-67, 17, -65, 19], min_zoom: 14, max_zoom: 20, source_url: "https://example.test",
    };
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ attribution: "NOAA", tile_size: 256, datasets: [dataset] })))));
    const site = parseSite({ ...demo, ground: [{ from: "2023", dataset: "f1" }] });
    render(<Tool catalog={{ sites: [site], refused: [] }} />);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(lastScene()?.ground).toMatchObject([{ datasetId: "f1", side: "both" }]);
    expect(drawnIds()).not.toContain("ground-pad");
    expect(screen.getByText(/2024 Pre-Event, taken 19 Mar 2024/)).toBeTruthy();

    act(() => calls.onReconstructionGroundError.mock.lastCall?.[0]());
    expect(lastScene()?.ground).toEqual([]);
    expect(drawnIds()).toContain("ground-pad");
    expect(screen.getByText(/Aerial photo unavailable/)).toBeTruthy();
  });
});
