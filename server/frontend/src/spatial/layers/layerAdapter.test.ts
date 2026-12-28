import { describe, expect, it, vi } from "vitest";
import type * as maplibregl from "maplibre-gl";

import type { GisCatalog, GisCatalogLayer } from "../gis/gisApi";
import { BUILTIN_LAYER_DEFS, addPaintLayers, groupLayers, layerDefFromCatalog, layerDefs, removePaintLayers, shapeOf, sourceIdFor } from "./layerAdapter";
import { layerStyle } from "./layerStyles";

function catalogLayer(overrides: Partial<GisCatalogLayer>): GisCatalogLayer {
  return {
    layer_id: "power_line",
    title: "Power lines",
    category: "Power Grid",
    group: null,
    access_default: "PUBLIC",
    status: "deferred",
    geometry_types: [],
    min_zoom: null,
    max_zoom: null,
    identify_fields: [],
    search_fields: [],
    query_modes: ["bbox"],
    temporal_field: null,
    exportable: true,
    data_available: true,
    source: { kind: "geojson", url: "/geo/power_line.geojson", source_layer: null },
    ...overrides,
  };
}

function catalog(layers: GisCatalogLayer[]): GisCatalog {
  return { contract_version: "gis-layer-catalog/1.0", producer_repo: "spiderweb-pr", layers };
}

function fakeMap() {
  const layers = new Map<string, maplibregl.LayerSpecification>();
  const map = {
    addLayer: vi.fn((layer: maplibregl.LayerSpecification) => void layers.set(layer.id, layer)),
    getLayer: vi.fn((id: string) => layers.get(id)),
    removeLayer: vi.fn((id: string) => void layers.delete(id)),
  };
  return { map: map as unknown as maplibregl.Map, layers };
}

describe("layer definitions from the catalog", () => {
  it("offers the built-in layers alone when there is no catalog", () => {
    expect(layerDefs(null)).toEqual([...BUILTIN_LAYER_DEFS]);
    expect(layerDefs(null).filter((def) => def.defaultOn).map((def) => def.id)).toEqual(["municipios"]);
  });

  it("appends catalog layers after the built-in ones and keeps built-in titles", () => {
    const defs = layerDefs(
      catalog([
        catalogLayer({ layer_id: "tracts", title: "Tracts (catalog title)", data_available: false, blocked_reason: "Frozen artifact missing", source: { kind: "geojson", url: "/geo/tracts.geojson", source_layer: null } }),
        catalogLayer({}),
      ]),
    );
    expect(defs.map((def) => def.id)).toEqual([...BUILTIN_LAYER_DEFS.map((def) => def.id), "power_line"]);
    const tracts = defs.find((def) => def.id === "tracts");
    expect(tracts?.title).toBe("Census tracts");
    expect(tracts?.dataAvailable).toBe(false);
    expect(tracts?.blockedReason).toBe("Frozen artifact missing");
    expect(defs[defs.length - 1]).toMatchObject({ id: "power_line", title: "Power lines", shape: "mixed", path: "/geo/power_line.geojson", defaultOn: false, builtin: false });
  });

  it("refuses layers it cannot draw or whose URL is not a backend /geo file", () => {
    expect(layerDefFromCatalog(catalogLayer({ source: null }))).toBeNull();
    expect(layerDefFromCatalog(catalogLayer({ source: { kind: "vector", url: "/tiles/x", source_layer: "x" } }))).toBeNull();
    expect(layerDefFromCatalog(catalogLayer({ status: "blocked" }))).toBeNull();
    for (const url of ["https://example.com/geo/x.geojson", "//example.com/geo/x.geojson", "/geo/../secret.geojson", "/geo/x.geojson?y=1"]) {
      expect(layerDefFromCatalog(catalogLayer({ source: { kind: "geojson", url, source_layer: null } }))).toBeNull();
    }
  });

  it("reads the shape from the declared geometry types", () => {
    expect(shapeOf([])).toBe("mixed");
    expect(shapeOf(["Polygon", "MultiPolygon"])).toBe("polygon");
    expect(shapeOf(["Point"])).toBe("point");
    expect(shapeOf(["Point", "LineString"])).toBe("mixed");
  });

  it("groups by category in first-seen order", () => {
    const groups = groupLayers(layerDefs(catalog([catalogLayer({}), catalogLayer({ layer_id: "places_extra", category: "Administrative Geographies", source: { kind: "geojson", url: "/geo/places_extra.geojson", source_layer: null } })])));
    expect(groups.map((group) => group.category)).toEqual(["Administrative Geographies", "Reference / Gazetteer", "Power Grid"]);
    expect(groups[0].layers.map((def) => def.id)).toEqual(["municipios", "tracts", "places", "barrios", "places_extra"]);
  });
});

describe("paint layers", () => {
  it("draws polygons as fill and line, points as a circle", () => {
    const { map, layers } = fakeMap();
    addPaintLayers(map, { id: "municipios", shape: "polygon" }, "geo-municipios");
    addPaintLayers(map, { id: "gazetteer_pr_domestic_names", shape: "point" }, "geo-gaz");
    expect([...layers.keys()]).toEqual(["geo-municipios-fill", "geo-municipios-line", "geo-gaz-circle"]);
    expect(layers.get("geo-municipios-fill")).toMatchObject({ source: "geo-municipios", paint: { "fill-color": "#4dc4d6", "fill-opacity": 0.08 } });
    expect(layers.get("geo-municipios-fill")).not.toHaveProperty("filter");
  });

  it("draws a layer of unknown geometry with one filtered layer per kind", () => {
    const { map, layers } = fakeMap();
    addPaintLayers(map, { id: "power_line", shape: "mixed" }, sourceIdFor("power_line"));
    expect(layers.get("geo-power_line-fill")).toMatchObject({ filter: ["==", "$type", "Polygon"] });
    expect(layers.get("geo-power_line-line")).toMatchObject({ filter: ["!=", "$type", "Point"] });
    expect(layers.get("geo-power_line-circle")).toMatchObject({ filter: ["==", "$type", "Point"] });
  });

  it("passes the source layer for vector tiles and removes what it added", () => {
    const { map, layers } = fakeMap();
    addPaintLayers(map, { id: "municipios", shape: "polygon" }, "mvt-municipios", "municipios");
    expect(layers.get("mvt-municipios-line")).toMatchObject({ "source-layer": "municipios" });
    removePaintLayers(map, "mvt-municipios");
    expect(layers.size).toBe(0);
    removePaintLayers(map, "mvt-municipios"); // nothing left: must not throw
  });

  it("gives unnamed layers a stable colour", () => {
    expect(layerStyle("power_line")).toEqual(layerStyle("power_line"));
    expect(layerStyle("power_line").color).toMatch(/^#[0-9a-f]{6}$/);
  });
});
