import { describe, expect, it } from "vitest";
import { NO_INSETS, insetOffset } from "./SpatialRuntime";

describe("insetOffset", () => {
  it("is null when nothing covers the map", () => {
    expect(insetOffset(NO_INSETS)).toBeNull();
  });

  it("is null when opposite edges are covered equally", () => {
    expect(insetOffset({ top: 80, bottom: 80, left: 300, right: 300 })).toBeNull();
  });

  it("points at the middle of the uncovered area", () => {
    // 300px covered on the left: the free area's centre is 150px right of centre.
    expect(insetOffset({ top: 0, bottom: 0, left: 300, right: 0 })).toEqual([150, 0]);
    // A right-hand panel and a bottom timeline pull the target left and up.
    expect(insetOffset({ top: 100, bottom: 140, left: 0, right: 360 })).toEqual([-180, -20]);
  });
});
