import { describe, expect, it } from "vitest";
import { formatModuleHash, MODULE_IDS, parseModuleHash } from "./moduleHash";

describe("module fragment", () => {
  it("reads every known module", () => {
    for (const id of MODULE_IDS) expect(parseModuleHash(`#mod=${id}`)).toBe(id);
  });

  it("ignores unknown, empty or missing values", () => {
    expect(parseModuleHash("#mod=bogus")).toBeNull();
    expect(parseModuleHash("#mod=")).toBeNull();
    expect(parseModuleHash("")).toBeNull();
    expect(parseModuleHash("#panel=x")).toBeNull();
  });

  it("opens the map for a link that carries map keys only", () => {
    expect(parseModuleHash("#map=16.00/18.46550/-66.11670")).toBe("spatial");
    expect(parseModuleHash("#eri=pre_event_2022_cb2201a")).toBe("spatial");
    // An explicit module wins over the map keys.
    expect(parseModuleHash("#mod=finance&map=16.00/18.46550/-66.11670")).toBe("finance");
    // An explicit but unknown module does not fall back to the map.
    expect(parseModuleHash("#mod=bogus&map=16.00/18.46550/-66.11670")).toBeNull();
  });

  it("writes mod first and keeps every other key", () => {
    expect(formatModuleHash("spatial")).toBe("#mod=spatial");
    expect(formatModuleHash("finance", "#map=16.00/18.46550/-66.11670&eri=pre_event_2022_cb2201a")).toBe(
      "#mod=finance&map=16.00/18.46550/-66.11670&eri=pre_event_2022_cb2201a",
    );
    expect(formatModuleHash("graph", "#mod=spatial&op=0.6")).toBe("#mod=graph&op=0.6");
  });
});
