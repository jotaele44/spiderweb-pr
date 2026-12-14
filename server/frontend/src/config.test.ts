import { describe, expect, it } from "vitest";

import { absoluteTileUrl } from "./config";

describe("absoluteTileUrl", () => {
  it("puts a same-origin tile path on the page's origin and keeps the placeholders", () => {
    expect(absoluteTileUrl("/basemap/{z}/{x}/{y}.png", "http://127.0.0.1:51234")).toBe(
      "http://127.0.0.1:51234/basemap/{z}/{x}/{y}.png",
    );
  });

  it("leaves absolute and protocol-relative templates alone", () => {
    const osm = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
    expect(absoluteTileUrl(osm, "http://localhost:5173")).toBe(osm);
    expect(absoluteTileUrl("//tiles.example.org/{z}/{x}/{y}.png", "http://localhost:5173")).toBe(
      "//tiles.example.org/{z}/{x}/{y}.png",
    );
  });
});
