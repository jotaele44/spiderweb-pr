import { describe, expect, it } from "vitest";

import { formatDay, parseDateSpec, toISODay } from "./dates";
import { loadSites, parseSite, SITE_CATALOG } from "./site";
import demo from "./sites/demo-plaza.json";
import { activeStepIndex, groundAt, sceneShapes, siteRange, statesAt } from "./timeline";

const day = (iso: string) => Date.parse(`${iso}T00:00:00Z`);

/** A small valid file; each test breaks or extends one thing. */
function file() {
  const square = [[0.001, 0.001], [0.002, 0.001], [0.002, 0.002]];
  const parts = [{ tone: "stone", footprint: square, baseM: 0, topM: 5 }];
  const camera = { target: [0.001, 0.001], targetHeightM: 0, headingDegrees: 0, pitchDegrees: -30, rangeM: 200 };
  const state = (label: string, from: unknown, more: Record<string, unknown> = {}): Record<string, unknown> => ({
    label, from, certainty: "documented", sources: ["a"], parts, ...more,
  });
  return {
    schema: "reconstruction_site_v1",
    id: "test",
    name: "Test",
    synthetic: true,
    bounds: [0, 0, 0.01, 0.01],
    sources: [{ id: "a", title: "Source A" }] as Record<string, unknown>[],
    steps: [
      { id: "one", date: "2024-01-01", title: "One", description: "d", sources: ["a"], camera },
      { id: "two", date: "2024-03", title: "Two", description: "d", sources: ["a"], camera },
      { id: "three", date: "2024-06-10", title: "Three", description: "d", sources: ["a"], camera },
    ],
    structures: [{ id: "hall", name: "Hall", states: [state("Old", "2024-01-01", { until: "2024-03" }), state("New", "2024-03")] }],
    ground: [] as Record<string, unknown>[],
    state,
  };
}
function raw(change: (f: ReturnType<typeof file>) => void = () => undefined): unknown {
  const value = file();
  change(value);
  return Object.fromEntries(Object.entries(value).filter(([key]) => key !== "state"));
}

describe("dates", () => {
  it("keeps the precision of the source", () => {
    expect(parseDateSpec("2024")).toEqual({ label: "2024", earliest: day("2024-01-01"), latest: day("2024-12-31") });
    expect(parseDateSpec("2024-02")).toEqual({ label: "February 2024", earliest: day("2024-02-01"), latest: day("2024-02-29") });
    expect(parseDateSpec("2024-02-05").label).toBe("February 5, 2024");
    expect(parseDateSpec({ from: "2025-03", to: "2025-04-30", label: "March to late April 2025" }))
      .toEqual({ label: "March to late April 2025", earliest: day("2025-03-01"), latest: day("2025-04-30") });
  });

  it("does not shift a day with the time zone", () => {
    expect(formatDay(day("2024-01-01"))).toBe("January 1, 2024");
    expect(toISODay(day("2024-01-01"))).toBe("2024-01-01");
  });

  it.each(["2024-13", "2024-02-30", "March 2024", ""])("refuses %j", (text) => {
    expect(() => parseDateSpec(text)).toThrow();
  });
});

describe("parseSite", () => {
  it("accepts the demo, and labels it as made up", () => {
    expect(SITE_CATALOG.refused).toEqual([]);
    const site = parseSite(demo);
    expect(site.synthetic).toBe(true);
    expect(site.name).toContain("made-up");
    expect(site.sources.every((source) => source.title.startsWith("Made-up source"))).toBe(true);
  });

  it.each<[string, (f: ReturnType<typeof file>) => void, RegExp]>([
    ["a structure without a source", (f) => { f.structures[0].states[0].sources = []; }, /at least one source/],
    ["an unknown source", (f) => { f.structures[0].states[0].sources = ["zzz"]; }, /unknown source "zzz"/],
    ["a misspelled field", (f) => { f.structures[0].states[0].certanty = "planned"; }, /certanty/],
    ["a missing certainty", (f) => { delete f.structures[0].states[0].certainty; }, /certainty/],
    ["overlapping built states", (f) => { delete f.structures[0].states[0].until; }, /"Old" and "New" overlap/],
    ["a state that never shows", (f) => { f.structures[0].states[1].from = "2030"; }, /never show/],
    ["a footprint outside the site", (f) => { f.bounds = [0, 0, 0.0015, 0.01]; }, /outside the site bounds/],
    ["steps out of order", (f) => { f.steps.reverse(); }, /must start after/],
    ["a repeated structure id", (f) => { f.structures.push(f.structures[0]); }, /used twice/],
    ["a script link", (f) => { f.sources[0].url = "javascript:alert(1)"; }, /url/],
  ])("refuses %s, saying why", (_name, change, reason) => {
    expect(() => parseSite(raw(change))).toThrow(reason);
  });

  it("allows a plan over a built state", () => {
    expect(() => parseSite(raw((f) => {
      f.structures[0].states.push(f.state("Plan", "2024-03", { certainty: "planned" }));
    }))).not.toThrow();
  });

  it("reports a refused file and keeps the good ones", () => {
    const catalog = loadSites({ "./sites/bad.json": raw((f) => { f.structures[0].states[0].sources = []; }), "./sites/good.json": raw() });
    expect(catalog.sites.map((site) => site.id)).toEqual(["test"]);
    expect(catalog.refused).toHaveLength(1);
    expect(catalog.refused[0].file).toBe("bad.json");
  });
});

describe("timeline", () => {
  const site = parseSite(raw((f) => {
    f.structures[0].states.push(f.state("Plan", "2024-06-10", { certainty: "planned" }));
    f.structures.push({ id: "shed", name: "Shed", states: [f.state("Guess", "2024-01-01", { certainty: "inferred" })] });
    f.ground = [{ from: "2024-03", dataset: "flight-1" }];
  }));
  const labels = (iso: string) => statesAt(site, day(iso)).map((entry) => entry.state.label);

  it("spans the first step to the last", () => {
    expect(siteRange(site)).toEqual({ start: day("2024-01-01"), end: day("2024-06-10") });
  });

  it("swaps states on the day one replaces the other", () => {
    expect(labels("2024-02-29")).toEqual(["Old", "Guess"]);
    expect(labels("2024-03-01")).toEqual(["New", "Guess"]);
  });

  it("flags a state as uncertain inside its vague start date only", () => {
    const uncertain = (iso: string) => statesAt(site, day(iso)).find((e) => e.state.label === "New")?.timingUncertain;
    expect(uncertain("2024-03-10")).toBe(true);
    expect(uncertain("2024-04-01")).toBe(false);
  });

  it("attributes uncertain replacement to the prior state's actual end range", () => {
    const exactSuccessor = parseSite(raw((f) => {
      f.structures[0].states[0].until = { from: "2024-03-01", to: "2024-03-31", label: "March transition interval" };
      f.structures[0].states[1].from = "2024-03-01";
    }));
    const entry = statesAt(exactSuccessor, day("2024-03-10")).find((e) => e.state.label === "New");
    expect(entry?.timingLabels).toEqual(["March transition interval"]);
    expect(statesAt(exactSuccessor, day("2024-04-01")).find((e) => e.state.label === "New")?.timingLabels).toEqual([]);
  });

  it("finds the step in force", () => {
    expect(activeStepIndex(site, day("2023-01-01"))).toBe(0);
    expect(activeStepIndex(site, day("2024-06-09"))).toBe(1);
    expect(activeStepIndex(site, day("2024-06-10"))).toBe(2);
  });

  it("draws the three certainties differently, with the plan in see-through blue", () => {
    const [built, guess, plan] = ["hall/1/0", "shed/0/0", "hall/2/0"]
      .map((id) => sceneShapes(site, day("2024-06-10"), null).volumes.find((volume) => volume.id === id));
    expect(built?.opacity).toBe(1);
    expect(plan).toMatchObject({ fill: "#6fb1ff", opacity: 0.4 });
    expect(new Set([built?.fill, guess?.fill, plan?.fill]).size).toBe(3);
  });

  it("puts only what differs on one side of the swipe", () => {
    const sides = Object.fromEntries(
      sceneShapes(site, day("2024-04-01"), day("2024-02-01")).volumes.map((volume) => [volume.id, volume.side]),
    );
    expect(sides).toEqual({ "shed/0/0": "both", "hall/0/0": "left", "hall/1/0": "right" });
  });

  it("uses an aerial photo only from its date on", () => {
    expect(groundAt(site, day("2024-02-01"))).toBeNull();
    expect(groundAt(site, day("2024-03-01"))).toBe("flight-1");
  });
});
