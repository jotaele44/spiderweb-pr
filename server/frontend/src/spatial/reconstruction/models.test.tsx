import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { keptBounds } from "./landBlock";
import { ModelCaption, ModelSection } from "./ModelSection";
import { MODELS } from "./models";
import raw from "./sites/porta-coeli.json";
import { parseSite, SITE_CATALOG } from "./site";
import { modelsShown, sceneShapes, statesAt } from "./timeline";
import type { ReconstructionController } from "./useReconstruction";

const site = parseSite(raw);
const today = site.steps[1].date.earliest;
const info = MODELS.get("porta-coeli")!;
const withPart = (part: Record<string, unknown>) => {
  const value = structuredClone(raw) as unknown as { structures: { states: { parts: unknown[] }[] }[] };
  value.structures[0].states[0].parts = [part];
  return value;
};

describe("models in a site", () => {
  it("accepts every bundled site", () => {
    expect(SITE_CATALOG.refused).toEqual([]);
    expect(SITE_CATALOG.sites.map(({ id }) => id)).toContain("porta-coeli");
  });

  it("stands a model on flat ground, at its own place and heading", () => {
    const [model] = sceneShapes(site, today, null).models;
    expect(model).toMatchObject({
      pickId: "porta-coeli", position: [info.place.lon, info.place.lat], headingDegrees: info.place.heading,
      heightM: -info.lowestM, clip: null, side: "both",
    });
    expect(model.parts).toEqual(model.allParts);
    expect(model.fill).toBeUndefined();
  });

  it("cuts it where the site is cut", () => {
    const kept = keptBounds(site.bounds, { axis: "north-south", at: 0.5 });
    expect(sceneShapes(site, today, null, kept).models[0].clip).toEqual(kept);
  });

  it("lists only the parts that stand", () => {
    const some = parseSite(withPart({ shape: "model", model: "porta-coeli", parts: ["steps"] }));
    expect(modelsShown(statesAt(some, today))[0].parts.map(({ id }) => id)).toEqual(["steps"]);
  });

  it.each([
    [{ shape: "model", model: "nowhere" }, /unknown model "nowhere"/],
    [{ shape: "model", model: "porta-coeli", parts: ["spire"] }, /unknown part "spire"/],
    [{ shape: "model", model: "arecibo-telescope" }, /outside the site bounds/],
  ])("refuses %j", (part, reason) => expect(() => parseSite(withPart(part))).toThrow(reason));
});

describe("the model section", () => {
  const controller = (more: Partial<ReconstructionController> = {}) => ({
    models: modelsShown(statesAt(site, today)), showCertainty: false, selectedPart: null, modelIssues: [],
    setShowCertainty: vi.fn(), selectPart: vi.fn(), ...more,
  }) as unknown as ReconstructionController;

  it("lists every part with how it is known, and switches the colours", () => {
    const state = controller();
    render(<ModelSection controller={state} />);
    expect(screen.getAllByRole("button")).toHaveLength(info.parts.length);
    fireEvent.click(screen.getByRole("button", { name: /Terrace and its walls.*measured/ }));
    expect(state.selectPart).toHaveBeenCalledWith("porta-coeli/terrace");
    fireEvent.click(screen.getByRole("checkbox"));
    expect(state.setShowCertainty).toHaveBeenCalledWith(true);
  });

  it("opens the picked part with its note and sources", () => {
    render(<ModelSection controller={controller({ selectedPart: "porta-coeli/terrace" })} />);
    expect(screen.getByText(/the hill around it is not modelled/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /lidar/ })).toBeTruthy();
  });

  it("explains only the colours in use, and says when a model is missing", () => {
    render(<ModelCaption controller={controller({ showCertainty: true, modelIssues: ["Porta Coeli"] })} />);
    expect(screen.getByText("measured by lidar")).toBeTruthy();
    expect(screen.queryByText("guessed")).toBeNull();
    expect(screen.getByText(/could not be loaded \(Porta Coeli\)/)).toBeTruthy();
  });

  it("is absent where nothing on screen is a model", () => {
    const { container } = render(<ModelSection controller={controller({ models: [] })} />);
    expect(container.innerHTML).toBe("");
  });
});
