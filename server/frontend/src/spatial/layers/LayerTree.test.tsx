import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

import { BUILTIN_LAYER_DEFS, groupLayers, type LayerDef } from "./layerAdapter";
import { LayerTree, layerStatusText } from "./LayerTree";

const powerLine: LayerDef = {
  id: "power_line",
  title: "Power lines",
  category: "Power Grid",
  shape: "mixed",
  path: "/geo/power_line.geojson",
  dataAvailable: true,
  blockedReason: null,
  defaultOn: false,
  builtin: false,
};
const groups = groupLayers([...BUILTIN_LAYER_DEFS, powerLine, { ...powerLine, id: "power_plant", title: "Power plants", dataAvailable: false }]);

describe("LayerTree", () => {
  it("opens built-in groups, keeps catalog-only groups collapsed, and names rows as before", () => {
    render(<LayerTree groups={groups} layers={{ municipios: true }} status={{ municipios: "loaded" }} drawable onToggle={vi.fn()} />);
    // The GUI matrix waits for "Municipios rendered"; jsdom joins the two spans without the space a browser adds.
    expect(screen.getByRole("button", { name: /^Municipios\s*rendered$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Census tracts\s*off$/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Power lines/ })).toBeNull();
    const group = screen.getByRole("button", { name: /Power Grid \(0\/2\)/ });
    expect(group.getAttribute("aria-expanded")).toBe("false");
    fireEvent.click(group);
    expect(screen.getByRole("button", { name: /^Power lines\s*off$/ })).toBeTruthy();
    expect(screen.getByRole("button", { name: /^Power plants\s*no data$/ })).toBeTruthy();
  });

  it("never calls an unavailable built-in boundary rendered", () => {
    const missing = groupLayers([{ ...BUILTIN_LAYER_DEFS[0], dataAvailable: false, blockedReason: "Frozen artifact missing" }]);
    render(<LayerTree groups={missing} layers={{ municipios: true }} status={{ municipios: "loaded" }} drawable onToggle={vi.fn()} />);
    const row = screen.getByRole("button", {name: /^Municipios\s*no data$/});
    expect(row.getAttribute("title")).toBe("Frozen artifact missing");
  });

  it("toggles by layer id and counts what is on", () => {
    const onToggle = vi.fn();
    render(<LayerTree groups={groups} layers={{ power_line: true }} status={{ power_line: "loading" }} drawable onToggle={onToggle} />);
    fireEvent.click(screen.getByRole("button", { name: /Power Grid \(1\/2\)/ }));
    const row = screen.getByRole("button", { name: /^Power lines\s*loading…$/ });
    expect(row.getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(row);
    expect(onToggle).toHaveBeenCalledWith("power_line");
  });

  it("disables catalog layers where they cannot be drawn but leaves built-in ones", () => {
    render(<LayerTree groups={groups} layers={{}} status={{}} drawable={false} onToggle={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: /Power Grid/ }));
    expect(screen.getByRole<HTMLButtonElement>("button", { name: /^Power lines\s*off$/ }).disabled).toBe(true);
    expect(screen.getByRole<HTMLButtonElement>("button", { name: /^Municipios\s*off$/ }).disabled).toBe(false);
  });

  it("words each status", () => {
    expect(layerStatusText(false, "loaded")).toBe("off");
    expect(layerStatusText(true)).toBe("on");
    expect(layerStatusText(true, "source-ready")).toBe("source ready");
    expect(layerStatusText(true, "error")).toBe("error");
  });
});
