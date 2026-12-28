import { describe, expect, it } from "vitest";
import { priisData } from "../data/mockData";
import { runPriisQuery } from "./queryAdapter";

describe("loaded record lookup, not model inference", () => {
  it("does not promote the first anomaly for unrelated text", async () => {
    const result = await runPriisQuery("UNMATCHED-FIXTURE-000", priisData);
    expect(result.finding).toContain("No matching anomaly");
    expect(result.confidence).toBeNull();
    expect(result.evidence).toEqual([]);
    expect(result.sourceTierBreakdown).toEqual({ T1: 0, T2: 0, T3: 0, T4: 0 });
    expect(result.contradictions).toEqual([]);
  });
  it("resolves an exact normalized identity without ranking", async () => {
    const result = await runPriisQuery(" A-021 ", priisData);
    expect(result.finding).toContain("Matched loaded record A-021");
    expect(result.confidence).toEqual(priisData.anomalies.find(a => a.id === "A-021")!.confidence);
    expect(result.evidence.every(ev => priisData.anomalies.find(a => a.id === "A-021")!.events.includes(ev.entity!.id))).toBe(true);
  });
  it("does not pick a record from an ambiguous title phrase", async () => {
    const data = { ...priisData, anomalies: priisData.anomalies.map(a => ({ ...a, title: "Common fixture" })) };
    const result = await runPriisQuery("common fixture", data);
    expect(result.finding).toContain("loaded records match");
    expect(result.confidence).toBeNull();
    expect(result.evidence).toEqual([]);
  });
  it("does not invent source tiers or count contracts as T2 events", async () => {
    const first = priisData.anomalies[0];
    const data = { ...priisData, events: priisData.events.map(e => ({ ...e, tier: undefined })) };
    const result = await runPriisQuery(first.id, data);
    expect(result.sourceTierBreakdown).toEqual({ T1: 0, T2: 0, T3: 0, T4: 0 });
    expect(result.untieredCount).toEqual(result.evidence.length);
    expect(result.evidence.every(e => e.tier === null)).toBe(true);
  });
  it("handles empty datasets and whitespace without invented evidence", async () => {
    expect((await runPriisQuery(" ", priisData)).finding).toContain("Enter an anomaly ID");
    expect((await runPriisQuery("A-021", { ...priisData, anomalies: [] })).confidence).toBeNull();
  });
});
