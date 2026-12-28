import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { priisData } from "../data/mockData";
import { QueryLayer } from "./QueryLayer";

describe("Query Layer evidence boundary", () => {
  it("shows unavailable RAG and a no-match without fabricated confidence", async () => {
    render(<QueryLayer data={priisData} setSelection={vi.fn()} />);
    expect(screen.getByRole("status").textContent).toBe("RAG unavailable");
    expect(screen.queryByRole("button", { name: "RAG LIVE" })).toBeNull();
    fireEvent.change(screen.getByRole("textbox", { name: "Anomaly lookup" }), { target: { value: "UNMATCHED-FIXTURE" } });
    fireEvent.click(screen.getByRole("button", { name: "RUN QUERY" }));
    await screen.findByText(/No matching anomaly/);
    expect(screen.queryByText("Recorded confidence")).toBeNull();
    expect(screen.queryByText("no contradictions logged")).toBeNull();
  });
  it("shows the exact matched record and navigates to a linked event", async () => {
    const setSelection = vi.fn();
    render(<QueryLayer data={priisData} setSelection={setSelection} incomingQuery="A-021" runSignal={1} />);
    await screen.findByText(/Matched loaded record A-021/);
    const event = priisData.events.find(e => priisData.anomalies.find(a => a.id === "A-021")!.events.includes(e.id))!;
    fireEvent.click(screen.getByRole("button", { name: new RegExp(event.id) }));
    expect(setSelection).toHaveBeenCalledWith({ kind: "event", id: event.id });
  });
});
