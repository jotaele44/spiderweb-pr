import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { GroundStatus, ReconstructionScene } from "../runtime/reconstructionScene";
import type { SpatialRuntime } from "../runtime/SpatialRuntime";
import { ReconstructionOverlay } from "./ReconstructionOverlay";
import { ReconstructionPanel } from "./ReconstructionPanel";
import { parseSite, type SiteCatalog } from "./site";
import demo from "./sites/demo-plaza.json";
import arecibo from "./sites/arecibo-observatory.json";
import { STEP_PLAY_MS, useReconstruction } from "./useReconstruction";

const calls = {
  setReconstruction: vi.fn<(scene: ReconstructionScene | null) => void>(),
  setReconstructionSplit: vi.fn(),
  flyToReconstruction: vi.fn(),
  onReconstructionGroundStatus: vi.fn<(listener: (datasetId: string, status: GroundStatus) => void) => () => void>(
    () => () => undefined,
  ),
  onReconstructionPick: vi.fn<(listener: (id: string) => void) => () => void>(() => () => undefined),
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

/** Opening the tool aims the camera on the next frame. */
const nextFrame = () => act(() => { vi.advanceTimersToNextFrame(); });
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
    nextFrame();
    expect(overlay().getByText("January 15, 2023")).toBeTruthy();
    expect(overlay().getByText("Digital reconstruction, geometry approximate")).toBeTruthy();
    expect(overlay().getByText("Made-up demo, not a real place")).toBeTruthy();
    expect(overlay().getByText(/site survey/)).toBeTruthy();
    expect(drawnIds()).toContain("east-wing/0");
    expect(calls.flyToReconstruction).toHaveBeenCalledTimes(1);
  });

  it("plays step by step, flying each time, and stops at the end", () => {
    render(<Tool />);
    nextFrame();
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
    nextFrame();
    fireEvent.click(screen.getByLabelText(/Move the camera/));
    step(/Frame complete/);
    expect(calls.flyToReconstruction).toHaveBeenCalledTimes(1);
  });

  it("jumps instead of flying when reduced motion is preferred", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }));
    render(<Tool />);
    nextFrame();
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

  it("does not move the camera if it closes before the first frame", () => {
    const { rerender } = render(<Tool />);
    rerender(<Tool active={false} />);
    nextFrame();
    expect(calls.flyToReconstruction).not.toHaveBeenCalled();
  });

  it("shows why a site file was refused", () => {
    render(<Tool catalog={{ sites: [], refused: [{ file: "bad.json", reason: "needs at least one source" }] }} />);
    expect(screen.getByRole("alert").textContent).toContain("bad.json was refused: needs at least one source");
  });

  describe("with land", () => {
    const LAND: SiteCatalog = { sites: [parseSite(arecibo)], refused: [] };
    const rock = (name: RegExp) => screen.getByRole("button", { name });
    const pressed = (name: string) => screen.getByRole("button", { name }).getAttribute("aria-pressed");
    const cutKeys = () => lastScene()?.meshes?.find(({ id }) => id === "land/lares/sides")?.key;

    it("cuts the ground on the step that asks for it, and closes it on the next", () => {
      render(<Tool catalog={LAND} />);
      expect(pressed("Whole")).toBe("true");
      step(/What lies beneath/);
      expect(pressed("North–south")).toBe("true");
      expect(cutKeys()).toContain("north-south@");
      step(/The telescope opens/);
      expect(pressed("Whole")).toBe("true");
      expect(overlay().getByText("193 m")).toBeTruthy();
    });

    it("binds measuring lines to their own comparison date", () => {
      render(<Tool catalog={LAND} />);
      step(/The telescope opens/);
      fireEvent.click(screen.getByLabelText(/Compare with/));
      const lines = () => lastScene()?.lines?.filter(({ id }) => id.startsWith("measure/")) ?? [];
      expect(lines().length).toBeGreaterThan(0);
      expect(lines().every(({ side }) => side === "right")).toBe(true);
      const measured = LAND.sites[0].steps.find(({ measure }) => measure)!;
      fireEvent.change(screen.getByLabelText(/Left of the divider/), { target: { value: new Date(measured.date.earliest).toISOString().slice(0, 10) } });
      expect(lines().every(({ side }) => side === "both")).toBe(true);
      step(/What lies beneath/);
      // A previous measurement must not be drawn over the other date.
      expect(lines().length).toBeGreaterThan(0);
      expect(lines().every(({ side }) => side === "left")).toBe(true);
    });

    it("turns to a new cut, and leaves the camera alone while it is dragged", () => {
      render(<Tool catalog={LAND} />);
      nextFrame();
      calls.flyToReconstruction.mockClear();
      fireEvent.click(screen.getByRole("button", { name: "East–west" }));
      expect(calls.flyToReconstruction.mock.lastCall?.[0]).toMatchObject({ headingDegrees: 0 });
      const before = cutKeys();
      fireEvent.change(screen.getByLabelText("Position, south to north"), { target: { value: "30" } });
      expect(cutKeys()).not.toBe(before);
      expect(calls.flyToReconstruction).toHaveBeenCalledTimes(1);
    });

    it("explains a layer picked in the list or in the scene", () => {
      render(<Tool catalog={LAND} />);
      fireEvent.click(rock(/Lares Limestone/));
      expect(screen.getByText(/On this cut: .* at most \d+ m thick/)).toBeTruthy();
      act(() => calls.onReconstructionPick.mock.lastCall?.[0]("volcanic"));
      expect(rock(/Jobos Formation/).getAttribute("aria-expanded")).toBe("true");
      expect(rock(/Lares Limestone/).getAttribute("aria-expanded")).toBe("false");
    });

    it("says where the cut misses a layer", () => {
      render(<Tool catalog={LAND} />);
      fireEvent.click(screen.getByRole("button", { name: "East–west" }));
      fireEvent.change(screen.getByLabelText("Position, south to north"), { target: { value: "95" } });
      fireEvent.click(rock(/Jobos Formation/));
      expect(screen.getByText("Not on this cut.")).toBeTruthy();
    });
  });

  it("offers no slice where there is no land", () => {
    render(<Tool />);
    expect(screen.queryByText("Slice the ground")).toBeNull();
  });

  describe("with aerial photos", () => {
    const dataset = (id: string, label: string, acquired: string) => ({
      id, label, event: "e", flight: "f", kind: "pre_event", acquired,
      bbox: [-67, 17, -65, 19], min_zoom: 14, max_zoom: 20, source_url: "https://example.test",
    });
    const site = parseSite({ ...demo, ground: [{ from: "2023", dataset: "f1" }, { from: "2025", dataset: "f2" }] });
    const catalog: SiteCatalog = { sites: [site], refused: [] };
    const report = (id: string, status: GroundStatus) =>
      act(() => calls.onReconstructionGroundStatus.mock.lastCall?.[0](id, status));
    const pads = () => lastScene()?.volumes.filter((volume) => volume.id === "ground-pad").map((volume) => volume.side);
    const settle = () => act(() => vi.advanceTimersByTimeAsync(0));

    beforeEach(() => {
      const datasets = [dataset("f1", "2022 Fiona", "2022-09-24"), dataset("f2", "2024 Pre-Event", "2024-03-19")];
      vi.stubGlobal("fetch", vi.fn(() => Promise.resolve(new Response(JSON.stringify({ attribution: "NOAA", tile_size: 256, datasets })))));
    });

    it("drapes the photo with its own date", async () => {
      render(<Tool catalog={catalog} />);
      await settle();
      expect(lastScene()?.ground).toMatchObject([{ datasetId: "f1", side: "both" }]);
      expect(pads()).toEqual([]);
      expect(screen.getByText(/2022 Fiona, taken 24 Sep 2022/)).toBeTruthy();
    });

    it("keeps a photo with missing tiles, and says so on the picture and in the panel", async () => {
      render(<Tool catalog={catalog} />);
      await settle();
      report("f1", "partial");
      expect(lastScene()?.ground).toMatchObject([{ datasetId: "f1" }]);
      expect(overlay().getByText("Part of the aerial photo could not be loaded (2022 Fiona)")).toBeTruthy();
      expect(screen.getByText(/taken 24 Sep 2022, part of it could not be loaded/)).toBeTruthy();

      report("f1", "loading");
      expect(overlay().queryByText(/could not be loaded/)).toBeNull();
    });

    it("keeps side-specific source evidence when one photo is partial and the other fails", async () => {
      render(<Tool catalog={catalog} />);
      step(/Frame complete/);
      fireEvent.click(screen.getByLabelText(/Compare with/));
      await settle();
      report("f1", "partial");
      report("f2", "failed");
      expect(lastScene()?.ground).toMatchObject([{ datasetId: "f1", side: "left" }]);
      expect(pads()).toEqual(["right"]);
      expect(overlay().getByRole("list", { name: "Left step sources" })).toBeTruthy();
      expect(overlay().getByRole("list", { name: "Right step sources" })).toBeTruthy();
      expect(overlay().getByText("Part of the aerial photo could not be loaded (2022 Fiona)")).toBeTruthy();
      expect(overlay().getByText("Aerial photo unavailable, showing a plain base (2024 Pre-Event)")).toBeTruthy();
      expect(within(screen.getByRole("region", { name: "Left date evidence" })).getByText(/2022 Fiona, taken 24 Sep 2022, part of it could not be loaded/)).toBeTruthy();
      expect(within(screen.getByRole("region", { name: "Current date evidence" })).queryByText(/2022 Fiona/)).toBeNull();
      expect(screen.getByText("Aerial photo unavailable, showing a plain base.")).toBeTruthy();
    });

    it("puts the plain base under the failed date only, until it is reopened", async () => {
      const { rerender } = render(<Tool catalog={catalog} />);
      step(/Frame complete/);
      fireEvent.click(screen.getByLabelText(/Compare with/));
      await settle();
      expect(lastScene()?.ground).toMatchObject([{ datasetId: "f1", side: "left" }, { datasetId: "f2", side: "right" }]);

      report("f1", "failed");
      expect(lastScene()?.ground).toMatchObject([{ datasetId: "f2", side: "right" }]);
      expect(pads()).toEqual(["left"]);
      expect(overlay().getByText("Aerial photo unavailable, showing a plain base (2022 Fiona)")).toBeTruthy();
      expect(screen.getByText(/2024 Pre-Event, taken 19 Mar 2024/)).toBeTruthy();

      rerender(<Tool active={false} catalog={catalog} />);
      rerender(<Tool catalog={catalog} />);
      await settle();
      expect(lastScene()?.ground).toHaveLength(2);
      expect(overlay().queryByText(/unavailable/)).toBeNull();
    });
  });
});
