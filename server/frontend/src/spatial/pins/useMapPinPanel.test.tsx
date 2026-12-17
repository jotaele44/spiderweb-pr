import { act, fireEvent, render, screen } from "@testing-library/react";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PinInfoPanel } from "../../components/pin-info";
import { makeFakeMap, fakeProject, fakeUnproject } from "../../test/fakeMap";
import type { FakeMap } from "../../test/fakeMap";
import type { Selection } from "../../types/priis";
import { NO_INSETS } from "../runtime/SpatialRuntime";
import type { ViewInsets } from "../runtime/SpatialRuntime";
import { panelCoverage, useMapPinPanel } from "./useMapPinPanel";
import type { MarkerPin, PinLayer } from "./useMapPinPanel";

const GAZETTEER: PinLayer = { id: "geo-gazetteer-circle", title: "Natural features" };

// A stable default: a new lock object each render would rebind every handler.
const UNLOCKED = { current: false };

interface MarkerSpec {
  element: HTMLElement;
  pin: MarkerPin;
}

function marker(id: string, x: number, y: number, radius = 7): MarkerSpec {
  return {
    element: document.createElement("button"),
    pin: {
      item: { id: `site:${id}`, title: `Site ${id}`, layer: "Site", properties: { id, name: `Site ${id}` }, selection: { kind: "site", id } },
      lngLat: fakeUnproject(x, y),
      radius,
    },
  };
}

function Harness({
  fake,
  markers = [],
  enabled = true,
  view = "full",
  insets = NO_INSETS,
  pinLayers = [],
  locked = UNLOCKED,
  onSelect = () => undefined,
  children,
}: {
  fake: FakeMap;
  markers?: MarkerSpec[];
  enabled?: boolean;
  view?: string;
  insets?: ViewInsets;
  pinLayers?: PinLayer[];
  locked?: { current: boolean };
  onSelect?: (selection: Selection) => void;
  children?: ReactNode;
}) {
  const [mapRef] = useState(() => ({ current: fake.map }));
  const { frameRef, bindMarker, panelProps } = useMapPinPanel({
    mapRef,
    ready: true,
    enabled,
    view,
    insets,
    pinLayers,
    onSelect,
    lockedRef: locked,
  });
  useEffect(() => {
    const unbind = markers.map(({ element, pin }) => bindMarker(element, pin));
    return () => unbind.forEach((release) => release());
  }, [bindMarker, markers]);
  return (
    <div ref={frameRef} data-testid="frame">
      {children}
      {panelProps && <PinInfoPanel {...panelProps} />}
    </div>
  );
}

function hover(element: HTMLElement, x: number, y: number) {
  act(() => {
    element.dispatchEvent(new MouseEvent("mouseenter", { clientX: x, clientY: y }));
  });
}

function leave(element: HTMLElement) {
  act(() => {
    element.dispatchEvent(new MouseEvent("mouseleave"));
  });
}

function click(element: HTMLElement, x: number, y: number) {
  act(() => {
    element.dispatchEvent(new MouseEvent("click", { clientX: x, clientY: y, bubbles: true }));
  });
}

const panel = () => document.querySelector<HTMLElement>(".pin-info");

afterEach(() => {
  vi.useRealTimers();
});

describe("useMapPinPanel", () => {
  it("previews a catalog point on hover and opens it in full on click", () => {
    const fake = makeFakeMap();
    fake.layers.add(GAZETTEER.id);
    fake.features.push({
      id: 7,
      layer: { id: GAZETTEER.id },
      geometry: { type: "Point", coordinates: fakeUnproject(100, 100) },
      properties: { name: "Cerro Punta", class: "Summit", elevation_m: 1338 },
    });
    const onSelect = vi.fn();
    render(<Harness fake={fake} pinLayers={[GAZETTEER]} onSelect={onSelect} />);

    act(() => fake.fire("mousemove", GAZETTEER.id, { point: { x: 100, y: 100 } }));
    expect(panel()?.getAttribute("data-mode")).toBe("preview");
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Cerro Punta");
    expect(panel()?.textContent).toContain("Natural features");
    expect(fake.canvasStyle.cursor).toBe("pointer");

    act(() => fake.fire("click", null, { point: { x: 100, y: 100 } }));
    expect(screen.getByRole("dialog").getAttribute("data-mode")).toBe("full");
    expect(onSelect).not.toHaveBeenCalled();

    act(() => fake.fire("mouseleave", GAZETTEER.id));
    expect(fake.canvasStyle.cursor).toBe("");
    // The full panel stays until it is closed.
    expect(screen.getByRole("dialog")).not.toBeNull();
  });

  it("lists every marker under the pointer, the hovered one first", () => {
    const fake = makeFakeMap();
    const markers = [marker("a", 100, 100), marker("b", 103, 100), marker("c", 400, 100)];
    render(<Harness fake={fake} markers={markers} />);

    hover(markers[1].element, 103, 100);
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Site b");
    const options = screen.getAllByRole("option", { name: /Site/ }).map((option) => option.textContent);
    expect(options).toEqual(["1. Site b", "2. Site a"]);
  });

  it("puts the panel on the side of the uncovered map with fewer pins", () => {
    const fake = makeFakeMap({ width: 1000 });
    const markers = [
      marker("a", 100, 100),
      marker("b", 200, 100),
      marker("c", 700, 100),
      marker("d", 800, 100),
      marker("e", 900, 100),
    ];
    const view = render(<Harness fake={fake} markers={markers} />);
    // Two pins on the left half of the map, three on the right.
    hover(markers[4].element, 900, 100);
    expect(panel()?.getAttribute("data-side")).toBe("left");
    // The quieter half holds the hovered pin: the panel moves aside rather
    // than cover it.
    hover(markers[0].element, 100, 100);
    expect(panel()?.getAttribute("data-side")).toBe("right");

    // An inspector over the right 400 px hides c, d and e: of what is still
    // visible (0-600), every pin is left of the middle.
    view.rerender(<Harness fake={fake} markers={markers} insets={{ ...NO_INSETS, right: 400 }} view="inspector" />);
    hover(markers[1].element, 200, 100);
    expect(panel()?.getAttribute("data-side")).toBe("right");
  });

  it("gives the wider full panel the side clear of the clicked pin", () => {
    const fake = makeFakeMap({ width: 1000 });
    const markers = [marker("a", 400, 100), marker("c", 700, 100), marker("d", 800, 100)];
    render(<Harness fake={fake} markers={markers} />);
    // The preview (12-352 px) leaves a clear; the full panel (12-432 px) would not.
    hover(markers[0].element, 400, 100);
    expect(panel()?.getAttribute("data-side")).toBe("left");
    click(markers[0].element, 400, 100);
    expect(screen.getByRole("dialog").getAttribute("data-side")).toBe("right");
  });

  it("opens the item the preview was stepped to, on the same side, and selects it", () => {
    const fake = makeFakeMap();
    const markers = [marker("a", 100, 100), marker("b", 100, 100)];
    const onSelect = vi.fn();
    render(<Harness fake={fake} markers={markers} onSelect={onSelect} />);

    hover(markers[0].element, 100, 100);
    const side = panel()?.getAttribute("data-side");
    fireEvent.click(screen.getByRole("button", { name: "Next location" }));
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Site b");

    click(markers[0].element, 100, 100);
    const dialog = screen.getByRole("dialog");
    expect(dialog.querySelector("h3")?.textContent).toBe("Site b");
    expect(dialog.getAttribute("data-side")).toBe(side);
    expect(onSelect).toHaveBeenCalledWith({ kind: "site", id: "b" });

    // Stepping in the full panel keeps the workbench selection in step.
    fireEvent.click(screen.getByRole("button", { name: "Next location" }));
    expect(onSelect).toHaveBeenLastCalledWith({ kind: "site", id: "a" });
  });

  it("previews nothing while a spatial tool holds the map", () => {
    const fake = makeFakeMap();
    fake.layers.add(GAZETTEER.id);
    fake.features.push({
      layer: { id: GAZETTEER.id },
      geometry: { type: "Point", coordinates: fakeUnproject(300, 100) },
      properties: { name: "Laguna" },
    });
    const markers = [marker("a", 100, 100)];
    const locked = { current: true };
    const onSelect = vi.fn();
    render(<Harness fake={fake} markers={markers} pinLayers={[GAZETTEER]} locked={locked} onSelect={onSelect} />);

    hover(markers[0].element, 100, 100);
    act(() => fake.fire("mousemove", GAZETTEER.id, { point: { x: 300, y: 100 } }));
    click(markers[0].element, 100, 100);
    act(() => fake.fire("click", null, { point: { x: 300, y: 100 } }));
    expect(panel()).toBeNull();
    expect(onSelect).not.toHaveBeenCalled();

    // Once the tool lets go, the point under the pointer is reported again.
    leave(markers[0].element);
    locked.current = false;
    act(() => fake.fire("mousemove", GAZETTEER.id, { point: { x: 300, y: 100 } }));
    expect(screen.getByRole("heading", { level: 3 }).textContent).toBe("Laguna");
  });

  it("keeps a released preview while the pointer heads for it, and holds it while on it", () => {
    vi.useFakeTimers();
    const fake = makeFakeMap();
    const markers = [marker("a", 100, 100), marker("b", 200, 100)];
    render(<Harness fake={fake} markers={markers} />);
    hover(markers[0].element, 100, 100);
    expect(panel()?.getAttribute("data-side")).toBe("right");

    leave(markers[0].element);
    act(() => fake.fire("mousemove", null, { point: { x: 110, y: 100 } }));
    act(() => {
      vi.advanceTimersByTime(300);
    });
    // Moving right, towards the panel, restarts the wait.
    act(() => fake.fire("mousemove", null, { point: { x: 180, y: 100 } }));
    act(() => {
      vi.advanceTimersByTime(300);
    });
    expect(panel()).not.toBeNull();

    const card = panel()!;
    fireEvent.mouseEnter(card);
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(panel()).not.toBeNull();

    fireEvent.mouseLeave(card);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(panel()).toBeNull();
  });

  it("lets go of the preview when the hovered marker is removed", () => {
    vi.useFakeTimers();
    const fake = makeFakeMap();
    const markers = [marker("a", 100, 100)];
    const view = render(<Harness fake={fake} markers={markers} />);
    hover(markers[0].element, 100, 100);
    expect(panel()).not.toBeNull();

    // A marker taken off the map never reports the pointer leaving it.
    view.rerender(<Harness fake={fake} markers={[]} />);
    act(() => {
      vi.advanceTimersByTime(500);
    });
    expect(panel()).toBeNull();
  });

  it("closes when the map is hidden or shown another way", () => {
    const fake = makeFakeMap();
    const markers = [marker("a", 100, 100)];
    const view = render(<Harness fake={fake} markers={markers} />);
    click(markers[0].element, 100, 100);
    expect(screen.getByRole("dialog")).not.toBeNull();

    view.rerender(<Harness fake={fake} markers={markers} view="backdrop" />);
    expect(panel()).toBeNull();

    click(markers[0].element, 100, 100);
    expect(screen.getByRole("dialog")).not.toBeNull();
    view.rerender(<Harness fake={fake} markers={markers} view="backdrop" enabled={false} />);
    expect(panel()).toBeNull();
    // Shown again, it starts closed rather than reopening the old panel.
    view.rerender(<Harness fake={fake} markers={markers} view="backdrop" />);
    expect(panel()).toBeNull();
  });

  it("sits between the map controls on its side rather than over them", () => {
    const fake = makeFakeMap();
    // Pins on the right, so the panel goes left, under the zoom buttons.
    const markers = [marker("a", 800, 100), marker("b", 900, 100)];
    const corner = (className: string, height: number) => (
      <div
        className={className}
        ref={(node) => {
          if (node) Object.defineProperty(node, "offsetHeight", { configurable: true, value: height });
        }}
      />
    );
    render(
      <Harness fake={fake} markers={markers} insets={{ ...NO_INSETS, top: 100, bottom: 30 }}>
        {corner("maplibregl-ctrl-top-left", 58)}
        {corner("maplibregl-ctrl-bottom-left", 40)}
      </Harness>,
    );
    hover(markers[0].element, 800, 100);
    const card = panel()!;
    expect(card.getAttribute("data-side")).toBe("left");
    // 100 px of chrome, 58 px of zoom buttons, then the 12 px gap.
    expect(card.style.top).toBe("170px");
    expect(card.style.maxHeight).toBe("calc(100% - 252px)");
  });
});

describe("panelCoverage", () => {
  const insets: ViewInsets = { top: 80, right: 360, bottom: 0, left: 0 };

  it("leaves the camera alone for a preview or a closed panel", () => {
    expect(panelCoverage(insets, { width: 1440, height: 900 }, "preview", "left")).toBe(insets);
    expect(panelCoverage(insets, { width: 1440, height: 900 }, null, "left")).toBe(insets);
  });

  it("adds the full panel and its gaps to the side it is on", () => {
    expect(panelCoverage(insets, { width: 1440, height: 900 }, "full", "left")).toEqual({ ...insets, left: 444 });
    expect(panelCoverage(insets, { width: 1440, height: 900 }, "full", "right")).toEqual({ ...insets, right: 804 });
  });

  it("narrows the panel to the uncovered width", () => {
    expect(panelCoverage(insets, { width: 700, height: 900 }, "full", "left")).toEqual({ ...insets, left: 340 });
  });

  it("covers the bottom of a phone screen, where the panel is a sheet", () => {
    expect(panelCoverage(insets, { width: 390, height: 800 }, "full", "right")).toEqual({ ...insets, bottom: 488 });
  });
});

describe("fakeProject", () => {
  it("round-trips through fakeUnproject", () => {
    expect(fakeProject(fakeUnproject(123, 45))).toEqual({ x: 123, y: 45 });
  });
});
