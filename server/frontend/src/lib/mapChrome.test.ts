import { describe, expect, it } from "vitest";

import { BANNER_PX, mapTopInset } from "./mapChrome";

// The map's box itself (the whole window, whatever is open over it) is checked
// in a real browser by tests/gui-runtime-matrix.mjs; jsdom lays nothing out.
describe("mapTopInset", () => {
  it("counts everything above the workspace, classification banner included", () => {
    // 18 px banner + 44 px command bar + 34 px tab strip.
    expect(mapTopInset(96, false)).toBe(96);
    expect(mapTopInset(95.6, false)).toBe(96);
  });

  it("leaves only the banner over the map in immersive view", () => {
    expect(mapTopInset(96, true)).toBe(BANNER_PX);
  });

  it("never reports less than the banner", () => {
    expect(mapTopInset(0, false)).toBe(BANNER_PX);
  });
});
