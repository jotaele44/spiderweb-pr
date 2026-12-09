import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";

import type { ComponentProps } from "react";
import { priisData } from "../data/mockData";
import { LeftRail } from "./LeftRail";

const noop = (): void => undefined;

function renderRail(props: Partial<ComponentProps<typeof LeftRail>> = {}) {
  return render(
    <LeftRail
      data={priisData}
      moduleId="command"
      setModule={noop}
      activeInvestigation={priisData.investigations[0].id}
      setActiveInvestigation={noop}
      setSelection={noop}
      {...props}
    />,
  );
}

afterEach(cleanup);

describe("LeftRail glass sidebar", () => {
  it("is hidden and inert when closed", () => {
    const { container } = renderRail({ open: false });
    const rail = container.querySelector("aside.rail")!;
    expect(rail.getAttribute("data-open")).toBe("false");
    expect(rail.getAttribute("aria-hidden")).toBe("true");
    expect(rail.hasAttribute("inert")).toBe(true);
  });

  it("is reachable when open", () => {
    const { container } = renderRail({ open: true });
    const rail = container.querySelector("aside.rail")!;
    expect(rail.hasAttribute("aria-hidden")).toBe(false);
    expect(rail.hasAttribute("inert")).toBe(false);
  });

  it("makes the first three modules large", () => {
    renderRail();
    expect(screen.getByRole("button", { name: /Command/ }).classList.contains("navbtn-primary")).toBe(true);
    expect(screen.getByRole("button", { name: /Spatial/ }).classList.contains("navbtn-primary")).toBe(true);
    expect(screen.getByRole("button", { name: /Anomaly/ }).classList.contains("navbtn-primary")).toBe(false);
  });

  it("adjusts opacity from the settings pill and resets it", () => {
    const setOpacity = vi.fn();
    renderRail({ setOpacity, opacity: 0.5 });
    fireEvent.click(screen.getByRole("button", { name: "Sidebar settings" }));
    const slider = screen.getByLabelText("Sidebar opacity");
    expect(slider.getAttribute("aria-valuetext")).toBe("50 %");
    fireEvent.change(slider, { target: { value: "90" } });
    expect(setOpacity).toHaveBeenLastCalledWith(0.9);
    fireEvent.click(screen.getByRole("button", { name: "Reset" }));
    expect(setOpacity).toHaveBeenLastCalledWith(0.72);
  });

  it("closes the overlay after choosing a destination on mobile only", () => {
    const onClose = vi.fn();
    const { rerender } = renderRail({ mobile: true, onClose });
    fireEvent.click(screen.getByRole("button", { name: /Finance/ }));
    expect(onClose).toHaveBeenCalledTimes(1);
    rerender(
      <LeftRail
        data={priisData}
        moduleId="command"
        setModule={noop}
        activeInvestigation={priisData.investigations[0].id}
        setActiveInvestigation={noop}
        setSelection={noop}
        mobile={false}
        onClose={onClose}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /Finance/ }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("closes on a leftward swipe but not when the drag starts on the opacity slider", () => {
    const onClose = vi.fn();
    const { container } = renderRail({ open: true, mobile: true, onClose, setOpacity: vi.fn(), opacity: 0.72 });
    const rail = container.querySelector("aside.rail")!;
    fireEvent.touchStart(rail, { touches: [{ clientX: 200 }] });
    fireEvent.touchEnd(rail, { changedTouches: [{ clientX: 100 }] });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Sidebar settings" }));
    const slider = screen.getByRole("slider");
    fireEvent.touchStart(slider, { touches: [{ clientX: 200 }] });
    fireEvent.touchEnd(rail, { changedTouches: [{ clientX: 100 }] });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
