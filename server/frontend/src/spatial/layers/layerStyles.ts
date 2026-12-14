/**
 * Colours for catalog layers on the 2D map. The five layers the map has always
 * drawn keep their established look; any other catalog layer gets a stable
 * colour picked from its id, so it looks the same on every visit.
 */
export interface LayerStyle {
  color: string;
  fillOpacity: number;
  circleRadius: number;
}

const NAMED: Record<string, LayerStyle> = {
  municipios: { color: "#4dc4d6", fillOpacity: 0.08, circleRadius: 3 },
  tracts: { color: "#f4b740", fillOpacity: 0.04, circleRadius: 3 },
  places: { color: "#a07cff", fillOpacity: 0.05, circleRadius: 3 },
  barrios: { color: "#6f7782", fillOpacity: 0.04, circleRadius: 3 },
  gazetteer_pr_domestic_names: { color: "#5eead4", fillOpacity: 0.05, circleRadius: 2.5 },
};

const PALETTE = ["#ff8a65", "#81c784", "#64b5f6", "#ffd54f", "#ba68c8", "#4db6ac", "#f06292", "#a1887f", "#90a4ae", "#dce775"];

export function layerStyle(layerId: string): LayerStyle {
  const named = NAMED[layerId] as LayerStyle | undefined;
  if (named) return named;
  let hash = 0;
  for (let i = 0; i < layerId.length; i += 1) hash = (hash * 31 + layerId.charCodeAt(i)) >>> 0;
  return { color: PALETTE[hash % PALETTE.length], fillOpacity: 0.06, circleRadius: 3.5 };
}
