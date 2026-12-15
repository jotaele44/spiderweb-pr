import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, render, renderHook, screen } from "@testing-library/react";
import { OverlayPanel, OverlayToggle, overlayPanelId } from "./OverlayPanel";
import { useOverlayLayout } from "./useOverlayLayout";

const IDS = ["layers", "tools", "imagery"] as const;
const KEY = "test_overlay_panels";

beforeEach(() => localStorage.clear());
afterEach(cleanup);

describe("useOverlayLayout", () => {
  it("starts with every panel closed", () => {
    const { result } = renderHook(() => useOverlayLayout(KEY, IDS));
    expect(IDS.map((id) => result.current.isOpen(id))).toEqual([false, false, false]);
    expect(result.current.anyOpen).toBe(false);
  });

  it("opens and closes panels independently and remembers them", () => {
    const first = renderHook(() => useOverlayLayout(KEY, IDS));
    act(() => first.result.current.toggle("layers"));
    act(() => first.result.current.open("imagery"));
    expect(first.result.current.isOpen("layers")).toBe(true);
    expect(first.result.current.isOpen("tools")).toBe(false);
    expect(first.result.current.isOpen("imagery")).toBe(true);
    act(() => first.result.current.close("layers"));
    expect(first.result.current.isOpen("imagery")).toBe(true);
    first.unmount();

    const second = renderHook(() => useOverlayLayout(KEY, IDS));
    expect(second.result.current.isOpen("layers")).toBe(false);
    expect(second.result.current.isOpen("imagery")).toBe(true);
  });

  it("keeps one panel at a time in exclusive mode", () => {
    const { result, rerender } = renderHook(({ exclusive }) => useOverlayLayout(KEY, IDS, { exclusive }), {
      initialProps: { exclusive: false },
    });
    act(() => result.current.open("layers"));
    act(() => result.current.open("tools"));
    rerender({ exclusive: true });
    expect(IDS.filter((id) => result.current.isOpen(id))).toEqual(["layers"]);
    act(() => result.current.open("imagery"));
    expect(IDS.filter((id) => result.current.isOpen(id))).toEqual(["imagery"]);
  });

  it("honours and maintains an earlier per-panel collapsed key", () => {
    const legacy = { layers: "legacy_layer_collapsed" } as const;
    localStorage.setItem("legacy_layer_collapsed", "false");
    const { result } = renderHook(() => useOverlayLayout(KEY, IDS, { legacyCollapsedKeys: legacy }));
    expect(result.current.isOpen("layers")).toBe(true);
    act(() => result.current.close("layers"));
    expect(localStorage.getItem("legacy_layer_collapsed")).toBe("true");
  });

  it("survives corrupt storage", () => {
    localStorage.setItem(KEY, "{not json");
    const { result } = renderHook(() => useOverlayLayout(KEY, IDS));
    expect(result.current.anyOpen).toBe(false);
  });

  it("closes everything at once", () => {
    const { result } = renderHook(() => useOverlayLayout(KEY, IDS));
    act(() => result.current.open("layers"));
    act(() => result.current.open("tools"));
    act(() => result.current.closeAll());
    expect(result.current.anyOpen).toBe(false);
  });
});

describe("OverlayPanel", () => {
  function Harness({ open, onClose }: { open: boolean; onClose: () => void }) {
    return (
      <>
        <OverlayToggle id="layers" label="Layers" open={open} onToggle={() => undefined} />
        <OverlayPanel id="layers" title="Layers" open={open} onClose={onClose}>
          <button>inside</button>
        </OverlayPanel>
      </>
    );
  }

  it("is hidden and inert while closed, but keeps its body mounted", () => {
    render(<Harness open={false} onClose={() => undefined} />);
    const panel = document.getElementById(overlayPanelId("layers"));
    expect(panel?.hidden).toBe(true);
    expect(panel?.hasAttribute("inert")).toBe(true);
    expect(panel?.querySelector("button:not(.ov-panel-close)")?.textContent).toBe("inside");
    expect(screen.getByRole("button", { name: "Layers" }).getAttribute("aria-pressed")).toBe("false");
  });

  it("is a labelled, non-modal region while open", () => {
    render(<Harness open onClose={() => undefined} />);
    const panel = screen.getByRole("region", { name: "Layers" });
    expect(panel.hidden).toBe(false);
    expect(panel.hasAttribute("inert")).toBe(false);
    expect(panel.getAttribute("aria-modal")).toBeNull();
    const toggle = screen.getByRole("button", { name: "Layers" });
    expect(toggle.getAttribute("aria-pressed")).toBe("true");
    expect(toggle.getAttribute("aria-controls")).toBe(panel.id);
  });

  it("returns focus to its launcher button when closed from the panel", () => {
    let closed = 0;
    render(<Harness open onClose={() => { closed += 1; }} />);
    fireEvent.click(screen.getByRole("button", { name: "Close Layers" }));
    expect(closed).toBe(1);
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Layers" }));
  });
});
